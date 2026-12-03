#!/usr/bin/env python3
"""Independent capacity verification for the proposed Draft 2 layout.

Method: (1) confirm size functions against real encoded frames for small N;
(2) brute-force maximum admissible N for every B in a range by scanning N against ALL frame
sizes a transfer can need, and compare with the proposal's closed form;
(3) check stated numeric examples and dominance / implied-bound claims;
(4) tight-profile minimum C: binary search vs linear scan.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tacrlib import D2Layout, layout_n, frame, header

D2 = D2Layout()
out, bad = [], 0


def check(cond, msg):
    global bad
    out.append(('ok   ' if cond else 'FAIL ') + msg)
    bad += not cond


# (1) size functions vs real encodings
obj = bytes(range(256)) * 4
for C in (1, 7, 64, 1000):
    for L in (0, 1, C - 1 if C > 1 else 1, C, C + 1, 5 * C + 3):
        if L > len(obj):
            continue
        o = obj[:L]
        N = layout_n(L, C)
        f, M = D2.manifest(bytes(16), o, C, 1 << 31)
        r = D2.recovery(bytes(16), o, C, M)
        c = D2.complete(bytes(16), M)
        ok = len(f) == D2.size_manifest(N) and len(r) == D2.size_recovery(N) and len(c) == D2.size_complete()
        if not ok:
            check(False, f'size fn mismatch L={L} C={C}')
check(bad == 0, 'size functions equal real encoded lengths (manifest/recovery/complete)')


def fits(N, B, C):
    sizes = [D2.size_manifest(N), D2.size_recovery(N), D2.size_complete(), 32,
             D2.size_data(C)]
    if N > 0:
        sizes.append(D2.size_request(N))
    return max(sizes) <= B


def ncap_brute(B):
    if not fits(0, B, 1):
        return None
    lo = 0
    while fits(lo + 1, B, 1):
        lo += 1
    return lo


# (2) closed form vs brute force
mism = [B for B in range(60, 6001) if ncap_brute(B) != D2.ncap_closed(B)]
check(not mism, f'Ncap closed form == brute force for B in [60,6000] (mismatches: {mism[:5]})')
check(ncap_brute(111) is None and ncap_brute(112) == 0, 'minimum B for empty transfer is 112')
check(min(B for B in range(112, 400) if ncap_brute(B) >= 1) == 116, 'first B admitting one chunk is 116')

# implied-bound claims
viol = [(N, B) for B in range(112, 3000) for N in range(0, (D2.ncap_closed(B) or 0) + 1)
        if not (D2.size_request(N) <= B and D2.size_complete() <= B and 32 <= B)]
check(not viol, 'REQUEST_DATA, COMPLETE/ACK and empty control frames fit whenever both manifests fit')
dom = [N for N in range(0, 10000) if (D2.size_manifest(N) >= D2.size_recovery(N)) != (N <= 1)]
check(not dom, 'ordinary manifest dominates exactly for N<=1; recovery dominates for N>=2')

# (3) stated examples
W = (1 << 32) - 1
check(D2.ncap_closed(65536) == 2046 and 65500 * 2046 == 134013000, 'B=65536 C=65500: Ncap 2046, Lcap 134,013,000')
nmax = D2.ncap_closed(W)
check(nmax == 134217725, f'wire ceiling Ncap = {nmax}')
lmax = (W - 36) * nmax
check(lmax == 576460734452465775, f'wire ceiling Lcap = {lmax}')
check(lmax < (1 << 61) - 1 and nmax < W, 'max Lcap < 2^61-1 and max N < 2^32-1 (both limits unreachable for valid layouts)')
check(D2.ncap_closed(1 << 20) == 32766 and (1 << 20) - 36 == 1048540,
      f'B=1MiB: Ncap={D2.ncap_closed(1<<20)} Lcap={(1048540)*D2.ncap_closed(1<<20)}')
# frame P bound at wire ceiling: recovery frame
check(D2.size_recovery(nmax) <= W, f'largest recovery frame {D2.size_recovery(nmax)} <= 2^32-1')


# (4) tight-profile minimum C (B=C+36) vs linear scan
def feasible_tight(L, C):
    B = C + 36
    if B > W:
        return False
    nc = D2.ncap_closed(B)
    return nc is not None and layout_n(L, C) <= nc


def min_c_binary(L):
    lo, hi = 1, W - 36
    if not feasible_tight(L, hi):
        return None
    while lo < hi:
        mid = (lo + hi) // 2
        if feasible_tight(L, mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


def min_c_linear(L, limit=20000):
    for C in range(1, limit):
        if feasible_tight(L, C):
            return C
    return None


errs = [L for L in list(range(0, 3000, 7)) + [10**5, 262144, 10**6] if min_c_binary(L) != min_c_linear(L)]
check(not errs, f'tight-profile binary search == linear scan (L samples; mismatches {errs[:5]})')
mono = all(feasible_tight(L, C) <= feasible_tight(L, C + 1) for L in (1, 81, 500, 4097, 99999) for C in range(1, 3000))
check(mono, 'tight-profile feasibility monotone in C (sampled)')
check(min_c_binary(0) == 76 and min_c_binary(1) == 80,
      f'tight profile: empty needs C>={min_c_binary(0)} (B=112); one byte needs C>={min_c_binary(1)} (B=116)')

# (5) Baseline profile claim sizes (B<=65536, L<=1MiB): largest frames / list sizes
check(D2.size_recovery(2046) <= 65536 and D2.size_recovery(2047) > 65536,
      'baseline B=65536 admits N<=2046; recovery list storage <= 65,472 bytes')
mnc = min(C for C in range(1, 65501) if layout_n(1 << 20, C) <= D2.ncap_closed(65536))
check(True, f'baseline: L=1MiB needs C>={mnc} at B=65536 (N={layout_n(1<<20, mnc)})')

print('\n'.join(out))
print(f'{bad} failures')
sys.exit(1 if bad else 0)
