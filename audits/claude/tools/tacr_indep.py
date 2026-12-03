#!/usr/bin/env python3
"""Independent TACR V1 audit primitives, written from the spec text only.

Deliberately does NOT import or copy the supplied generator/verifier.
- CRC-32C: MSB-first, NON-reflected polynomial 0x1EDC6F41 applied to bit-reversed
  input bytes, result bit-reversed (structurally different from the supplied
  reflected bitwise and table implementations; mathematically equivalent iff the
  spec's parameters are self-consistent).
- Decoder returns the list of ALL violated rules, so multi-fault fixtures are visible.
"""
import hashlib
import struct

U32 = (1 << 32) - 1
LMAX = (1 << 61) - 1  # SHA-256 input < 2^64 bits


def _rev8(b):
    return int(f'{b:08b}'[::-1], 2)


def _rev32(x):
    return int(f'{x:032b}'[::-1], 2)


def crc32c(data: bytes) -> int:
    reg = 0xFFFFFFFF
    for byte in data:
        reg ^= _rev8(byte) << 24
        for _ in range(8):
            reg = ((reg << 1) ^ 0x1EDC6F41) & 0xFFFFFFFF if reg & 0x80000000 else (reg << 1) & 0xFFFFFFFF
    return _rev32(reg) ^ 0xFFFFFFFF


def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


# ---------- generic chunk math (unbounded ints; checked against u64 elsewhere) ----------
def layout_n(L, C):
    if not isinstance(L, int) or not isinstance(C, int) or L < 0 or C <= 0:
        raise ValueError('invalid layout')
    return L // C + (1 if L % C else 0)


def chunk_range(L, C, i):
    n = layout_n(L, C)
    if not 0 <= i < n:
        raise IndexError(i)
    off = i * C
    return off, min(C, L - off)


# ---------- frame sizes computed by actually encoding (not by formula) ----------
HDR = struct.Struct('>4sBBH16sI')


def encode(t, payload, tid=bytes(16)):
    body = HDR.pack(b'TACR', 1, t, 0, tid, len(payload)) + payload
    return body + struct.pack('>I', crc32c(body))


def enc_manifest(L, C, N, B, digest, crcs, start=0, count=None):
    count = N if count is None else count
    return struct.pack('>QIII32sII', L, C, N, B, digest, start, count) + b''.join(struct.pack('>I', c) for c in crcs)


def frame_len(payload_len):
    return 28 + payload_len + 4


def needed_sizes(N, C):
    """Size of every V1 frame a transfer with N chunks of nominal C may need."""
    return {
        'MANIFEST': frame_len(60 + 4 * N),
        'REQUEST_MANIFEST': frame_len(0),
        'DATA(nominal)': frame_len(4 + C),
        'REQUEST_DATA': frame_len((N + 7) // 8) if N else 0,
        'REQUEST_RECOVERY': frame_len(0),
        'RECOVERY_MANIFEST': frame_len(8 + 32 * N),
        'COMPLETE': frame_len(32),
        'COMPLETE_ACK': frame_len(32),
    }


# ---------- decoder (all-violations) ----------
TYPES = {1: 'MANIFEST', 2: 'REQUEST_MANIFEST', 3: 'DATA', 4: 'REQUEST_DATA',
         5: 'REQUEST_RECOVERY', 6: 'RECOVERY_MANIFEST', 7: 'COMPLETE', 8: 'COMPLETE_ACK'}
EMPTY_SHA = sha256(b'')


def decode_envelope(raw: bytes):
    v = []
    if len(raw) < 32:
        return None, ['short(<32)']
    if len(raw) > U32:
        v.append('too_long')
    magic, ver, typ, res, tid, P = HDR.unpack_from(raw, 0)
    if magic != b'TACR':
        v.append('magic')
    if ver != 1:
        v.append('version')
    if typ not in TYPES:
        v.append('type')
    if res != 0:
        v.append('reserved')
    if 32 + P != len(raw):
        v.append('payload_length_mismatch')
    if struct.unpack('>I', raw[-4:])[0] != crc32c(raw[:-4]):
        v.append('frame_crc')
    return dict(type=typ, tid=tid, payload=raw[28:-4]), v


def manifest_violations(p: bytes):
    v = []
    if len(p) < 60:
        return None, ['manifest_short']
    L, C, N, B, digest, start, count = struct.unpack_from('>QIII32sII', p, 0)
    if not 92 <= B <= U32:
        v.append('B_range')
    if C < 1:
        v.append('C_zero')
    elif C > B - 36:
        v.append('C_gt_B-36')
    if L > LMAX:
        v.append('L_gt_2^61-1')
    if C >= 1:
        n = layout_n(L, C)
        if N != n:
            v.append('N_ne_ceil(L/C)')
    if start != 0:
        v.append('start_ne_0')
    if count != N:
        v.append('count_ne_N')
    if len(p) != 60 + 4 * N:
        v.append('payload_len_ne_60+4N')
    if 92 + 4 * N > B:
        v.append('ordinary_manifest_gt_B')
    if 40 + 32 * N > B:
        v.append('recovery_manifest_gt_B')
    if L == 0 and digest != EMPTY_SHA:
        v.append('empty_digest')
    crcs = [struct.unpack_from('>I', p, 60 + 4 * k)[0] for k in range((len(p) - 60) // 4)]
    return dict(L=L, C=C, N=N, B=B, digest=digest, crcs=crcs), v


def contextual_violations(typ, p, m, state):
    """m = decoded manifest dict of the known transfer (or None if unknown)."""
    v = []
    if m is None:
        return ['unknown_transfer']
    N, C, L = m['N'], m['C'], m['L']
    if typ in (2, 5) and p:
        v.append('nonempty_control_payload')
    if typ == 3:
        if len(p) < 4:
            return ['data_short']
        i = struct.unpack_from('>I', p, 0)[0]
        if i >= N:
            v.append('index_ge_N')
        else:
            off, ln = chunk_range(L, C, i)
            if len(p) - 4 != ln:
                v.append('chunk_len')
            elif crc32c(p[4:]) != m['crcs'][i]:
                v.append('chunk_crc')
            if state.get('A') is not None and i not in state['A']:
                v.append('unrequested')
    if typ == 4:
        if len(p) != (N + 7) // 8:
            v.append('bitmap_len')
        else:
            bits = int.from_bytes(p, 'little')
            if bits == 0:
                v.append('bitmap_zero')
            if bits >> N:
                v.append('bitmap_unused_bits')
    if typ == 6:
        if len(p) < 8:
            return ['recovery_short']
        s, c = struct.unpack_from('>II', p, 0)
        if s != 0:
            v.append('recovery_start')
        if c != N:
            v.append('recovery_count')
        if len(p) != 8 + 32 * N:
            v.append('recovery_len')
        if not state.get('recovery_authorized'):
            v.append('recovery_unrequested')
    if typ in (7, 8):
        if len(p) != 32:
            v.append('digest_len')
        elif p != m['digest']:
            v.append('digest_mismatch')
        if typ == 8 and state.get('phase') != 'VERIFIED':
            v.append('ack_not_in_verified')
    return v
