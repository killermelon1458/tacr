#!/usr/bin/env python3
"""Check golden byte encodings and fixture predicates independently of the generator."""
import argparse
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1] / 'test-vectors'
MAX = (1 << 32) - 1


def load(name):
    return json.loads((ROOT / name).read_text())


def reverse(value, bits):
    return int(f'{value:0{bits}b}'[::-1], 2)


def crc(data):
    reg = MAX
    for octet in data:
        reg ^= reverse(octet, 8) << 24
        for _ in range(8):
            carry = reg >> 31
            reg = (reg << 1) & MAX
            if carry:
                reg ^= 0x1EDC6F41
    return reverse(reg, 32) ^ MAX


def sha(data):
    return hashlib.sha256(data).digest()


def uint(data):
    return int.from_bytes(data, 'big')


def binary(number, count):
    return number.to_bytes(count, 'big')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def frame_sizes(n, c):
    header_and_trailer = 28 + 4
    ordinary = header_and_trailer + 8 + 4 + 4 + 32 + n * 4 + 32
    recovery = header_and_trailer + n * 32 + 32
    return ordinary, recovery, header_and_trailer + 4 + c, header_and_trailer + (n+7)//8, 64


def valid_layout(length, c, b):
    return (0 <= length < 2**61 and 112 <= b <= MAX and 0 < c
            and max(frame_sizes((length+c-1)//c, c)) <= b)


def tag(raw, body=b'', binding=b''):
    preimage = b'TACR-V1-SHA256' + bytes(1) + raw[:28] + binding + body
    return sha(preimage), preimage


def decode(raw, known=None, state=None, local_cap=MAX):
    require(32 <= len(raw) <= local_cap, 'frame_size')
    require(raw[:4] == b'TACR', 'magic')
    require(raw[4] == 1, 'version')
    kind = raw[5]
    require(1 <= kind <= 8, 'type')
    require(raw[6:8] == bytes(2), 'reserved')
    require(uint(raw[24:28]) == len(raw) - 32, 'payload_length')
    require(uint(raw[-4:]) == crc(raw[:-4]), 'crc')
    payload = raw[28:-4]
    tid = raw[8:24]

    if kind == 1:
        require(len(payload) >= 80, 'manifest_length')
        n, remainder = divmod(len(payload) - 80, 4)
        require(remainder == 0, 'manifest_length')
        length, c, b = uint(payload[:8]), uint(payload[8:12]), uint(payload[12:16])
        require(112 <= b <= MAX, 'declared_budget')
        require(1 <= c <= b-36, 'chunk_size')
        require(length < 2**61, 'object_length')
        full_chunks, tail = divmod(length, c)
        require(n == full_chunks + bool(tail), 'manifest_length')
        require(len(raw) <= b, 'ordinary_budget')
        require(n <= (b-64)//32, 'recovery_budget')
        require(length != 0 or payload[16:48] == sha(b''), 'empty_digest')
        digest, preimage = tag(raw, payload[:-32])
        require(payload[-32:] == digest, 'manifest_tag')
        return dict(L=length, C=c, B=b, N=n, tid=tid, digest=digest, preimage=preimage)

    require(known is not None and known['tid'] == tid, 'unknown')
    require(len(raw) <= known['B'], 'transfer_budget')
    eligible = {
        2: {'OFFERED'}, 3: {'RECEIVING'}, 4: {'OFFERED'}, 5: {'OFFERED'},
        6: {'WAIT_RECOVERY'}, 7: {'OFFERED'}, 8: {'VERIFIED'},
    }
    require(state in eligible[kind], 'phase')
    n, c = known['N'], known['C']
    if kind in (2, 5):
        require(not payload, 'control_length')
        return {}
    if kind == 3:
        require(len(payload) >= 4, 'data_index_length')
        i, chunk = uint(payload[:4]), payload[4:]
        require(i < n, 'data_index')
        require(len(chunk) == min(c, known['L']-i*c), 'data_length')
        require(crc(chunk) == crc(known['source'][i*c:(i+1)*c]), 'chunk_crc')
        return dict(index=i, different_bytes=chunk != known['source'][i*c:(i+1)*c])
    if kind == 4:
        require(len(payload) == (n+7)//8, 'bitmap_length')
        mask = int.from_bytes(payload, 'little')
        require(mask >> n == 0, 'bitmap_padding')
        require(mask != 0, 'bitmap_empty')
        return dict(indexes=[i for i in range(n) if mask & (1 << i)])
    if kind == 6:
        require(len(payload) == 32*(n+1), 'recovery_length')
        digest, preimage = tag(raw, payload[:-32], known['digest'])
        require(digest == payload[-32:], 'recovery_tag')
        return dict(preimage=preimage)
    require(len(payload) == 32, 'completion_length')
    digest, preimage = tag(raw, binding=known['digest'])
    require(payload == digest, 'completion_tag')
    return dict(preimage=preimage)


def verify_math():
    math = load('chunk-math.json')
    for v in math['layouts']:
        length, c, n, bitmap = (int(v[k]) for k in ('L', 'C', 'N', 'bitmap_bytes'))
        assert n == (length+c-1)//c and bitmap == (n+7)//8, v
        for row in v['ranges']:
            i, offset, size = (int(row[k]) for k in ('i', 'offset', 'length'))
            assert 0 <= i < n and offset == i*c and 0 < size == min(length, (i+1)*c)-offset
    for v in math['invalid_layouts']:
        assert int(v['L']) < 0 or int(v['C']) <= 0
    for v in math['capacities']:
        b, c = int(v['B']), int(v['C'])
        assert v['valid'] == valid_layout(0, c, b), v
        if v['valid']:
            n, length = int(v['Ncap']), int(v['Lcap'])
            assert max(frame_sizes(n, c)) <= b < max(frame_sizes(n+1, c)), v
            assert length == c*n and valid_layout(length, c, b), v
            assert not valid_layout(length+1, c, b), v
    for v in math['admissions']:
        length, c, b = (int(v[k]) for k in ('L', 'C', 'B'))
        assert v['valid'] == valid_layout(length, c, b), v
        assert v['N'] == (str((length+c-1)//c) if c else None), v
    for b in range(112, 3000):
        n = 0
        while max(frame_sizes(n+1, 1)) <= b:
            n += 1
        assert n == min((b-112)//4, (b-64)//32)
    print('Math fixture counts:', {name: len(rows) for name, rows in math.items()},
          'and 2888 enumerated capacities')


def verify_integrity():
    integrity = load('integrity.json')
    assert crc(b'123456789') == 0xE3069283 and crc(b'') == 0
    for v in integrity['vectors']:
        data = bytes.fromhex(v['input_hex'])
        assert f'{crc(data):08x}' == v['crc32c'] and sha(data).hex() == v['sha256']
    pair = integrity['collision']
    before = bytes.fromhex(pair['original_hex'])
    after = bytes.fromhex(pair['modified_hex'])
    assert len(before) == len(after) and before != after
    assert crc(before) == crc(after) == int(pair['crc32c'], 16)
    assert sha(before) != sha(after) and not pair['sha256_equal']
    print(f"Integrity fixtures: {len(integrity['vectors'])}")


def verify_wire():
    wire = load('wire-messages.json')
    manifests = {}
    names = set()
    states = {2: 'OFFERED', 3: 'RECEIVING', 4: 'OFFERED', 5: 'OFFERED',
              6: 'WAIT_RECOVERY', 7: 'OFFERED', 8: 'VERIFIED'}
    for v in wire['vectors']:
        raw = bytes.fromhex(v['frame_hex'])
        kind, name = raw[5], v['name']
        assert name not in names, name
        names.add(name)
        known = manifests.get(v['manifest'])
        decoded = decode(raw, known, states.get(kind))
        if kind == 1:
            source = bytes.fromhex(wire['sources'][name])
            c = decoded['C']
            assert len(source) == decoded['L'] and raw[44:76] == sha(source), name
            assert raw[76:-36] == b''.join(binary(crc(source[i:i+c]), 4)
                                          for i in range(0, len(source), c)), name
            decoded['source'] = source
            manifests[name] = decoded
        if kind == 6:
            source, c = known['source'], known['C']
            assert raw[28:-36] == b''.join(sha(source[i:i+c])
                                          for i in range(0, len(source), c)), name
        for key, value in v['expected'].items():
            assert decoded[key] == value, (name, key)
        assert (decoded['preimage'].hex() if 'preimage' in decoded else None) == v['preimage_hex']
    assert set(wire['sources']) == set(manifests)
    invalid = load('invalid-messages.json')['vectors']
    failures = set()
    for v in invalid:
        raw = bytes.fromhex(v['frame_hex'])
        assert v['name'] not in failures
        failures.add(v['name'])
        try:
            decode(raw, manifests.get(v['manifest']), v['state'], v['local_cap'])
        except ValueError as exc:
            expectations = {'expected_violation', 'expected_first_check'} & v.keys()
            assert len(expectations) == 1, v['name']
            expected = v[expectations.pop()]
            assert str(exc) == expected, (v['name'], exc)
        else:
            raise AssertionError(f"accepted {v['name']}")
    print(f"Wire fixtures: {len(names)} valid encodings and {len(failures)} specified rejection checks")


def emit_crypto_cases():
    for v in load('integrity.json')['vectors']:
        for algorithm in ('crc32c', 'sha256'):
            print(algorithm, v['input_hex'], v[algorithm], sep='\t')
    for v in load('wire-messages.json')['vectors']:
        raw = v['frame_hex']
        print('crc32c', raw[:-8], raw[-8:], sep='\t')
        if v['preimage_hex'] is not None:
            print('sha256', v['preimage_hex'], raw[-72:-8], sep='\t')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    parser = argparse.ArgumentParser()
    parser.add_argument('--crypto-cases', action='store_true')
    if parser.parse_args().crypto_cases:
        emit_crypto_cases()
    else:
        verify_math()
        verify_integrity()
        verify_wire()
