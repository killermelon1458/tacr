#!/usr/bin/env python3
"""Check selected Draft 2 transitions with small abstract fault probes."""
from itertools import product
from verify_vectors import crc, decode, load, sha, valid_layout


def wire_records():
    wire = load('wire-messages.json')
    return wire, {item['name']: bytes.fromhex(item['frame_hex']) for item in wire['vectors']}


def check_repair(wire, frames):
    for offer, collision_names, recovery, expected in [
            ('manifest', ['collision_data_0'], 'recovery_manifest', {0}),
            ('two_chunk_manifest', ['two_chunk_collision_0', 'two_chunk_collision_1'],
             'two_chunk_recovery', {0, 1})]:
        manifest = decode(frames[offer])
        source = bytes.fromhex(wire['sources'][offer])
        manifest['source'] = source
        c = manifest['C']
        original = [source[i:i+c] for i in range(0, len(source), c)]
        stored = original.copy()
        for name in collision_names:
            raw = frames[name]
            index = decode(raw, manifest, 'RECEIVING')['index']
            stored[index] = raw[32:-4]
            assert crc(stored[index]) == crc(original[index])
            if offer == 'manifest':
                assert raw[-4:] == frames['data_0'][-4:]
        assert sha(b''.join(stored)) != sha(source)
        decode(frames[recovery], manifest, 'WAIT_RECOVERY')
        hashes = frames[recovery][28:-36]
        invalid = {i for i, chunk in enumerate(stored)
                   if sha(chunk) != hashes[i*32:(i+1)*32]}
        assert invalid == expected
        for i in invalid:
            stored[i] = original[i]
        assert b''.join(stored) == source
    print('Repair arithmetic: one and two simultaneous CRC-colliding ranges')


def check_scheduling():
    # Try every four-index arrival prefix of length four. Index 3 is
    # initially pending and must reach handoff within four eligible pulls.
    trials = 0
    for arrivals in product(range(8), repeat=4):
        pending, cursor = {3}, 0
        sent = []
        for mask in arrivals:
            pending.update(i for i in range(3) if mask & (1 << i))
            if not pending:
                continue
            selected = min(pending, key=lambda i: (i - cursor) % 4)
            pending.remove(selected)
            sent.append(selected)
            cursor = (selected + 1) % 4
        assert 3 in sent, arrivals
        trials += 1
    print(f'Cursor fairness: {trials} bounded re-request schedules')


def check_checkpoints():
    # Durable cuts publish complete old/new records. Bytes without V may
    # be stored, but the reverse is inconsistent. A scan may repeat.
    publication = [
        (frozenset(), frozenset()),
        (frozenset({0}), frozenset()),
        (frozenset({0}), frozenset({0})),
    ]
    assert all(progress <= durable for durable, progress in publication)
    old = ('SCAN_RECOVERY', 'list-A', frozenset({0, 1, 2}))
    new = ('REPAIR', 'list-A', frozenset({1, 2}))
    for commits in (False, True):
        phase, metadata, progress = new if commits else old
        assert metadata == 'list-A'
        if phase == 'REPAIR':
            assert {0, 1, 2} - progress == {0}
    affected = {0, 1}
    assert new[2] - affected == {2}
    print('Checkpoint predicates: bytes before progress, repair publication, uncertain neighbor')


def check_capacity():
    # The maximum L within the baseline still depends on C and both lists.
    assert valid_layout(1048576, 1024, 65536)
    assert not valid_layout(1048576, 512, 65536)
    assert valid_layout(0, 1, 112)
    assert not valid_layout(1, 1, 115)
    assert valid_layout(1, 1, 116)


def check_trace_references(frames):
    invalid = {v['name'] for v in load('invalid-messages.json')['vectors']}
    operations = {'setup', 'receive', 'accept', 'retry', 'pull', 'work', 'expire',
                  'release', 'restart', 'resume', 'purge', 'repeat', 'substitute_source'}
    names = set()
    cuts = set()
    for filename in ('transfer-scenarios.json', 'recovery-scenarios.json'):
        for trace in load(filename)['scenarios']:
            assert trace['name'] not in names and trace['steps']
            names.add(trace['name'])
            for step in trace['steps']:
                assert step['op'] in operations and isinstance(step['expect'], dict)
                for key in ('frame', 'input', 'source_from', 'manifest'):
                    if key in step:
                        assert step[key] in frames or (key == 'frame' and step[key] in invalid)
                for key in ('frame', 'manifest'):
                    reference = step['expect'].get(key)
                    assert reference is None or reference in frames
                if 'cut' in step:
                    cuts.add(step['cut'])
                assert set(step['expect'].get('handed_off_includes', ())) <= frames.keys()
    print(f'Scenario structure and frame references: {len(names)} traces, {len(cuts)} distinct cuts')


def main():
    wire, frames = wire_records()
    check_repair(wire, frames)
    check_scheduling()
    check_checkpoints()
    check_capacity()
    check_trace_references(frames)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    main()
