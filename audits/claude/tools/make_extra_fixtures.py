#!/usr/bin/env python3
"""Supplementary single-fault fixtures (auditor-generated, own encoder). Each invalid vector is
checked to violate EXACTLY ONE rule of the auditor's decoder. Writes audit/fixtures/extra-vectors.json."""
import json, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tacr_indep import crc32c, sha256, encode, enc_manifest, decode_envelope, manifest_violations, contextual_violations
from sim import collide
ID = bytes(range(16)); OBJ = b'abcdefghijklmnopqrstu'; C, B = 9, 160
ch = [OBJ[i:i+C] for i in range(0, len(OBJ), C)]
man = enc_manifest(len(OBJ), C, 3, B, sha256(OBJ), [crc32c(x) for x in ch])
M = manifest_violations(man)[0]
out = {'note': 'Auditor-generated supplementary vectors; sample object/ID as wire-messages.json sample', 'invalid': [], 'valid': []}
def inv(name, frame, ctx, state):
    env, v = decode_envelope(frame)
    if not v:
        v = manifest_violations(env['payload'])[1] if env['type'] == 1 else contextual_violations(env['type'], env['payload'], M, state)
    assert len(v) == 1, (name, v)
    out['invalid'].append(dict(name=name, frame_hex=frame.hex(), context=ctx, single_violation=v[0]))
inv('recovery_start_nonzero', encode(6, struct.pack('>II', 1, 3) + b''.join(sha256(x) for x in ch), ID), 'receiver_wait_recovery_requested', {'recovery_authorized': True})
inv('data_payload_short', encode(3, b'\x00\x00\x00', ID), 'receiver_requested_all', {'A': {0, 1, 2}})
inv('data_empty_chunk', encode(3, struct.pack('>I', 0), ID), 'receiver_requested_all', {'A': {0, 1, 2}})
inv('complete_31_bytes', encode(7, sha256(OBJ)[:31], ID), 'sender_offered', {})
inv('complete_33_bytes', encode(7, sha256(OBJ) + b'\x00', ID), 'sender_offered', {})
inv('request_data_empty_payload', encode(4, b'', ID), 'sender_offered', {})
inv('ack_wrong_length', encode(8, sha256(OBJ)[:16], ID), 'receiver_verified', {'phase': 'VERIFIED'})
# ordinary-manifest-only budget violation: B=95, L=1, C=59 (recovery 72 fits, ordinary 96 does not)
inv('ordinary_manifest_exceeds_B', encode(1, enc_manifest(1, 59, 1, 95, sha256(b'x'), [crc32c(b'x')]), ID), 'none', {})
# valid but conflicting manifest for an accepted transfer (same ID, different object): explicit conflict case
other = b'abcdefghijklmnopqrstU'
oc = [other[i:i+C] for i in range(0, 21, C)]
out['valid'].append(dict(name='conflicting_manifest_same_id', frame_hex=encode(1, enc_manifest(21, C, 3, B, sha256(other), [crc32c(x) for x in oc]), ID).hex(),
    expect='receiver active accepted sample -> FAILED(MANIFEST_CONFLICT), metadata preserved; in VERIFIED/CONFIRMED ignored'))
# ordinary manifest exactly at budget (B=96, L=1, C=1)
out['valid'].append(dict(name='ordinary_manifest_exactly_B', frame_hex=encode(1, enc_manifest(1, 1, 1, 96, sha256(b'x'), [crc32c(b'x')]), ID).hex(), expect='valid; frame length 96 == B'))
# two simultaneous CRC collisions (chunks 0 and 1) for multi-mismatch recovery
for i in (0, 1):
    bad = collide(ch[i])
    out['valid'].append(dict(name=f'collision_data_{i}_v2', frame_hex=encode(3, struct.pack('>I', i) + bad, ID).hex(),
        expect=f'passes frame+chunk CRC for index {i}; wrong bytes; use both to test multi-mismatch repair (V={{2}} after scan)'))
out['notes'] = ['A single-fault "L > 2^61-1" MANIFEST is impossible: any such L also violates N/capacity rules (max admissible L in V1 is 576460738747433034).']
Path(sys.argv[1]).write_text(json.dumps(out, indent=2) + '\n')
print(f"{len(out['invalid'])} single-fault invalid + {len(out['valid'])} valid supplementary vectors written")
