#!/usr/bin/env python3
"""Independent Draft 1 scalar and byte checks. No imports from the package."""
import io
import hashlib
import json
import random
import runpy
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / 'tacr-v1-draft1/test-vectors'
MAX = 2**32 - 1


def load(name):
    return json.loads((VECTORS / (name + '.json')).read_text())


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def reflect(value, width):
    return int(f'{value:0{width}b}'[::-1], 2)


def crc(data):
    # Most-significant-bit polynomial division, unlike both supplied tools.
    register = MAX
    for byte in data:
        register ^= reflect(byte, 8) << 24
        for _ in range(8):
            top = register >> 31
            register = ((register << 1) & MAX) ^ (0x1EDC6F41 if top else 0)
    return reflect(register, 32) ^ MAX


def sha(data):
    return hashlib.sha256(data).digest()


def num(data):
    return int.from_bytes(data, 'big')


def word(value, width=4):
    return value.to_bytes(width, 'big')


def frame(kind, tid, payload=b''):
    body = b'TACR' + bytes((1, kind, 0, 0)) + tid + word(len(payload)) + payload
    return body + word(crc(body))


def envelope(raw):
    require(32 <= len(raw) <= MAX, 'envelope')
    require(raw[:5] == b'TACR\x01' and 1 <= raw[5] <= 8 and raw[6:8] == bytes(2), 'envelope')
    require(num(raw[24:28]) == len(raw) - 32 and crc(raw[:-4]) == num(raw[-4:]), 'envelope')
    return raw[5], raw[8:24], raw[28:-4]


def pieces(length, size):
    require(length >= 0 and size > 0, 'invalid layout')
    return 0 if not length else 1 + (length - 1) // size


def bitmap_bytes(count):
    return (count + 7) >> 3


def sizes(count, chunk):
    # Nominal layout bounds, including DATA and request bounds even when empty.
    return (32 + 60 + 4 * count, 32, 32 + 4 + chunk, 32 + bitmap_bytes(count),
            32, 32 + 8 + 32 * count, 64, 64)


def capacity(budget, chunk):
    if not (92 <= budget <= MAX and 1 <= chunk <= budget - 36):
        return None
    # Search the candidate counts, independent of the closed-form formula.
    low, high = 0, MAX + 1
    while low + 1 < high:
        middle = (low + high) // 2
        if max(sizes(middle, chunk)) <= budget:
            low = middle
        else:
            high = middle
    return low, min(low * chunk, 2**61 - 1)


def allowed(length, chunk, budget):
    return (0 <= length < 2**61 and 92 <= budget <= MAX and chunk > 0
            and pieces(length, chunk) <= MAX and max(sizes(pieces(length, chunk), chunk)) <= budget)


def layout(payload):
    require(len(payload) >= 60, 'manifest')
    length, chunk, count, budget = (num(payload[a:b]) for a, b in ((0, 8), (8, 12), (12, 16), (16, 20)))
    digest = payload[20:52]
    require(allowed(length, chunk, budget), 'manifest')
    require(count == pieces(length, chunk) and num(payload[52:56]) == 0 and
            num(payload[56:60]) == count and len(payload) == 60 + 4 * count, 'manifest')
    require(length != 0 or digest == sha(b''), 'manifest')
    return length, chunk, count, budget, digest, payload[60:]


def make_manifest(obj, chunk, budget):
    parts = [obj[i:i + chunk] for i in range(0, len(obj), chunk)]
    return (word(len(obj), 8) + word(chunk) + word(len(parts)) + word(budget) + sha(obj)
            + word(0) + word(len(parts)) + b''.join(word(crc(part)) for part in parts))


def payload_check(kind, payload, context=None):
    if kind == 1:
        return layout(payload)
    if kind in (2, 5):
        require(not payload, 'payload')
        return {}
    require(context is not None, 'context')
    length, chunk, count, _, digest, checks = context
    if kind == 3:
        i = num(payload[:4])
        data = payload[4:]
        require(len(payload) >= 4 and i < count and len(data) == min(chunk, length - i * chunk)
                and crc(data) == num(checks[i * 4:i * 4 + 4]), 'context')
        return {'index': i, 'bytes_hex': data.hex()}
    if kind == 4:
        bits = int.from_bytes(payload, 'little')
        require(count > 0 and len(payload) == bitmap_bytes(count) and 0 < bits < (1 << count), 'context')
        return {'indexes': [i for i in range(count) if bits & (1 << i)]}
    if kind == 6:
        require(len(payload) == 8 + 32 * count and num(payload[:4]) == 0 and
                num(payload[4:8]) == count, 'context')
        return {'start': 0, 'count': count,
                'sha256': [payload[i:i + 32].hex() for i in range(8, len(payload), 32)]}
    require(payload == digest, 'context')
    return {'whole_sha256': digest.hex()}


def check_math():
    fixtures = load('chunk-math')
    for case in fixtures['layouts']:
        length, chunk, count, width = (int(case[key]) for key in ('L', 'C', 'N', 'bitmap_bytes'))
        assert count == pieces(length, chunk) and width == bitmap_bytes(count)
        for entry in case['ranges']:
            index, offset, size = (int(entry[key]) for key in ('i', 'offset', 'length'))
            assert 0 <= index < count and offset == index * chunk
            assert size == min(chunk, length - offset)
    for case in fixtures['invalid_layouts']:
        try:
            pieces(int(case['L']), int(case['C']))
        except ValueError:
            pass
        else:
            raise AssertionError(case)
    for case in fixtures['capacities']:
        result = capacity(int(case['B']), int(case['C']))
        assert (result is not None) == case['valid']
        if result is not None:
            assert result == (int(case['Ncap']), int(case['Lcap']))
    for case in fixtures['admissions']:
        length, chunk, budget = (int(case[key]) for key in ('L', 'C', 'B'))
        assert allowed(length, chunk, budget) == case['valid']
        assert (None if chunk <= 0 else str(pieces(length, chunk))) == case['N']
    rng = random.Random(0x54414352)
    for _ in range(2000):
        length, chunk = rng.randrange(4097), rng.randrange(1, 301)
        original = rng.randbytes(length)
        ranges = list(range(0, length, chunk))
        rng.shuffle(ranges)
        rebuilt = bytearray(length)
        coverage = bytearray(length)
        for offset in ranges:
            end = min(length, offset + chunk)
            rebuilt[offset:end] = original[offset:end]
            for i in range(offset, end):
                coverage[i] += 1
        assert len(ranges) == pieces(length, chunk) and rebuilt == original
        assert coverage == bytes([1]) * length
    for budget in range(92, 513):
        count, _ = capacity(budget, 1)
        assert count == min((budget - 92) // 4, (budget - 40) // 32)
        for length in (0, 1, count, 3 * count + 1, count * (budget - 36), count * (budget - 36) + 1):
            feasible = [chunk for chunk in range(1, budget - 35) if allowed(length, chunk, budget)]
            minimum = 1 if length == 0 else (pieces(length, count) if count else budget)
            expected = minimum if minimum <= budget - 36 else None
            assert (feasible[0] if feasible else None) == expected
    for length in range(1000):
        exhaustive = next(c for c in range(56, 512) if allowed(length, c, c + 36))
        low, high = 55, 512
        while low + 1 < high:
            middle = (low + high) // 2
            if allowed(length, middle, middle + 36):
                high = middle
            else:
                low = middle
        assert high == exhaustive
    count, length = capacity(MAX, MAX - 36)
    assert (count, length) == (134217726, 576460738747433034)
    assert allowed(length, MAX - 36, MAX)
    assert not allowed(length + 1, MAX - 36, MAX)
    assert 36 + MAX - 36 == MAX and (MAX - 32) + 32 == MAX
    print('Math: 11 layouts, 3 invalid layouts, 17 capacities, 14 admissions,'
          ' 2000 shuffled layouts, 2526 minimum-C cases and 1000 tight searches')


def check_wire():
    integrity = load('integrity')
    for fixture in integrity['vectors']:
        data = bytes.fromhex(fixture['input_hex'])
        assert word(crc(data)).hex() == fixture['crc32c']
        assert sha(data).hex() == fixture['sha256']
    pair = integrity['collision']
    original, altered = (bytes.fromhex(pair[key]) for key in ('original_hex', 'modified_hex'))
    assert len(original) == len(altered) and original != altered
    assert word(crc(original)).hex() == word(crc(altered)).hex() == pair['crc32c']
    assert sha(original) != sha(altered)
    wire = load('wire-messages')
    sources = {bytes.fromhex(wire[name]['transfer_id']): bytes.fromhex(wire[name]['object_hex'])
               for name in ('sample', 'wide_sample')}
    manifests = {}
    length_negatives = 0
    for entry in wire['vectors']:
        raw = bytes.fromhex(entry['frame_hex'])
        kind, tid, payload = envelope(raw)
        assert (kind, tid.hex(), payload.hex(), len(raw)) == (
            entry['type'], entry['transfer_id'], entry['payload_hex'], entry['length'])
        assert frame(kind, tid, payload) == raw
        for broken in [raw[:i] for i in range(len(raw))] + [raw + b'\x00']:
            try:
                envelope(broken)
            except ValueError:
                length_negatives += 1
            else:
                raise AssertionError(('length mutation passed', entry['name'], len(broken)))
        decoded = entry['decoded']
        if kind == 1:
            context = layout(payload)
            length, chunk, count, budget, digest, checks = context
            manifests[tid] = context
            assert payload == make_manifest(sources.get(tid, b''), chunk, budget)
            assert (length, chunk, count, budget, digest.hex()) == tuple(
                decoded[key] for key in ('L', 'C', 'N', 'B', 'whole_sha256'))
            assert checks.hex() == ''.join(decoded['crc32c'])
        else:
            context = manifests[tid]
            assert len(raw) <= context[3]
            fields = payload_check(kind, payload, context)
            assert all(decoded[key] == value for key, value in fields.items())
            if kind == 3:
                start = fields['index'] * context[1]
                expected = sources[tid][start:start + context[1]]
                assert payload[4:] == (altered if entry['name'] == 'collision_data_0' else expected)
            if kind == 6:
                size = context[1]
                assert fields['sha256'] == [sha(sources[tid][i:i + size]).hex()
                                            for i in range(0, context[0], size)]
    authorization = {'receiver_requested_0': {0}, 'receiver_requested_all': {0, 1, 2}}
    cases = load('invalid-messages')['vectors']
    for entry in cases:
        try:
            kind, tid, payload = envelope(bytes.fromhex(entry['frame_hex']))
            state = entry['context']
            context = None if state == 'unknown' else manifests.get(tid)
            if context:
                require(len(bytes.fromhex(entry['frame_hex'])) <= context[3], 'context')
            fields = payload_check(kind, payload, context)
            if kind == 3:
                require(fields['index'] in authorization.get(state, set()), 'context')
            if kind == 6:
                require(state == 'receiver_wait_recovery_requested', 'context')
            if kind == 8:
                require(state == 'receiver_verified', 'context')
        except ValueError as error:
            assert str(error) == entry['reject_stage'], (entry, error)
        else:
            raise AssertionError(entry['name'])
    rng = random.Random(0xB17)
    accepted = 0
    for _ in range(2000):
        data = rng.randbytes(rng.randrange(161))
        try:
            envelope(data)
        except ValueError:
            continue
        accepted += 1
    assert accepted == 0
    print('Wire: 6 integrity records, collision pair, 20 canonical frames,'
          ' 20 structural and 13 context-predicate negatives, 2000 arbitrary arrays,'
          f' {length_negatives} length mutations')


def check_bundled_verifier_gap():
    script = VECTORS.parent / 'tools/verify_vectors.py'
    original = runpy.run_path(str(script))['main']

    def mutated_load(name):
        decoded = json.loads((VECTORS / name).read_text())
        if name == 'wire-messages.json':
            item = next(entry for entry in decoded['vectors'] if entry['name'] == 'request_0')
            bad_payload = b'\0'
            item['payload_hex'] = bad_payload.hex()
            item['frame_hex'] = frame(4, bytes.fromhex(item['transfer_id']), bad_payload).hex()
            item['decoded']['indexes'] = []
        return decoded

    original.__globals__['load'] = mutated_load
    with redirect_stdout(io.StringIO()):
        original()
    mutated = mutated_load('wire-messages.json')
    positive = next(entry for entry in mutated['vectors'] if entry['name'] == 'manifest')
    context = layout(envelope(bytes.fromhex(positive['frame_hex']))[2])
    try:
        payload_check(4, b'\0', context)
    except ValueError as error:
        assert str(error) == 'context'
    else:
        raise AssertionError('independent check accepted all-zero request')
    print('Verifier mutation: bundled positive check accepts an in-memory all-zero bitmap')


if __name__ == '__main__':
    check_math()
    check_wire()
    check_bundled_verifier_gap()
