#!/usr/bin/env python3
"""Independent fixture + math audit. Usage: python3 -I check_fixtures.py <spec_dir>
Prints PASS/FAIL/NOTE lines; exits nonzero on any FAIL."""
import json
import sys
import struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tacr_indep import (crc32c, sha256, layout_n, chunk_range, decode_envelope, manifest_violations,
                        contextual_violations, needed_sizes, U32, LMAX, encode, enc_manifest)

SPEC = Path(sys.argv[1])
TV = SPEC / 'test-vectors'
fails = 0


def check(cond, msg):
    global fails
    print(('PASS ' if cond else 'FAIL ') + msg)
    if not cond:
        fails += 1


def note(msg):
    print('NOTE ' + msg)


def load(n):
    return json.loads((TV / n).read_text())


# ---------------- 1. CRC-32C / SHA-256 external anchors ----------------
anchors = {  # well-known CRC-32C check values (RFC 3720 B.4 and the standard "123456789" check)
    b'123456789': 0xE3069283,
    bytes(32): 0x8A9136AA,
    b'\xff' * 32: 0x62A8AB43,
    bytes(range(32)): 0x46DD794E,
    bytes(range(31, -1, -1)): 0x113FDB5C,
    b'': 0x00000000,
}
for data, want in anchors.items():
    check(crc32c(data) == want, f'CRC-32C anchor len={len(data)} -> {want:08x}')
check(crc32c(b'123456789').to_bytes(4, 'big') == bytes.fromhex('e3069283'), 'CRC wire bytes big-endian e3 06 92 83')
check(sha256(b'abc').hex() == 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad', 'SHA-256 abc (FIPS 180-4)')
check(sha256(b'abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq').hex() ==
      '248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1', 'SHA-256 448-bit FIPS vector')

iv = load('integrity.json')
for v in iv['vectors']:
    b = bytes.fromhex(v['input_hex'])
    check(f'{crc32c(b):08x}' == v['crc32c'] and sha256(b).hex() == v['sha256'], f'integrity vector {v["input_hex"][:16]}..')
c = iv['collision']
a, b = bytes.fromhex(c['original_hex']), bytes.fromhex(c['modified_hex'])
check(len(a) == len(b) and a != b and crc32c(a) == crc32c(b) == int(c['crc32c'], 16) and sha256(a) != sha256(b),
      'collision pair: equal length, different bytes, same CRC-32C, different SHA-256')
note(f'collision differs in {sum(x != y for x, y in zip(a, b))} of {len(a)} bytes (first byte xor 1 + 4-byte solved suffix)')

# ---------------- 2. Generic math fixtures, independently ----------------
m = load('chunk-math.json')
for v in m['layouts']:
    L, C, N, bb = (int(v[k]) for k in ('L', 'C', 'N', 'bitmap_bytes'))
    ok = layout_n(L, C) == N and bb == N // 8 + (1 if N % 8 else 0)
    for r in v['ranges']:
        i = int(r['i'])
        ok &= chunk_range(L, C, i) == (int(r['offset']), int(r['length']))
    if N:
        ok &= chunk_range(L, C, N - 1)[0] + chunk_range(L, C, N - 1)[1] == L
    check(ok, f'layout L={L} C={C} N={N}')
for v in m['invalid_layouts']:
    try:
        layout_n(int(v['L']), int(v['C']))
        check(False, f'invalid layout accepted {v}')
    except ValueError:
        check(True, f'invalid layout rejected {v}')

# exhaustive partition property for small L, C
bad = 0
for L in range(0, 300):
    for C in range(1, 40):
        n = layout_n(L, C)
        pos = 0
        for i in range(n):
            o, ln = chunk_range(L, C, i)
            if o != pos or ln <= 0 or ln > C:
                bad += 1
            pos = o + ln
        if pos != L:
            bad += 1
check(bad == 0, 'exhaustive partition (L<300, C<40): contiguous, no gaps/overlap, ends at L')


# ---------------- 3. Capacity: brute force using encoded sizes ----------------
def fits(L, C, B):
    """Admission from first principles: every frame V1 may need fits B, plus ranges."""
    if not (92 <= B <= U32) or not (1 <= C <= U32) or not (0 <= L <= LMAX):
        return False
    N = layout_n(L, C)
    if N > U32:
        return False
    return all(s <= B for s in needed_sizes(N, C).values())


def ncap_brute(B, C):
    # largest N whose required frames fit B (N independent of L once C fixed)
    if not fits(0, C, B):
        return None
    lo, hi = 0, U32
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if all(s <= B for s in needed_sizes(mid, C).values()):
            lo = mid
        else:
            hi = mid - 1
    return lo


for v in m['capacities']:
    B, C = int(v['B']), int(v['C'])
    nb = ncap_brute(B, C) if 1 <= C else None
    if nb is None:
        check(v['valid'] is False, f'capacity B={B} C={C} invalid')
    else:
        check(v['valid'] and int(v['Ncap']) == nb and int(v['Lcap']) == min(LMAX, nb * C),
              f'capacity B={B} C={C} Ncap={nb} Lcap={min(LMAX, nb * C)}')
for v in m['admissions']:
    L, C, B = int(v['L']), int(v['C']), int(v['B'])
    check(fits(L, C, B) == v['valid'], f'admission L={L} C={C} B={B} -> {v["valid"]}')


# spec closed forms vs brute force over a range of B
def ncap_spec(B):
    return min(U32, (B - 92) // 4, (B - 40) // 32)


mism = 0
for B in range(92, 3000):
    for C in (1, max(1, (B - 36) // 2), B - 36):
        if ncap_brute(B, C) != ncap_spec(B):
            mism += 1
check(mism == 0, 'Ncap closed form == brute force for B in [92,3000)')

# smallest feasible C formula max(1, ceil(L/Ncap)) vs brute force
mism = 0
for B in (92, 96, 100, 136, 160, 300, 1000):
    nc = ncap_spec(B)
    for L in range(0, 400):
        brute = next((C for C in range(1, B - 35) if fits(L, C, B)), None)
        formula = (1 if L == 0 else (-(-L // nc) if nc else None))
        if formula is not None and formula > B - 36:
            formula = None
        if brute != formula:
            mism += 1
check(mism == 0, 'minimum feasible C formula matches brute force (fixed B)')

# tight profile B=C+36 monotone feasibility + binary search == linear search
mism = 0
for L in list(range(0, 3000, 7)) + [10**6, 123456789]:
    lin = None
    if L <= 5000:
        lin = next((C for C in range(1, 20000) if fits(L, C, C + 36)), None)
    lo, hi = 1, U32 - 36
    while lo < hi:
        mid = (lo + hi) // 2
        if fits(L, mid, mid + 36):
            hi = mid
        else:
            lo = mid + 1
    if lin is not None and lin != lo:
        mism += 1
check(mism == 0, 'tight-profile binary search == linear search')

# global V1 maxima: are the 2^61-1 and 2^32-1 bounds ever binding?
Bmax = U32
Nmax = ncap_spec(Bmax)
Lmax_v1 = (Bmax - 36) * Nmax
note(f'global V1 maxima: Ncap(2^32-1)={Nmax}, max admissible L={Lmax_v1} (~{Lmax_v1 / 2**50:.1f} PiB) '
     f'< 2^61-1={LMAX}: SHA length bound NEVER binds; N<=2^32-1 never binds (Ncap<=2^27)')
check(Lmax_v1 < LMAX and Nmax < 2**27, 'L<=2^61-1 and N<=2^32-1 admission rules are unreachable in V1 (dead constraints)')
note('crossover: recovery manifest binds for all B>=100; ordinary manifest binds only for 92<=B<=95')
for B in range(92, 110):
    o, r = (B - 92) // 4, (B - 40) // 32
    if o < r:
        note(f'  B={B}: ordinary-limited Ncap={o} (recovery would allow {r})')

# capacity table for realistic budgets
note('capacity table (tight C=B-36): B -> Ncap, Lcap, Lcap if only ordinary manifest had to fit')
for B in (100, 244, 512, 1280, 1472, 4096, 16384, 65536, 1 << 20, 1 << 24):
    C = B - 36
    nc = ncap_spec(B)
    no = min(U32, (B - 92) // 4)
    note(f'  B={B:>9}: Ncap={nc:>7} Lcap={nc * C:>15}  ordinary-only Lcap={no * C:>16} ratio={no / nc if nc else 0:.1f}')

# ---------------- 4. Wire vectors, decoded with own decoder ----------------
w = load('wire-messages.json')
src = {w['sample']['transfer_id']: bytes.fromhex(w['sample']['object_hex']),
       w['wide_sample']['transfer_id']: bytes.fromhex(w['wide_sample']['object_hex'])}
manifests = {}
for v in w['vectors']:
    raw = bytes.fromhex(v['frame_hex'])
    env, viol = decode_envelope(raw)
    ok = not viol and env['type'] == v['type'] and env['tid'].hex() == v['transfer_id'] and len(raw) == v['length']
    ok &= env['payload'].hex() == v['payload_hex']
    d = v['decoded']
    t, p, tid = env['type'], env['payload'], env['tid'].hex()
    if t == 1:
        mm, mv = manifest_violations(p)
        obj = src.get(tid, b'')
        ok &= not mv and mm['L'] == len(obj) and mm['digest'] == sha256(obj)
        ok &= mm['crcs'] == [crc32c(obj[o:o + mm['C']]) for o in range(0, len(obj), mm['C'])]
        ok &= [mm[k] for k in 'LCNB'] == [d[k] for k in 'LCNB']
        manifests[tid] = mm
        sizes = needed_sizes(mm['N'], mm['C'])
        ok &= max(sizes.values()) <= mm['B']
        note(f'{v["name"]}: B={mm["B"]} max needed frame={max(sizes.values())} binding={max(sizes, key=sizes.get)}')
    else:
        cv = contextual_violations(t, p, manifests[tid], {'A': None, 'recovery_authorized': True, 'phase': 'VERIFIED'})
        if v['name'] == 'collision_data_0':
            ok &= cv == []  # passes CRC by design
            ok &= p[4:] != src[tid][:manifests[tid]['C']]
        else:
            ok &= cv == []
        if t == 3:
            i = struct.unpack('>I', p[:4])[0]
            if v['name'] != 'collision_data_0':
                C = manifests[tid]['C']
                ok &= p[4:] == src[tid][i * C:(i + 1) * C]
        if t == 4:
            idx = [i for i in range(manifests[tid]['N']) if int.from_bytes(p, 'little') >> i & 1]
            ok &= idx == d['indexes']
        if t == 6:
            mmf = manifests[tid]
            ok &= [p[8 + 32 * k:40 + 32 * k] for k in range(mmf['N'])] == \
                  [sha256(src[tid][o:o + mmf['C']]) for o in range(0, mmf['L'], mmf['C'])]
    # re-encode from decoded fields with own encoder
    ok &= encode(t, p, env['tid']) == raw
    check(ok, f'wire vector {v["name"]} decoded/re-encoded independently')

# ---------------- 5. Invalid vectors: enumerate ALL violations ----------------
inv = load('invalid-messages.json')['vectors']
sample = manifests[w['sample']['transfer_id']]
ctx_state = {
    'sender_offered': {}, 'receiver_requested_all': {'A': {0, 1, 2}}, 'receiver_requested_0': {'A': {0}},
    'receiver_wait_recovery_requested': {'recovery_authorized': True}, 'receiver_receiving': {'A': set()},
    'receiver_verified': {'phase': 'VERIFIED'}, 'unknown': None, 'none': {},
}
multi = []
for v in inv:
    raw = bytes.fromhex(v['frame_hex'])
    env, viol = decode_envelope(raw)
    if env and not viol:
        if env['type'] == 1:
            _, mv = manifest_violations(env['payload'])
            viol += mv
        elif v['context'] in ctx_state:
            st = ctx_state[v['context']]
            viol += contextual_violations(env['type'], env['payload'], None if st is None else sample, st or {})
    check(bool(viol), f'invalid {v["name"]:<28} stage={v["reject_stage"]:<8} ctx={v["context"]:<32} -> {viol}')
    if len(viol) > 1:
        multi.append((v['name'], viol))
for name, viol in multi:
    note(f'multi-fault invalid fixture {name}: {viol} (verifier only checks that *some* error is raised)')
names = {v['name'] for v in inv}
for want in ('manifest_conflict', 'recovery_start', 'data_short', 'complete_len', 'empty_bitmap'):
    if not any(want.split('_')[0] in n and want.split('_')[-1] in n for n in names):
        note(f'no invalid fixture resembling "{want}"')

print(f'\n{"ALL PASS" if not fails else str(fails) + " FAILURES"}')
sys.exit(1 if fails else 0)
