#!/usr/bin/env python3
"""Independent verification of Draft 2 candidate fixtures (wire, invalid, chunk-math).

Usage: verify_candidate_fixtures.py <path-to-spec/v1>
Uses only tacrlib (reviewer code). Positive frames are REBUILT from source object bytes and
compared byte-for-byte. Negative frames are classified by a decoder that reports EVERY
violated predicate (vocabulary mapped to the fixture's names) so single-fault status is visible.
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tacrlib import (D2Layout, crc32c, sha256, header, frame, layout_n, chunk, bitmap, HDR, U32)

D2 = D2Layout()
root = sys.argv[1]
OBJECT_LENGTH_CHECK = True  # 0afdc1f WIRE §4: L<=2^61-1 checked before count comparison
tv = lambda n: json.load(open(os.path.join(root, 'test-vectors', n)))
W, I, M = tv('wire-messages.json'), tv('invalid-messages.json'), tv('chunk-math.json')
src = {k: bytes.fromhex(v) for k, v in W['sources'].items()}
vec = {v['name']: v for v in W['vectors']}
fails, notes = [], []


def F(msg):
    fails.append(msg)


# ------------------------------------------------------------- manifests (rebuild)
mf = {}
for name in src:
    v = vec[name]
    f = bytes.fromhex(v['frame_hex'])
    tid = f[8:24]
    e = v['expected']
    L, C, B = int(e['L']), int(e['C']), int(e['B'])
    if L != len(src[name]):
        F(f'{name}: L != source length')
    g, Mtag = D2.manifest(tid, src[name], C, B)
    if g != f:
        F(f'{name}: rebuilt MANIFEST differs')
    body = f[28:-4 - 32]
    if bytes.fromhex(v['preimage_hex']) != D2.prefix + header(1, tid, len(f) - 32) + body:
        F(f'{name}: preimage differs from prefix||H||body')
    try:
        info = D2.check_manifest(f)
    except ValueError as ex:
        F(f'{name}: my checked validator rejects: {ex}')
        continue
    mf[name] = dict(info, src=src[name], frame=f)

# ------------------------------------------------------------- other positives
for v in W['vectors']:
    name, man = v['name'], v.get('manifest')
    if man is None:
        continue
    f = bytes.fromhex(v['frame_hex'])
    m = mf[man]
    tid, t = f[8:24], f[5]
    e = v.get('expected', {})
    if tid != m['tid']:
        F(f'{name}: ID differs from its manifest')
    if t == 2 or t == 5:
        want = frame(t, tid, b'')
    elif t == 3:
        i = e['index']
        good = chunk(m['src'], m['C'], i)
        if e.get('different_bytes'):
            got = f[32:-4]
            if not (got != good and len(got) == len(good) and crc32c(got) == crc32c(good)):
                F(f'{name}: not an equal-length CRC collision')
            if sha256(got) == sha256(good):
                F(f'{name}: SHA equal?!')
            want = frame(3, tid, struct.pack('>I', i) + got)
            # correlated CRC: frame CRC with original header unchanged equals?
            orig = frame(3, tid, struct.pack('>I', i) + good)
            if orig[-4:] != f[-4:]:
                notes.append(f'{name}: frame CRC differs from uncorrupted frame (recomputed trailer)')
            else:
                notes.append(f'{name}: trailer identical to uncorrupted frame (pure transit collision)')
        else:
            want = frame(3, tid, struct.pack('>I', i) + good)
    elif t == 4:
        want = frame(4, tid, bitmap(e['indexes'], m['N']))
    elif t == 6:
        want = D2.recovery(tid, m['src'], m['C'], m['M'])
        try:
            D2.check_recovery(f, tid, m['N'], m['M'])
        except ValueError as ex:
            F(f'{name}: my recovery check rejects {ex}')
        if v.get('preimage_hex') and bytes.fromhex(v['preimage_hex']) != (
                D2.prefix + header(6, tid, len(f) - 32) + m['M'] + f[28:-36]):
            F(f'{name}: recovery preimage differs')
    elif t in (7, 8):
        want = D2.complete(tid, m['M'], ack=(t == 8))
        if not D2.complete_accept(f, tid, m['M'], ack=(t == 8)):
            F(f'{name}: completion tag rejected')
        if v.get('preimage_hex') and bytes.fromhex(v['preimage_hex']) != D2.prefix + header(t, tid, 32) + m['M']:
            F(f'{name}: completion preimage differs')
    else:
        F(f'{name}: unexpected type {t}')
        continue
    if want != f:
        F(f'{name}: rebuilt frame differs')

# cross-checks the candidate relies on
a, b = mf['manifest'], mf['same_object_other_id']
if a['src'] != b['src'] or a['M'] == b['M']:
    F('same_object_other_id: expected same object, different M')
c = mf['same_object_other_budget']
if c['M'] == a['M'] or c['digest'] != a['digest']:
    F('same_object_other_budget: expected same digest, different M')
if vec['complete']['frame_hex'] == vec['other_complete']['frame_hex']:
    F('complete payload equal across IDs')


# ------------------------------------------------------------- negatives
def violations(f, man, state, cap):
    """Return the SET of violated predicates (fixture vocabulary)."""
    out = set()
    if len(f) < 32:
        return {'frame_size'}
    if len(f) > cap:
        out.add('frame_size')
    magic, ver, t, rsv, tid, P = HDR.unpack_from(f)
    if magic != b'TACR':
        out.add('magic')
    if ver != 1:
        out.add('version')
    if not 1 <= t <= 8:
        out.add('type')
    if rsv:
        out.add('reserved')
    if len(f) != 32 + P:
        out.add('payload_length')
        return out
    if struct.unpack('>I', f[-4:])[0] != crc32c(f[:-4]):
        out.add('crc')
    if out:
        return out
    pl = f[28:-4]
    m = mf.get(man) if man else None
    if m is None:
        if t != 1:
            return {'unknown'}
    elif t != 1 and len(f) > m['B']:
        out.add('transfer_budget')
    sender = state == 'OFFERED'
    if t == 1:
        if P < 80 or (P - 80) % 4:
            out.add('manifest_length')
            return out
        L, C, B = struct.unpack_from('>QII', pl)
        if C == 0:
            out.add('chunk_size')
            return out
        n = (P - 80) // 4
        if L > (1 << 61) - 1 and OBJECT_LENGTH_CHECK:
            out.add('object_length')
            return out
        if L // C + (L % C > 0) != n:
            out.add('manifest_length')
            return out
        if B < 36 or C > B - 36:
            out.add('chunk_size')
        if 112 + 4 * n > B:
            out.add('ordinary_budget')
        if 64 + 32 * n > B:
            out.add('recovery_budget')
        if len(f) > B:
            out.add('declared_budget')
        if L == 0 and pl[16:48] != sha256(b''):
            out.add('empty_digest')
        if D2.tag(1, tid, P, pl[:-32]) != pl[-32:]:
            out.add('manifest_tag')
        return out
    if t in (2, 5):
        if not sender:
            out.add('direction')
        if P:
            out.add('control_length')
        return out
    if t == 4:
        if not sender:
            out.add('direction')
        nb = m['N'] // 8 + (m['N'] % 8 > 0)
        if P != nb:
            out.add('bitmap_length')
            return out
        if m['N'] % 8 and pl[-1] >> (m['N'] % 8):
            out.add('bitmap_padding')
        if not any(pl):
            out.add('bitmap_empty')
        return out
    if t == 3:
        if sender:
            out.add('direction')
        if P < 4:
            out.add('data_index_length')
            return out
        i = struct.unpack_from('>I', pl)[0]
        if i >= m['N']:
            out.add('data_index')
            return out
        exp_len = min(m['C'], m['L'] - i * m['C'])
        if P - 4 != exp_len:
            out.add('data_length')
        if state not in ('RECEIVING', 'REPAIR'):
            out.add('phase')
        if P - 4 == exp_len and crc32c(pl[4:]) != m['crcs'][i]:
            out.add('chunk_crc')
        return out
    if t == 6:
        if state != 'WAIT_RECOVERY':
            out.add('phase')
        if P != 32 * m['N'] + 32:
            out.add('recovery_length')
            return out
        if D2.tag(6, tid, P, m['M'], pl[:-32]) != pl[-32:]:
            out.add('recovery_tag')
        return out
    if t in (7, 8):
        ok_state = (t == 7 and state == 'OFFERED') or (t == 8 and state == 'VERIFIED')
        if not ok_state:
            out.add('phase')
        if P != 32:
            out.add('completion_length')
            return out
        if D2.tag(t, tid, 32, m['M']) != pl:
            out.add('completion_tag')
        return out
    return out


multi = []
for v in I['vectors']:
    f = bytes.fromhex(v['frame_hex'])
    vs = violations(f, v['manifest'], v['state'], v['local_cap'])
    exp = v.get('expected_violation') or v['expected_first_check']
    if exp not in vs:
        F(f"negative {v['name']}: expected {exp}, my decoder found {sorted(vs)}")
    elif len(vs) > 1:
        multi.append(f"{v['name']}: {sorted(vs)}")

# ------------------------------------------------------------- chunk math
for x in M['layouts']:
    L, C = int(x['L']), int(x['C'])
    N = layout_n(L, C)
    if str(N) != x['N'] or str(N // 8 + (N % 8 > 0)) != x['bitmap_bytes']:
        F(f'layout L={L} C={C}')
    for r in x['ranges']:
        i = int(r['i'])
        if int(r['offset']) != i * C or int(r['length']) != min(C, L - i * C):
            F(f'range {L},{C},{i}')
for x in M['capacities']:
    B, C = int(x['B']), int(x['C'])
    valid = 112 <= B <= U32 and 1 <= C <= B - 36
    if valid != x['valid']:
        F(f'capacity validity B={B} C={C}')
    if valid:
        nc = D2.ncap_closed(B)
        if str(nc) != x['Ncap'] or str(C * nc) != x['Lcap']:
            F(f'capacity B={B} C={C}: mine {nc} {C*nc} fixture {x["Ncap"]} {x["Lcap"]}')
for x in M['admissions']:
    L, C, B = int(x['L']), int(x['C']), int(x['B'])
    ok = 112 <= B <= U32 and 1 <= C <= B - 36 and L < (1 << 64)
    N = layout_n(L, C) if C > 0 else None
    ok = ok and 112 + 4 * N <= B and 64 + 32 * N <= B
    if ok != x['valid'] or (N is not None and str(N) != x.get('N', str(N))):
        F(f'admission L={L} C={C} B={B}: mine {ok} fixture {x["valid"]}')

print(f"positives rebuilt: {len([v for v in W['vectors']])}; negatives: {len(I['vectors'])}; "
      f"layouts {len(M['layouts'])}, capacities {len(M['capacities'])}, admissions {len(M['admissions'])}")
print('multi-fault negatives (my decoder):', multi or 'none')
for n in notes:
    print('note:', n)
print('FAILURES:' if fails else 'all independent fixture checks passed')
for x in fails:
    print('  ', x)
sys.exit(1 if fails else 0)
