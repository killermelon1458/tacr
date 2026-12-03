#!/usr/bin/env python3
"""Reviewer-independent TACR primitives (Draft 1 and proposed Draft 2 layouts).

Written by the independent reviewer from specification text. Does not import or copy
canonical generate_vectors.py / verify_vectors.py or the Codex audit tools.

Two structurally different CRC-32C implementations are cross-checked on every import:
  * crc32c_msb : non-reflected MSB-first register on bit-reversed input (poly 0x1EDC6F41)
  * crc32c_tab : reflected table-driven (poly 0x82F63B78)

Draft 2 layout is PARAMETERIZED (D2Layout) because no committed candidate exists yet.
The default parameters reproduce the D2-DESIGN-01 proposal direction:
  MANIFEST payload  = L u64 | C u32 | B u32 | whole SHA-256 | N x CRC u32 | tag M
  RECOVERY payload  = N x SHA-256 | tag R
  COMPLETE / ACK    = tag
  tag(type)         = SHA256(prefix || H || extra)   H = 28-octet header with final P
"""
import hashlib
import struct

U32 = (1 << 32) - 1
U64 = (1 << 64) - 1
SHA_LMAX = (1 << 61) - 1

# ---------------------------------------------------------------- integrity
def _rev(x, w):
    r = 0
    for _ in range(w):
        r = (r << 1) | (x & 1)
        x >>= 1
    return r


def crc32c_msb(data: bytes) -> int:
    reg = 0xFFFFFFFF
    for b in data:
        reg ^= _rev(b, 8) << 24
        for _ in range(8):
            reg = ((reg << 1) ^ 0x1EDC6F41) & U32 if reg & 0x80000000 else (reg << 1) & U32
    return _rev(reg, 32) ^ 0xFFFFFFFF


_TAB = []
for _n in range(256):
    _c = _n
    for _ in range(8):
        _c = (_c >> 1) ^ 0x82F63B78 if _c & 1 else _c >> 1
    _TAB.append(_c)


def crc32c_tab(data: bytes) -> int:
    c = 0xFFFFFFFF
    for b in data:
        c = _TAB[(c ^ b) & 0xFF] ^ (c >> 8)
    return c ^ 0xFFFFFFFF


crc32c = crc32c_tab

# External anchors: RFC 3720 B.4 and the common check value.
_ANCHORS = [
    (b'123456789', 0xE3069283),
    (bytes(32), 0x8A9136AA),
    (b'\xff' * 32, 0x62A8AB43),
    (bytes(range(32)), 0x46DD794E),
    (bytes(range(31, -1, -1)), 0x113FDB5C),
    (b'', 0x00000000),
]
for _d, _v in _ANCHORS:
    assert crc32c_msb(_d) == _v == crc32c_tab(_d), (_d, hex(_v))


def sha256(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


# ---------------------------------------------------------------- generic math
def layout_n(L, C):
    if L < 0 or C <= 0:
        raise ValueError('layout')
    return L // C + (1 if L % C else 0)


def chunk(obj: bytes, C: int, i: int) -> bytes:
    return obj[i * C:min((i + 1) * C, len(obj))]


def bitmap(indexes, n):
    out = bytearray(n // 8 + (1 if n % 8 else 0))
    for i in indexes:
        out[i // 8] |= 1 << (i % 8)
    return bytes(out)


# ---------------------------------------------------------------- envelope
HDR = struct.Struct('>4sBBH16sI')


def header(t, tid, P, version=1):
    return HDR.pack(b'TACR', version, t, 0, tid, P)


def frame(t, tid, payload, version=1):
    body = header(t, tid, len(payload), version) + payload
    return body + struct.pack('>I', crc32c(body))


def parse_envelope(f: bytes):
    """Return (type, tid, payload) or raise ValueError. Envelope checks only."""
    if len(f) < 32:
        raise ValueError('short')
    magic, ver, t, rsv, tid, P = HDR.unpack_from(f)
    if magic != b'TACR' or ver != 1 or rsv != 0 or not 1 <= t <= 8:
        raise ValueError('header')
    if len(f) != 32 + P:
        raise ValueError('length')
    if struct.unpack('>I', f[-4:])[0] != crc32c(f[:-4]):
        raise ValueError('crc')
    return t, tid, f[28:28 + P]


# ---------------------------------------------------------------- Draft 1
class D1:
    @staticmethod
    def manifest(tid, obj, C, B):
        L, N = len(obj), layout_n(len(obj), C)
        crcs = b''.join(struct.pack('>I', crc32c(chunk(obj, C, i))) for i in range(N))
        pl = struct.pack('>QIII', L, C, N, B) + sha256(obj) + struct.pack('>II', 0, N) + crcs
        return frame(1, tid, pl)

    @staticmethod
    def recovery(tid, obj, C):
        N = layout_n(len(obj), C)
        return frame(6, tid, struct.pack('>II', 0, N) + b''.join(sha256(chunk(obj, C, i)) for i in range(N)))

    @staticmethod
    def complete(tid, obj, ack=False):
        return frame(8 if ack else 7, tid, sha256(obj))

    @staticmethod
    def complete_accept(f, tid, retained_digest, ack=False):
        """Draft 1 rule: envelope OK, right type, payload == retained whole digest."""
        t, ftid, pl = parse_envelope(f)
        return t == (8 if ack else 7) and ftid == tid and pl == retained_digest

    @staticmethod
    def parse_manifest(pl):
        L, C, N, B = struct.unpack_from('>QIII', pl)
        dig = pl[20:52]
        s, cnt = struct.unpack_from('>II', pl, 52)
        crcs = [struct.unpack_from('>I', pl, 60 + 4 * i)[0] for i in range((len(pl) - 60) // 4)]
        return dict(L=L, C=C, N=N, B=B, digest=dig, start=s, count=cnt, crcs=crcs)


# ---------------------------------------------------------------- Draft 2 (parameterized)
class D2Layout:
    """Proposed Draft 2 layout. prefix=b'' models a no-prefix variant."""

    def __init__(self, prefix=b'TACR-V1-SHA256\x00', manifest_fixed=48, tag_len=32):
        self.prefix = prefix
        self.MF = manifest_fixed      # L(8)+C(4)+B(4)+digest(32)
        self.T = tag_len

    # frame sizes ------------------------------------------------------
    def size_manifest(self, N):
        return 32 + self.MF + 4 * N + self.T

    def size_recovery(self, N):
        return 32 + 32 * N + self.T

    def size_data(self, clen):
        return 32 + 4 + clen

    def size_request(self, N):
        return 32 + N // 8 + (1 if N % 8 else 0)

    def size_complete(self):
        return 32 + self.T

    # tags ---------------------------------------------------------------
    def tag(self, t, tid, P, *parts):
        return sha256(self.prefix + header(t, tid, P) + b''.join(parts))

    def manifest_body(self, obj, C, B):
        L, N = len(obj), layout_n(len(obj), C)
        crcs = b''.join(struct.pack('>I', crc32c(chunk(obj, C, i))) for i in range(N))
        return struct.pack('>QII', L, C, B) + sha256(obj) + crcs

    def manifest(self, tid, obj, C, B):
        body = self.manifest_body(obj, C, B)
        P = len(body) + self.T
        M = self.tag(1, tid, P, body)
        return frame(1, tid, body + M), M

    def recovery(self, tid, obj, C, M):
        N = layout_n(len(obj), C)
        body = b''.join(sha256(chunk(obj, C, i)) for i in range(N))
        P = len(body) + self.T
        return frame(6, tid, body + self.tag(6, tid, P, M, body))

    def complete(self, tid, M, ack=False):
        t = 8 if ack else 7
        return frame(t, tid, self.tag(t, tid, self.T, M))

    # validation -----------------------------------------------------------
    def check_manifest(self, f, local_cap=U32):
        """Checked validation in an overflow-free order. Returns dict or raises."""
        if len(f) > local_cap:
            raise ValueError('local cap')
        t, tid, pl = parse_envelope(f)
        if t != 1:
            raise ValueError('type')
        P = len(pl)
        if P < self.MF + self.T or (P - self.MF - self.T) % 4:
            raise ValueError('shape')
        n_wire = (P - self.MF - self.T) // 4          # bounded by 2^30
        L, C, B = struct.unpack_from('>QII', pl)
        if C == 0:
            raise ValueError('C=0')
        if L // C + (1 if L % C else 0) != n_wire:    # no multiplication of untrusted N
            raise ValueError('N mismatch')
        N = n_wire
        if not (C <= B - 36 if B >= 36 else False):
            raise ValueError('C>B-36')
        if self.size_manifest(N) > B or self.size_recovery(N) > B or len(f) > B:
            raise ValueError('budget')
        if L == 0 and pl[16:48] != sha256(b''):
            raise ValueError('empty digest')
        body, M = pl[:-self.T], pl[-self.T:]
        if self.tag(1, tid, P, body) != M:
            raise ValueError('tag')
        return dict(tid=tid, L=L, C=C, B=B, N=N, digest=pl[16:48], M=M,
                    crcs=[struct.unpack_from('>I', pl, 48 + 4 * i)[0] for i in range(N)])

    def check_recovery(self, f, tid, N, M):
        t, ftid, pl = parse_envelope(f)
        if t != 6 or ftid != tid or len(pl) != 32 * N + self.T:
            raise ValueError('shape')
        body, R = pl[:-self.T], pl[-self.T:]
        if self.tag(6, tid, len(pl), M, body) != R:
            raise ValueError('tag')
        return [body[32 * i:32 * i + 32] for i in range(N)]

    def complete_accept(self, f, tid, M, ack=False):
        t, ftid, pl = parse_envelope(f)
        want = 8 if ack else 7
        return t == want and ftid == tid and len(pl) == self.T and pl == self.tag(want, tid, self.T, M)

    # closed forms under test (from proposal text) --------------------------
    def ncap_closed(self, B):
        a = B - (32 + self.MF + self.T)
        b = B - (32 + self.T)
        if a < 0:
            return None
        return min(a // 4, b // 32)


# ---------------------------------------------------------------- CRC-preserving mutation
def crc_preserving_mutation(msg: bytes, lo: int, hi: int, must_include=None):
    """Return an XOR mask confined to bytes [lo,hi) of msg such that crc32c(msg ^ mask) ==
    crc32c(msg), mask != 0. Found by GF(2) null-space of the CRC's linear part; no
    bit-order assumption. must_include: optional bit index (relative to lo*8) that the
    mask must flip."""
    n = len(msg)
    base = crc32c(bytes(n))
    cols = []
    for bit in range((hi - lo) * 8):
        e = bytearray(n)
        e[lo + bit // 8] = 1 << (bit % 8)
        cols.append(crc32c(bytes(e)) ^ base)   # linear contribution of that bit
    # Gaussian elimination tracking combinations
    basis = {}   # pivot -> (vector, combo bitmask)
    for j, v in enumerate(cols):
        combo = 1 << j
        while v:
            p = v.bit_length() - 1
            if p in basis:
                bv, bc = basis[p]
                v ^= bv
                combo ^= bc
            else:
                basis[p] = (v, combo)
                break
        if v == 0 and (must_include is None or (combo >> must_include) & 1):
            mask = bytearray(n)
            for k in range(len(cols)):
                if (combo >> k) & 1:
                    mask[lo + k // 8] ^= 1 << (k % 8)
            out = bytes(a ^ b for a, b in zip(msg, mask))
            assert out != msg and crc32c(out) == crc32c(msg)
            return bytes(mask)
    raise RuntimeError('no null vector in range')


def xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


if __name__ == '__main__':
    print('crc32c anchors OK (two implementations)')
