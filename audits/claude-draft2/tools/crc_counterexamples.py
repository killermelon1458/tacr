#!/usr/bin/env python3
"""X1-X7: CRC-preserving corruption counterexamples, Draft 1 vs proposed Draft 2 tags.

Every mutation is an XOR mask confined to a named field that leaves the frame CRC-32C
unchanged (found via GF(2) null space, see tacrlib.crc_preserving_mutation). Writes
fixtures/d2_design_fixtures.json. Exit status nonzero on any unexpected outcome.
"""
import json
import os
import random
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tacrlib import (D1, D2Layout, crc32c, crc_preserving_mutation, xor, parse_envelope,
                     sha256, layout_n, chunk, frame, U64)

OBJ = bytes(range(1, 10)) * 3          # 27 bytes, C=9 -> 3 chunks
C, B = 9, 1024
TID_A = bytes.fromhex('00112233445566778899aabbccddeeff')
D2 = D2Layout()
results, fixtures, fail = [], {}, False


def record(xid, ok, text, **fx):
    global fail
    results.append(f'{xid}: {"PASS" if ok else "FAIL"} — {text}')
    fail |= not ok
    if fx:
        fixtures[xid] = {k: (v.hex() if isinstance(v, bytes) else v) for k, v in fx.items()}


# X1 TACR-001: ID corruption in COMPLETE/ACK. Choose B's ID as A's ID ^ CRC-preserving mask.
for ack in (False, True):
    fA = D1.complete(TID_A, OBJ, ack)
    mask = crc_preserving_mutation(fA, 8, 24)
    fbad = xor(fA, mask)
    TID_B = fbad[8:24]
    d1 = D1.complete_accept(fbad, TID_B, sha256(OBJ), ack)
    # D2: same experiment on the tagged frame (each transfer has its own M)
    _, MA = D2.manifest(TID_A, OBJ, C, B)
    _, MB = D2.manifest(TID_B, OBJ, C, B)
    gA = D2.complete(TID_A, MA, ack)
    gmask = crc_preserving_mutation(gA, 8, 24)
    gbad = xor(gA, gmask)
    TID_B2 = gbad[8:24]
    _, MB2 = D2.manifest(TID_B2, OBJ, C, B)
    d2 = D2.complete_accept(gbad, TID_B2, MB2, ack)
    name = 'COMPLETE_ACK' if ack else 'COMPLETE'
    record(f'X1{"b" if ack else "a"}', d1 and not d2,
           f'{name} for A with CRC-preserving ID corruption: Draft1 accepted by B={d1}; D2 tag accepted={d2}',
           draft1_frame_A=fA, draft1_corrupted=fbad, tid_A=TID_A, tid_B=TID_B,
           d2_frame_A=gA, d2_corrupted=gbad, d2_tid_B=TID_B2, d2_M_B=MB2,
           expect_draft2='reject (tag mismatch), no state change')

# X2 TACR-002: recovery list corruption.
r1 = D1.recovery(TID_A, OBJ, C)
m = crc_preserving_mutation(r1, 28 + 8 + 64, 28 + 8 + 96)   # inside digest[2]
r1bad = xor(r1, m)
t, _, pl = parse_envelope(r1bad)  # D1 accepts envelope + shape
d1_ok = t == 6 and pl[8:] != r1[36:-4]
_, M = D2.manifest(TID_A, OBJ, C, B)
r2 = D2.recovery(TID_A, OBJ, C, M)
m2 = crc_preserving_mutation(r2, 28 + 64, 28 + 96)
r2bad = xor(r2, m2)
try:
    D2.check_recovery(r2bad, TID_A, 3, M)
    d2_rej = False
except ValueError as e:
    d2_rej = str(e) == 'tag'
record('X2', d1_ok and d2_rej,
       f'recovery digest[2] CRC-preserving corruption: Draft1 envelope+shape accept={d1_ok} (pins impossible repair of clean index 2); D2 rejected by tag={d2_rej}',
       d2_good=r2, d2_corrupted=r2bad, M=M, expect_draft2='reject before commit; later valid copy accepted')

# X3 manifest CRC-entry corruption (Draft 1 liveness: chunk 1 can never validate in RECEIVING).
m1 = D1.manifest(TID_A, OBJ, C, B)
off = 28 + 60 + 4                                     # CRC entry for chunk 1
mk = crc_preserving_mutation(m1, off, off + 8, must_include=0)
m1bad = xor(m1, mk)
_, _, pl = parse_envelope(m1bad)
man = D1.parse_manifest(pl)
stall = (man['N'] == 3 and man['digest'] == sha256(OBJ)
         and any(man['crcs'][i] != crc32c(chunk(OBJ, C, i)) for i in range(3)))
f2, _ = D2.manifest(TID_A, OBJ, C, B)
mk2 = crc_preserving_mutation(f2, 28 + 48 + 4, 28 + 48 + 12, must_include=0)
try:
    D2.check_manifest(xor(f2, mk2))
    d2_rej = False
except ValueError as e:
    d2_rej = str(e) == 'tag'
record('X3', stall and d2_rej,
       f'MANIFEST CRC-list corruption: Draft1 decodes structurally valid manifest whose CRC entry never matches the true chunk (RECEIVING stall, recovery unreachable)={stall}; D2 tag rejects={d2_rej}',
       d2_good=f2, d2_corrupted=xor(f2, mk2))

# X4 duplicate MANIFEST corrupted -> Draft 1 "different valid manifest" => terminal MANIFEST_CONFLICT.
mk = crc_preserving_mutation(m1, 28 + 20, 28 + 52)    # whole digest field
dup = xor(m1, mk)
_, _, pl = parse_envelope(dup)
d1_conflict = pl != m1[28:-4] and D1.parse_manifest(pl)['N'] == 3
mk2 = crc_preserving_mutation(f2, 28 + 16, 28 + 48)
try:
    D2.check_manifest(xor(f2, mk2)); d2_rej = False
except ValueError as e:
    d2_rej = str(e) == 'tag'
record('X4', d1_conflict and d2_rej,
       f'corrupted duplicate MANIFEST at active receiver: Draft1 classifies as valid conflict (terminal FAILED)={d1_conflict}; D2 rejects as invalid={d2_rej}')

# X5 deliberate (CRC-recomputed) edits that the tag must catch: type swap, ID change, P change.
_, M = D2.manifest(TID_A, OBJ, C, B)
g = D2.complete(TID_A, M)
swap = frame(8, TID_A, parse_envelope(g)[2])          # COMPLETE payload sent as ACK
ok5 = not D2.complete_accept(swap, TID_A, M, ack=True)
f2, M = D2.manifest(TID_A, OBJ, C, B)
_, _, pl = parse_envelope(f2)
pl2 = bytearray(pl); pl2[8:12] = struct.pack('>I', C)  # unchanged C, but re-tag with other ID
other = frame(1, bytes(16), bytes(pl2))
try:
    D2.check_manifest(other); ok5b = False
except ValueError as e:
    ok5b = str(e) == 'tag'
record('X5', ok5 and ok5b, f'type-swap COMPLETE->ACK rejected={ok5}; manifest moved to other ID with recomputed CRC rejected={ok5b}')

# X6 derived-N overflow: naive u64-wrapping validator vs checked order.
def naive_accepts(f):
    """Plausible but wrong: derives N from L,C, checks P, budgets in wrapping u64, and skips the
    L<=2^61-1 check because the proposal text calls it redundant."""
    t, tid, pl = parse_envelope(f)
    L, C_, B_ = struct.unpack_from('>QII', pl)
    N = (L // C_ + (1 if L % C_ else 0)) & U64
    P = len(pl)
    return (P == (80 + 4 * N) & U64 and (112 + 4 * N) & U64 <= B_ and (64 + 32 * N) & U64 <= B_
            and C_ <= B_ - 36 and D2.tag(1, tid, P, pl[:-32]) == pl[-32:])

L_evil, C_evil, B_evil = 1 << 62, 1, 4096
body = struct.pack('>QII', L_evil, C_evil, B_evil) + bytes(32)     # zero CRC entries
P = len(body) + 32
evil = frame(1, TID_A, body + D2.tag(1, TID_A, P, body))
naive = naive_accepts(evil)
try:
    D2.check_manifest(evil); checked = 'accepted'
except ValueError as e:
    checked = str(e)
record('X6', naive and checked == 'N mismatch',
       f'112-byte MANIFEST L=2^62 C=1 P=80 (N=2^62, 4N and 32N wrap to 0): naive-wrapping validator accepts={naive}; overflow-free order rejects with "{checked}"',
       frame=evil, expect='reject: derived N disagrees with payload-implied N; no allocation')

# X7 frame-CRC vs chunk-CRC equivalence for errors confined to DATA chunk bytes (Codex §2 claim).
rnd = random.Random(7)
agree = 0
trials = 2000
for k in range(trials):
    clen = rnd.randint(1, 64)
    data = bytes(rnd.getrandbits(8) for _ in range(clen))
    fr = frame(3, TID_A, struct.pack('>I', 0) + data)
    lo, hi = 32, 32 + clen
    if k % 2 and clen >= 5:
        e = crc_preserving_mutation(fr, lo, hi)
    else:
        e = bytearray(len(fr))
        for _ in range(rnd.randint(1, 4)):
            e[rnd.randrange(lo, hi)] ^= 1 << rnd.randrange(8)
        e = bytes(e)
    bad = xor(fr, e)
    frame_ok = crc32c(bad[:-4]) == crc32c(fr[:-4])
    chunk_ok = crc32c(bad[lo:hi]) == crc32c(data)
    agree += frame_ok == chunk_ok
record('X7', agree == trials, f'frame-CRC preserved iff chunk-CRC preserved for chunk-confined errors: {agree}/{trials}')

out = os.path.join(os.path.dirname(__file__), '..', 'fixtures', 'd2r_regression_fixtures.json')
with open(out, 'w') as fh:
    json.dump({'note': 'Reviewer regression fixtures (not normative). Layout identical to canonical '
                       'candidate 5a9c75eee00c444e9353be23acff4f86a0f839e6: the same encoder rebuilds all 30 '
                       'candidate wire vectors byte-for-byte (results/verify_candidate_fixtures_5a9c75e.txt). '
                       'All mutations are CRC-preserving (trailer unchanged) unless stated.',
               'spec_revision': '5a9c75eee00c444e9353be23acff4f86a0f839e6',
               'layout': {'prefix': D2.prefix.hex(), 'manifest': 'L u64|C u32|B u32|SHA|CRC*N|M',
                          'recovery': 'SHA*N|R', 'complete': 'tag'},
               'object_hex': OBJ.hex(), 'C': C, 'B': B, 'cases': fixtures}, fh, indent=1)
print('\n'.join(results))
sys.exit(1 if fail else 0)
