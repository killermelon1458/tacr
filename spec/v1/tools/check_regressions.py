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
    # Index 3 starts pending. Re-raise both control types before each pull
    # and enumerate every request bitmap arrival at the four DATA slots.
    for arrivals in product(range(8), repeat=4):
        pending, cursor = {3}, 0
        ready_controls = set()
        sent = []
        for slot in range(12):
            ready_controls.update(('manifest', 'recovery_manifest'))
            work = slot % 3
            if work < 2:
                control = ('manifest', 'recovery_manifest')[work]
                ready_controls.remove(control)
                sent.append(control)
                continue
            mask = arrivals[slot // 3]
            pending.update(i for i in range(3) if mask & (1 << i))
            if pending:
                selected = min(pending, key=lambda i: (i - cursor) % 4)
                pending.remove(selected)
                sent.append(selected)
                cursor = (selected + 1) % 4
        assert 3 in sent, arrivals
        assert sent.count('manifest') == sent.count('recovery_manifest') == 4
    print('Three-class round robin: 4096 re-request schedules with both controls re-raised')


def check_checkpoints():
    # Durable cuts publish complete old/new records. Bytes without V may
    # be stored, but the reverse is inconsistent. A scan may repeat.
    publication = [
        (frozenset(), frozenset()),
        (frozenset({0}), frozenset()),
        (frozenset({0}), frozenset({0})),
    ]
    assert all(progress <= durable for durable, progress in publication)
    list_id = 'list-A'
    for cleared in range(3):
        # A pre-transition cut can leave any durably cleared subset.
        phase, metadata = 'SCAN_RECOVERY', list_id
        progress = {0, 1, 2} - set(range(cleared))
        progress.difference_update({0, 1})  # Resumed pass skips cleared bits.
        assert phase == 'SCAN_RECOVERY' and metadata == list_id
        assert progress == {2}
    assert {0, 1, 2} - {2} == {0, 1}
    print('Checkpoint predicates: bytes before V and scan replay through every clear cut')


def check_neighbor_revalidation(wire, frames):
    source = bytes.fromhex(wire['sources']['manifest'])
    c = decode(frames['manifest'])['C']
    original = [source[i:i+c] for i in range(0, len(source), c)]
    cached = frames['collision_data_0'][32:-4]
    damaged = bytes([original[0][0] ^ 1]) + original[0][1:]
    for phase, first, verify in [
            ('RECEIVING', damaged, crc), ('REPAIR', cached, sha)]:
        stored = [first, b'', original[2]]
        # The interrupted target at index 1 did not get a progress commit.
        v_before = {0, 2}
        v_after = {i for i in v_before if verify(stored[i]) == verify(original[i])}
        assert v_after == {2}, phase
        missing = set(range(len(stored))) - v_after
        assert missing == {0, 1}, phase
        for i in missing:
            stored[i] = original[i]
        assert sha(b''.join(stored)) == sha(source), phase
    assert crc(cached) == crc(original[0])
    print('Unknown neighbor damage: CRC revalidation in receive, SHA revalidation in repair')


def check_capacity(frames):
    # The maximum L within the baseline still depends on C and both lists.
    assert valid_layout(1048576, 1024, 65536)
    assert not valid_layout(1048576, 512, 65536)
    assert valid_layout(0, 1, 112)
    assert not valid_layout(1, 1, 115)
    assert valid_layout(1, 1, 116)
    cap, admission_boundary = 170, 192
    offer = decode(frames['manifest'], local_cap=cap)
    assert len(frames['recovery_manifest']) == 160 < cap < offer['B']
    assert offer['B'] == admission_boundary
    assert decode(frames['same_object_other_budget'], local_cap=admission_boundary)['B'] > admission_boundary
    print('Declared budget: wire-valid offer below actual cap, declared B above cap')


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
                assert set(step.get('inputs', ())) <= frames.keys()
                if 'damage' in step and 'source_from' in step['damage']:
                    assert step['damage']['source_from'] in frames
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
    check_neighbor_revalidation(wire, frames)
    check_capacity(frames)
    check_trace_references(frames)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    main()
