#!/usr/bin/env python3
"""Deterministic test fixtures, not a production codec or state machine."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1] / 'test-vectors'
ID = bytes(range(16))
EMPTY_ID = bytes(range(16, 32))
WIDE_ID = bytes(range(32, 48))
U32 = (1 << 32) - 1
LMAX = (1 << 61) - 1


def crc(data):
    r = 0xffffffff
    for b in data:
        r ^= b
        for _ in range(8):
            r = (r >> 1) ^ (0x82f63b78 if r & 1 else 0)
    return r ^ 0xffffffff


def sha(data):
    return hashlib.sha256(data).digest()


def u32(n):
    return struct.pack('>I', n)


def frame(t, payload=b'', tid=ID, version=1, reserved=0, magic=b'TACR', declared=None):
    b = struct.pack('>4sBBH16sI', magic, version, t, reserved, tid,
                    len(payload) if declared is None else declared) + payload
    return b + u32(crc(b))


def chunks(data, c):
    return [data[i:i+c] for i in range(0, len(data), c)]


def cap(b, c):
    if not 112 <= b <= U32 or not 1 <= c <= b-36:
        return None
    n = min((b-112)//4, (b-64)//32)
    return n, c*n


def tagged_message(kind, tid, body=b'', binding=b''):
    header = struct.pack('>4sBBH16sI', b'TACR', 1, kind, 0, tid, 32 + len(body))
    preimage = b'TACR-V1-SHA256\0' + header + binding + body
    return frame(kind, body + sha(preimage), tid), preimage


def manifest_body(data, c, b, *, length=None, nominal=None, digest=None):
    return (struct.pack('>QII', len(data) if length is None else length,
                        c if nominal is None else nominal, b)
            + (sha(data) if digest is None else digest)
            + b''.join(u32(crc(chunk)) for chunk in chunks(data, c)))


def fixture_sets():
    data = b'abcdefghijklmnopqrstu'
    c, b = 9, 192
    xs = chunks(data, c)
    bad = bytes.fromhex('6062636465ca087951')
    values = [b'', b'abc', b'123456789', bytes(range(32)), xs[0], bad]
    integrity = {'algorithm': 'CRC-32C and SHA-256', 'vectors': [
        dict(input_hex=x.hex(), crc32c=f'{crc(x):08x}', sha256=sha(x).hex()) for x in values],
        'collision': {'original_hex': xs[0].hex(), 'modified_hex': bad.hex(), 'crc32c': f'{crc(bad):08x}', 'sha256_equal': False}}
    assert crc(b'123456789') == 0xe3069283 and crc(b'') == 0
    layouts = []
    for L,C in [(0,1),(1,1),(8,9),(9,9),(10,9),(21,9),(100,17),(2**32+1,17),(2**63-1,65537),(2**64-1,2**32-1),(2**64-1,1)]:
        n = L//C+bool(L%C)
        indexes = sorted(set([0,n//2,n-1])) if n else []
        layouts.append(dict(L=str(L),C=str(C),N=str(n),bitmap_bytes=str((n+7)//8),ranges=[dict(i=str(i),offset=str(i*C),length=str(min(C,L-i*C))) for i in indexes]))
    capacities = []
    for B,C in [(111,1),(112,1),(115,79),(116,80),(116,81),(127,1),(128,1),(159,9),(160,9),(192,9),(192,156),(191,156),(4096,4060),(65536,65500),(1048576,1048540),(U32,U32-36),(U32+1,1),(128,0)]:
        r=cap(B,C)
        capacities.append(dict(B=str(B),C=str(C),valid=r is not None,Ncap=None if r is None else str(r[0]),Lcap=None if r is None else str(r[1])))
    admissions=[]
    for L,C,B in [(0,1,112),(1,1,115),(1,1,116),(21,9,160),(21,9,159),(27,9,160),(28,9,160),(80,80,116),(81,80,116),((U32-36)*((U32-64)//32),U32-36,U32),((U32-36)*((U32-64)//32)+1,U32-36,U32),(2**32,1,2**32-1),(LMAX+1,1,U32),(2**62,1,4096),(0,0,160),(0,125,160),(343,17,1024)]:
        r=cap(B,C); n=(L//C+bool(L%C)) if C>0 else None
        admissions.append(dict(L=str(L),C=str(C),B=str(B),N=None if n is None else str(n),valid=r is not None and 0<=L<=r[1]))
    math = dict(layouts=layouts,capacities=capacities,admissions=admissions, invalid_layouts=[{'L':'0','C':'0'},{'L':'-1','C':'1'},{'L':'1','C':'-1'}])
    wire, invalid, sources = [], [], {}

    def positive(name, raw, manifest=None, preimage=None, **expected):
        wire.append(dict(name=name, frame_hex=raw.hex(), manifest=manifest,
                         preimage_hex=None if preimage is None else preimage.hex(),
                         expected=expected))

    def offer(name, data, c, b, tid=ID):
        raw, preimage = tagged_message(1, tid, manifest_body(data, c, b))
        sources[name] = data.hex()
        positive(name, raw, preimage=preimage, L=len(data), C=c, B=b)
        return raw[-36:-4]

    m = offer('manifest', data, c, b)
    other_id = bytes(range(48, 64))
    other_m = offer('same_object_other_id', data, c, b, other_id)
    offer('same_object_other_budget', data, c, b + 1)
    empty_m = offer('empty_manifest', b'', 1, 112, EMPTY_ID)
    offer('conflict_over_retained_budget', b'x', 1, 116, EMPTY_ID)
    offer('wide_manifest', bytes(range(10)), 1, 384, WIDE_ID)
    repeated_data = xs[0] * 2
    repeated_id = bytes(range(64, 80))
    repeated_m = offer('two_chunk_manifest', repeated_data, c, 128, repeated_id)
    positive('request_manifest', frame(2), 'manifest')
    positive('request_recovery', frame(5), 'manifest')
    for index, chunk in enumerate(xs):
        positive(f'data_{index}', frame(3, u32(index) + chunk), 'manifest', index=index)
    positive('collision_data_0', frame(3, u32(0) + bad), 'manifest', index=0,
             different_bytes=True)
    for index in range(2):
        positive(f'two_chunk_collision_{index}', frame(3, u32(index) + bad, repeated_id),
                 'two_chunk_manifest', index=index, different_bytes=True)
    for name, mask, indexes in [('request_0', 1, [0]), ('request_1', 2, [1]),
                                ('request_2', 4, [2]), ('request_0_2', 5, [0, 2]),
                                ('request_all', 7, [0, 1, 2])]:
        positive(name, frame(4, bytes([mask])), 'manifest', indexes=indexes)
    positive('wide_request_0_3_8', frame(4, b'\x09\x01', WIDE_ID), 'wide_manifest',
             indexes=[0, 3, 8])
    lists = [
        ('recovery_manifest', ID, m, 'manifest', xs),
        ('empty_recovery_shape', EMPTY_ID, empty_m, 'empty_manifest', []),
        ('two_chunk_recovery', repeated_id, repeated_m, 'two_chunk_manifest',
         [xs[0], xs[0]]),
    ]
    for name, tid, binding, offer_name, parts in lists:
        raw, preimage = tagged_message(6, tid, b''.join(sha(x) for x in parts), binding)
        positive(name, raw, offer_name, preimage)
    for prefix, tid, binding, offer_name in [
            ('', ID, m, 'manifest'), ('empty_', EMPTY_ID, empty_m, 'empty_manifest'),
            ('other_', other_id, other_m, 'same_object_other_id')]:
        for kind, name in [(7, 'complete'), (8, 'complete_ack')]:
            raw, preimage = tagged_message(kind, tid, binding=binding)
            positive(prefix + name, raw, offer_name, preimage)

    def negative(name, raw, expected, manifest=None, state=None, local_cap=U32,
                 *, first_check=False):
        label = 'expected_first_check' if first_check else 'expected_violation'
        invalid.append(dict(name=name, frame_hex=raw.hex(), **{label: expected},
                            manifest=manifest, state=state, local_cap=local_cap))

    def bytes_for(name):
        return bytes.fromhex(next(v['frame_hex'] for v in wire if v['name'] == name))

    valid = bytes_for('manifest')
    negative('short', valid[:31], 'frame_size')
    negative('truncated', valid[:-1], 'payload_length')
    negative('extra', valid + bytes(1), 'payload_length')
    negative('magic', frame(2, magic=b'BAD!'), 'magic')
    negative('version', frame(2, version=2), 'version')
    negative('type', frame(99), 'type')
    negative('reserved', frame(2, reserved=1), 'reserved')
    negative('max_payload_field', frame(2, declared=U32), 'payload_length')
    negative('bad_crc', valid[:-1] + bytes([valid[-1] ^ 1]), 'crc')
    negative('local_frame_cap', valid, 'frame_size', local_cap=len(valid)-1)
    draft1_empty = struct.pack('>QIII32sII', 0, 1, 0, 92, sha(b''), 0, 0)
    negative('draft1_empty_shape', frame(1, draft1_empty, EMPTY_ID), 'manifest_length')
    negative('over_retained_budget_data', frame(3, u32(0) + bytes(b - 35)),
             'transfer_budget', 'manifest', 'RECEIVING', first_check=True)
    for name, body, reason in [
            ('zero_C', manifest_body(data, c, b, nominal=0), 'chunk_size'),
            ('chunk_exceeds_B', manifest_body(b'', 1, 112, nominal=77), 'chunk_size'),
            ('wrong_empty_digest', manifest_body(b'', 1, 112, digest=bytes(32)), 'empty_digest'),
            ('ordinary_budget_one_short', manifest_body(b'x', 1, 115), 'ordinary_budget'),
            ('recovery_budget_one_short', manifest_body(data, c, 159), 'recovery_budget'),
            ('missing_crc', manifest_body(data, c, b)[:-4], 'manifest_length'),
            ('extra_crc', manifest_body(data, c, b) + bytes(4), 'manifest_length')]:
        raw, _ = tagged_message(1, ID, body)
        negative(name, raw, reason, first_check=name == 'ordinary_budget_one_short')
    for name, length, reason in [
            ('large_layout_empty_list', 1 << 59, 'manifest_length'),
            ('sha_length_boundary', LMAX + 1, 'object_length')]:
        raw, _ = tagged_message(1, ID, manifest_body(b'', 1, 4096, length=length))
        negative(name, raw, reason, first_check=True)
    raw, _ = tagged_message(1, ID, manifest_body(data, c, b) + bytes(1))
    negative('misaligned_crc_list', raw, 'manifest_length')
    negative('ordinary_body_corruption', frame(1, valid[28:44] + bytes([valid[44] ^ 1])
                                               + valid[45:-4]), 'manifest_tag')
    recovery_raw = bytes_for('recovery_manifest')
    negative('recovery_body_corruption', frame(6, bytes([recovery_raw[28] ^ 1])
                                               + recovery_raw[29:-4]), 'recovery_tag',
             'manifest', 'WAIT_RECOVERY')
    negative('wrong_recovery_binding', recovery_raw, 'recovery_tag',
             'same_object_other_budget', 'WAIT_RECOVERY')
    wrong_list, _ = tagged_message(6, ID, recovery_raw[28:-68], m)
    negative('short_recovery_list', wrong_list, 'recovery_length', 'manifest', 'WAIT_RECOVERY')
    negative('early_recovery_list', recovery_raw, 'phase', 'manifest', 'RECEIVING')
    for name, kind, payload, reason in [
            ('manifest_request_payload', 2, b'\x00', 'control_length'),
            ('recovery_request_payload', 5, b'\x00', 'control_length'),
            ('zero_bitmap', 4, b'\x00', 'bitmap_empty'),
            ('high_bitmap_bit', 4, b'\x81', 'bitmap_padding'),
            ('short_bitmap', 4, b'', 'bitmap_length'),
            ('extra_bitmap_byte', 4, b'\x07\x00', 'bitmap_length')]:
        negative(name, frame(kind, payload), reason, 'manifest', 'OFFERED')
    for name, payload, reason in [
            ('short_data_index', b'abc', 'data_index_length'),
            ('out_of_range_index', u32(3) + b'abc', 'data_index'),
            ('bad_tail', u32(2) + b'abcd', 'data_length'),
            ('zero_length_chunk', u32(0), 'data_length'),
            ('bad_chunk_crc', u32(0) + b'123456789', 'chunk_crc')]:
        negative(name, frame(3, payload), reason, 'manifest', 'RECEIVING')
    negative('data_before_admission', bytes_for('data_0'), 'phase', 'manifest', 'PENDING')
    negative('unknown_data', bytes_for('data_0'), 'unknown')
    negative('early_ack', bytes_for('complete_ack'), 'phase', 'manifest', 'RECEIVING')
    for kind, name, state in [(7, 'complete', 'OFFERED'), (8, 'complete_ack', 'VERIFIED')]:
        payload = bytes_for(name)[28:-4]
        negative(f'{name}_short', frame(kind, payload[:-1]), 'completion_length',
                 'manifest', state)
        negative(f'{name}_long', frame(kind, payload + bytes(1)), 'completion_length',
                 'manifest', state)
        negative(f'{name}_wrong_id', frame(kind, payload, other_id), 'completion_tag',
                 'same_object_other_id', state)
        negative(f'{name}_wrong_manifest', frame(kind, payload), 'completion_tag',
                 'same_object_other_budget', state)
        other_name = 'complete_ack' if kind == 7 else 'complete'
        negative(f'{name}_wrong_purpose', frame(kind, bytes_for(other_name)[28:-4]),
                 'completion_tag', 'manifest', state)
    return {
        'integrity.json': integrity,
        'chunk-math.json': math,
        'wire-messages.json': dict(sources=sources, vectors=wire),
        'invalid-messages.json': dict(vectors=invalid),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    for name, data in fixture_sets().items():
        content = json.dumps(data, indent=2) + '\n'
        path = ROOT / name
        if args.check:
            if path.read_text() != content:
                raise SystemExit(f'fixture drift: {name}')
        else:
            path.write_text(content)
    print('Four generated fixture files ' + ('match' if args.check else 'updated'))


if __name__ == '__main__':
    main()
