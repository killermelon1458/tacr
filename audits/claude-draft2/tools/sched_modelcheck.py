#!/usr/bin/env python3
"""Exhaustive worst-case-wait model check of sender pull scheduling (small N).

Sender state: pending DATA bitmap, cursor, one coalesced control flag (e.g. MANIFEST in reply
to REQUEST_MANIFEST, or RECOVERY_MANIFEST). Before every pull an adversarial (but protocol-legal)
peer may OR any subset of indexes into pending and may raise the control flag (requests are
idempotent, duplicates and reordering are legal). The target index t is pending from the start.
We compute the maximum number of pulls before t is handed off; 'inf' = a reachable cycle that
never serves t (starvation).

Policies
  DATA selection : ASC (lowest pending)  |  CURSOR (first pending >= cursor, wrap; cursor=i+1)
  control        : STRICT (control flag always first) | ALT (after a control frame, serve DATA
                   next if any is pending)
"""
import sys
from functools import lru_cache

sys.setrecursionlimit(100000)


def pick(pend, cur, n, sel):
    idx = [i for i in range(n) if pend >> i & 1]
    if sel == 'ASC':
        return idx[0]
    for i in idx:
        if i >= cur:
            return i
    return idx[0]


def worst_wait(n, t, sel, ctl, with_ctl):
    # state: (pend, cur, ctlflag, last_was_ctl); t always pending until served
    seen_stack = set()
    memo = {}

    def go(state):
        if state in memo:
            return memo[state]
        if state in seen_stack:
            return float('inf')
        seen_stack.add(state)
        pend, cur, cf, lastc = state
        best = 0
        for add in range(1 << n):
            for raise_c in ((0, 1) if with_ctl else (0,)):
                p = pend | add | (1 << t)
                c = cf | raise_c
                serve_ctl = c and (ctl == 'STRICT' or not lastc or p == 0)
                if serve_ctl:
                    nxt = (p, cur, 0, 1)
                    w = 1 + go(nxt)
                else:
                    i = pick(p, cur, n, sel)
                    if i == t:
                        w = 1
                    else:
                        w = 1 + go((p & ~(1 << i), (i + 1) % n, c, 0))
                best = max(best, w)
                if best == float('inf'):
                    break
            if best == float('inf'):
                break
        seen_stack.discard(state)
        memo[state] = best
        return best

    worst = 0
    for cur in range(n):
        worst = max(worst, go((1 << t, cur, 0, 0)))
    return worst


def main():
    rows = []
    for sel, ctl, wc in [('ASC', 'STRICT', False), ('CURSOR', 'STRICT', False),
                         ('CURSOR', 'STRICT', True), ('CURSOR', 'ALT', True), ('ASC', 'ALT', True)]:
        for n in range(1, 6):
            w = max(worst_wait(n, t, sel, ctl, wc) for t in range(n))
            rows.append((sel, ctl if wc else '-', n, w))
    print(f'{"select":7} {"control":7} {"N":>2} worst pulls before a pending index is served')
    for r in rows:
        print(f'{r[0]:7} {r[1]:7} {r[2]:>2} {r[3]}')
    # assertions = expected conclusions
    d = {(a, b, n): w for a, b, n, w in rows}
    ok = all(d[('CURSOR', '-', n)] == n for n in range(1, 6))
    ok &= all(d[('CURSOR', 'ALT', n)] == 2 * n for n in range(1, 6))
    ok &= all(d[('ASC', '-', n)] == float('inf') for n in range(2, 6))
    ok &= all(d[('CURSOR', 'STRICT', n)] == float('inf') for n in range(1, 6))
    print('expected bounds hold:', ok)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
