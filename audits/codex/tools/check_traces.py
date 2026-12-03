#!/usr/bin/env python3
"""Directed counterexamples and small ordering models, not a TACR engine."""
from dataclasses import dataclass
import itertools
import json
import sys

from check_vectors import ROOT, crc, envelope, frame, layout, load, make_manifest, num, payload_check, sha


def coding_cases():
    integrity = load('integrity')['collision']
    original, changed = (bytes.fromhex(integrity[key]) for key in ('original_hex', 'modified_hex'))
    delta = bytes(a ^ b for a, b in zip(original, changed))
    vectors = {v['name']: bytes.fromhex(v['frame_hex']) for v in load('wire-messages')['vectors']}

    def altered(raw, start):
        result = bytearray(raw)
        for index, mask in enumerate(delta, start):
            result[index] ^= mask
        assert raw[-4:] == result[-4:]
        assert crc(raw[:-4]) == crc(result[:-4]) == num(raw[-4:])
        return bytes(result)

    recovery = vectors['recovery_manifest']
    poisoned = altered(recovery, len(recovery) - 4 - len(delta))
    _, tid, manifest = envelope(vectors['manifest'])
    context = layout(manifest)
    before = payload_check(6, envelope(recovery)[2], context)['sha256']
    after = payload_check(6, envelope(poisoned)[2], context)['sha256']
    assert before[:2] == after[:2] and before[2] != after[2]
    clean = bytes.fromhex(load('wire-messages')['sample']['object_hex'])
    stored = changed + clean[9:]
    parts = [stored[i:i + 9] for i in range(0, len(stored), 9)]
    assert sha(stored) != context[4]
    assert all(crc(part) == num(context[5][i * 4:i * 4 + 4]) for i, part in enumerate(parts))
    invalidated = [i for i, part in enumerate(parts) if sha(part).hex() != after[i]]
    assert invalidated == [0, 2]
    assert sha(clean[18:]).hex() != after[2]
    print('Recovery trace: CRC-valid list invalidates clean index 2; exact DATA[2] cannot repair it; original list conflicts')

    complete = vectors['complete']
    misbound = altered(complete, 8)
    kind, other, digest = envelope(misbound)
    assert kind == 7 and other != tid and digest == context[4]
    other_manifest = frame(1, other, manifest)
    other_context = layout(envelope(other_manifest)[2])
    assert payload_check(7, digest, other_context)['whole_sha256'] == sha(clean).hex()
    ack = frame(8, tid, digest)
    misbound_ack = altered(ack, 8)
    assert envelope(misbound_ack) == (8, other, digest)
    print('Completion trace: unchanged CRC and digest, altered ID passes a second OFFERED sender’s COMPLETE checks')

    revised_complete_payload = sha(complete[:28] + digest)
    revised_complete = frame(7, tid, revised_complete_payload)
    changed_complete = altered(revised_complete, 8)
    assert envelope(changed_complete)[2] != sha(changed_complete[:28] + digest)
    revised_ack = frame(8, tid, sha(ack[:28] + digest))
    changed_ack = altered(revised_ack, 8)
    assert envelope(changed_ack)[2] != sha(changed_ack[:28] + digest)

    recovery_list = envelope(recovery)[2]
    revised_header = frame(6, tid, recovery_list + bytes(32))[:28]
    revised_recovery = frame(6, tid, recovery_list + sha(revised_header + recovery_list))
    changed_recovery = altered(revised_recovery, len(recovery) - 4 - len(delta))
    assert len(revised_recovery) == 72 + 32 * context[2]
    assert revised_recovery[-36:-4] == sha(revised_recovery[:-36])
    assert changed_recovery[-36:-4] != sha(changed_recovery[:-36])
    print('Proposed preimages: both revised terminal checks and the revised recovery check reject the same bit deltas')

    small = frame(1, tid, make_manifest(b'', 1, 92))
    bigger = frame(1, tid, make_manifest(b'x', 1, 96))
    assert len(small) == layout(envelope(small)[2])[3] == 92
    assert len(bigger) == layout(envelope(bigger)[2])[3] == 96
    assert len(bigger) > layout(envelope(small)[2])[3]
    print('Conflict trace: same-key valid MANIFEST is 96 bytes, existing B is 92')
    return {
        'TACR-001': {'complete_A': complete.hex(), 'corrupted_complete_for_B': misbound.hex(),
                     'manifest_B': other_manifest.hex(), 'ack_A': ack.hex(),
                     'corrupted_ack_for_B': misbound_ack.hex(),
                     'expected': 'A frame from A cannot complete or confirm B after corruption'},
        'TACR-002': {'original_manifest': vectors['manifest'].hex(),
                     'collision_data': vectors['collision_data_0'].hex(),
                     'recovery_original': recovery.hex(), 'recovery_corrupted': poisoned.hex(),
                     'invalidated_indexes': invalidated,
                     'expected': 'Reject corrupted recovery list, accept a later authentic-in-origin copy'},
        'TACR-004': {'retained_manifest': small.hex(), 'incoming_manifest': bigger.hex(),
                     'expected': 'Apply a single documented conflict predicate after validating the candidate'}
    }


@dataclass
class Receiver:
    # Single-chunk durable ordering experiment. Network flags are ephemeral.
    disk: bytes = b'?'
    valid: bool = False
    authorized: bool = False
    phase: str = 'RECEIVING'

    def receive(self, byte):
        if self.phase == 'RECEIVING' and self.authorized and not self.valid and byte == b'x':
            self.disk = byte
            self.valid = True

    def verify(self):
        if self.valid and sha(self.disk) == sha(b'x'):
            self.phase = 'VERIFIED'


def ordering_checks():
    for order in itertools.permutations(('data_before', 'authorization', 'data_after')):
        receiver = Receiver()
        for event in order:
            if event == 'authorization':
                receiver.authorized = True
            else:
                receiver.receive(b'x')
        receiver.verify()
        assert (receiver.phase == 'VERIFIED') == (order[-1] != 'authorization')
        receiver.receive(b'?')
        assert receiver.disk == (b'x' if receiver.valid else b'?')
    for cut in range(6):
        # 1 authorize, 2 volatile write, 3 barrier, 4 V commit, 5 verified commit.
        receiver = Receiver(disk=b'x' if cut >= 3 else b'?', valid=cut >= 4,
                            authorized=cut >= 1, phase='VERIFIED' if cut >= 5 else 'RECEIVING')
        assert not receiver.valid or receiver.disk == b'x'
        assert receiver.phase != 'VERIFIED' or receiver.valid
        if not receiver.authorized:
            receiver.authorized = True
        receiver.receive(b'x')
        receiver.verify()
        assert receiver.phase == 'VERIFIED'
    for cut in range(5):
        # 1 sender tombstone, 2 release, 3 ACK handoff, 4 receiver ACK commit.
        tombstone, source, confirmed = cut >= 1, cut < 2, cut >= 4
        assert source or tombstone
        assert not confirmed or tombstone
        if not confirmed:
            tombstone = True  # A repeated COMPLETE either commits or observes the terminal record.
            confirmed = tombstone
        assert confirmed
    # The original pending bitmap may be lost; repair invalidation clears A.
    original_v, original_a, mismatch = {0, 1, 2}, {0, 1, 2}, {0}
    repair_v, repair_a = original_v - mismatch, original_a - mismatch
    missing = {0, 1, 2} - repair_v
    assert not (missing & repair_a) and missing == {0}
    # Sending a valid late response in repair requires a new request, not a new wire token.
    repair_a |= missing
    assert 0 in repair_a
    # Strict ascending can starve index 1 if a copy of the old request arrives each time.
    pending = {1}
    for _ in range(20):
        pending.add(0)
        chosen = min(pending)
        pending.remove(chosen)
        assert chosen == 0
    assert pending == {1}
    print('Ordering models: 6 reorderings, 6 receiver cuts, 5 completion cuts, repair reselection and ascending starvation prefix')


if __name__ == '__main__':
    cases = coding_cases()
    path = ROOT / 'audit/fixtures/directed-wire-cases.json'
    body = json.dumps(cases, indent=2) + '\n'
    if sys.argv[1:] == ['--write-fixtures']:
        path.write_text(body)
    else:
        assert not sys.argv[1:] and path.read_text() == body
    ordering_checks()
