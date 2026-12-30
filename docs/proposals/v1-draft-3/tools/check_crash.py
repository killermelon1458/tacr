#!/usr/bin/env python3
"""Crash rule and checkpoints of the PROPOSED V1 Draft 3 (docs/proposals/v1-draft-3, PROTOCOL.md section 6.4).

Self-contained design model, not a TACR implementation. It searches EVERY order of writes, checkpoints, restarts, power
losses, failed flushes and lost progress records for a few chunks, with no limit on the number of faults, and checks:
  I1  whatever saved progress a restart may read, the chunks it keeps have right bytes on stable storage;
  I2  payload is written only to chunks that no readable version of the saved progress contains;
  I3  VERIFIED means that stable storage holds the exact object;
  I4  from every reachable state the transfer can still finish without a further fault.
Then it breaks the rule in several ways and requires the search to notice.
Usage: check_crash.py            run the checks
       check_crash.py --costs    print the Markdown cost tables used in DESIGN.md
"""
import concurrent.futures
import itertools
import os
import random
import sys

BAD, WRONG, RIGHT = 0, 1, 2  # damaged or never written; wrong bytes with the right CRC-32C; the right bytes


# --- Which saved chunks are in doubt: the only arithmetic the rule needs ------------------------------------------
def in_doubt(saved, n, chunk, length, reach):
    """Saved chunks with an octet at most `reach` octets away from an octet of a missing chunk. None: no bound."""
    missing = [i for i in range(n) if i not in saved]
    if not missing:
        return set()
    if reach is None:
        return set(saved)
    far = -(-reach // chunk)  # a neighbour this many chunks away can still be reached
    out = set()
    for i in missing:
        start, end = i * chunk, min(length, (i + 1) * chunk)
        for j in range(max(0, i - far), min(n, i + far + 1)):
            a, b = j * chunk, min(length, (j + 1) * chunk)
            if j in saved and (start - b + 1 <= reach if j < i else a - end + 1 <= reach):
                out.add(j)
    return out


def shares_unit(i, n, chunk, length, unit, offset):
    """What a real write can hit: every chunk with an octet in a storage unit that chunk i touches."""
    def units(j):
        return range((offset + j * chunk) // unit, (offset + min(length, (j + 1) * chunk) - 1) // unit + 1)
    mine = units(i)
    return {j for j in range(n) if units(j)[0] <= mine[-1] and mine[0] <= units(j)[-1]}


def geometry():
    """reach = unit - 1 covers every offset, alignment, chunk size and short tail, and no smaller value does."""
    cases, needed = 0, 0
    for unit, chunk, n in itertools.product(range(1, 9), range(1, 12), range(1, 6)):
        for tail, offset in itertools.product(range(1, chunk + 1), range(unit)):
            length = chunk * (n - 1) + tail
            for i in range(n):
                hit = shares_unit(i, n, chunk, length, unit, offset) - {i}
                others = set(range(n)) - {i}
                assert hit <= in_doubt(others, n, chunk, length, unit - 1), (unit, chunk, tail, offset, i)
                if unit > 1:
                    needed += not hit <= in_doubt(others, n, chunk, length, unit - 2)
                cases += 1
    assert needed
    return f"{cases:,} layouts; a reach one octet smaller misses a neighbour in {needed:,}"


# --- Exhaustive search ----------------------------------------------------------------------------------------------
class Rules:
    """What can be broken on purpose."""
    def __init__(self, **broken):
        self.clear = broken.pop("clear", True)              # drop chunks in doubt after a stop or failed write
        self.replace_first = broken.pop("replace_first", True)  # save the smaller set before the first payload write
        self.flush_first = broken.pop("flush_first", True)  # payload is stable before the record that claims it
        self.reload = broken.pop("reload", True)            # a failed step closes the transfer and reloads
        self.short = broken.pop("short", 0)                 # declare a reach that is too small by this much
        assert not broken


def subsets(items):
    items = sorted(items)
    return [frozenset(c) for k in range(len(items) + 1) for c in itertools.combinations(items, k)]


def search(n, chunk, tail, unit, offset, collisions=False, repaired=False, rules=Rules(), unbounded=False):
    """State: (disk, view, outstanding, saved on disk, saved as readers see it, repair, engine).
    disk and view hold one content value per chunk: stable storage, and what reads return.
    outstanding: chunks written since the last flush; they survive a process death and may still be torn later.
    engine: None when closed, else (V, W, replace needed before writing, pages checked)."""
    length, every = chunk * (n - 1) + tail, frozenset(range(n))
    reach = None if unbounded else max(0, unit - 1 - rules.short)
    hits = [shares_unit(i, n, chunk, length, unit, offset) for i in range(n)]
    doubt = {s: frozenset(in_doubt(s, n, chunk, length, reach)) if rules.clear else frozenset() for s in subsets(every)}

    def put(values, items, value):
        return tuple(value if i in items else v for i, v in enumerate(values))

    def torn(disk, view, out):
        """Outstanding writes that never finished: either they arrived whole, or every unit they touched is damaged."""
        whole = tuple(view[i] if i in out else disk[i] for i in range(n))
        return {whole, put(disk, set().union(*(hits[i] for i in out)) if out else (), BAD)}

    def moves(s):
        """Yields (fault-free?, next state)."""
        disk, view, out, pd, pv, repair, eng = s
        for d in torn(disk, view, out):                                   # power loss
            yield False, (d, d, frozenset(), pd, pd, repair, None)
        if eng:                                                           # process death; dirty pages stay
            yield False, (disk, view, out, pd, pv, repair, None)
        seen = tuple(view[i] if i in out else disk[i] for i in range(n))  # clean cached data is dropped
        if seen != view or pd != pv:
            yield False, (disk, seen, out, pd, pd, repair, eng)
        if eng is None:                                                   # restore: writes nothing
            yield True, (disk, view, out, pd, pv, repair, (pv - doubt[pv], frozenset(), True, False))
            return
        V, W, fresh, checked = eng
        if repair and not checked:                                        # compare saved chunks with the SHA-256 list
            wrong = {i for i in V if view[i] != RIGHT}
            yield True, (disk, view, out, pd, pv, repair, (V - wrong, W, fresh or bool(wrong), True))
        if fresh and rules.replace_first and V | W != every:              # save the smaller set before any write
            yield True, (disk, view, out, V, V, repair, (V, W, False, checked))
            for a, b in itertools.product({pd, V}, {pv, V}):              # failed or unclear, old or new, cached or not
                yield False, (disk, view, out, a, b, repair, None)
        else:
            for i in every - V - W:                                       # receive a missing chunk
                assert i not in pd and i not in pv, "I2: a write hits a chunk that saved progress still claims"
                for value in (RIGHT, WRONG) if collisions and not repair else (RIGHT,):
                    yield True, (disk, put(view, {i}, value), out | {i}, pd, pv, repair, (V, W | {i}, fresh, checked))
                part = put(view, {i}, BAD)                                # stopped or failed in the middle
                yield False, (disk, part, out | {i}, pd, pv, repair, None)
                for d in torn(disk, part, out | {i}):
                    yield False, (d, part, frozenset(), pd, pv, repair, None if rules.reload else eng)
        if W:                                                             # checkpoint: payload flush, then the record
            whole = tuple(view[i] if i in out else disk[i] for i in range(n))
            yield True, (whole, view, frozenset(), pd | W, pv | W, repair, (V | W, frozenset(), fresh, checked))
            for a, b in itertools.product(subsets(W), repeat=2):          # the record is unclear
                yield False, (whole, view, frozenset(), pd | a, pv | b, repair, None)
            for d in torn(disk, view, out):                               # the payload flush fails and later "works"
                after = None if rules.reload else (V | W, frozenset(), fresh, checked)
                yield False, (d, view, frozenset(), pd, pv, repair, after)
                if not rules.flush_first:
                    yield False, (d, d, frozenset(), pd | W, pd | W, repair, None)
        if V == every and not W:
            if view == (RIGHT,) * n:
                if not repair or checked:
                    assert disk == view, "I3: verified, but stable storage does not hold the object"
                    yield True, "VERIFIED"
            elif not repair:
                assert WRONG in view, "I3: only a CRC-32C collision may reach recovery"
                yield True, (disk, view, out, pd, pv, True, (V, W, fresh, False))
            else:
                assert not checked, "I3: the repaired object is wrong"

    empty = (BAD,) * n
    first = (empty, empty, frozenset(), frozenset(), frozenset(), False, None)
    todo = [first]
    if repaired:  # recovery starts with every chunk saved and any non-empty set of them wrong
        todo = [(c, c, frozenset(), every, every, True, None) for c in itertools.product((WRONG, RIGHT), repeat=n) if WRONG in c]
    known, back = set(todo), {}
    while todo:
        s = todo.pop()
        if s == "VERIFIED":
            continue
        assert all(s[0][i] != BAD for saved in s[3:5] for i in saved - doubt[saved]), "I1: a restart would keep damaged bytes"
        if s[6]:  # the running engine reports V as saved: it must be right now, not only after a restart
            assert all(s[0][i] != BAD for i in s[6][0]), "I1: reported progress describes damaged bytes"
        for calm, t in moves(s):
            if calm:
                back.setdefault(t, []).append(s)
            if t not in known:
                known.add(t)
                todo.append(t)
    done, todo = {"VERIFIED"}, ["VERIFIED"]
    while todo:
        for s in back.get(todo.pop(), ()):
            if s not in done:
                done.add(s)
                todo.append(s)
    assert done == known, "I4: a state from which the transfer cannot finish"
    return len(known)


LAYOUTS = [  # n, chunk, tail, unit, offset
    (3, 5, 5, 4, 0), (3, 5, 2, 4, 3), (3, 4, 4, 4, 0), (3, 4, 1, 4, 2), (3, 2, 1, 5, 1), (3, 1, 1, 3, 2), (4, 5, 1, 4, 1),
    (4, 1, 1, 2, 1), (4, 1, 1, 3, 1), (1, 3, 3, 8, 5), (2, 3, 1, 8, 5), (5, 2, 1, 4, 1)]


def one(job):
    layout, options = job
    return search(*layout, **options)


def schedules():
    jobs = [(x, {}) for x in LAYOUTS] + [((3, 5, 2, 4, 3), {"unbounded": True, "repaired": r}) for r in (False, True)]
    jobs += [(x, o) for x in LAYOUTS if x[0] < 5 for o in ({"collisions": True}, {"repaired": True})]
    with concurrent.futures.ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        total = sum(pool.map(one, jobs))
    return f"{total:,} states over {len(LAYOUTS)} layouts, any number of faults; I1 to I4 hold"


def broken():
    """The search must be able to fail."""
    found = {}
    for name, rules in (("neighbours kept", Rules(clear=False)), ("reach one octet too small", Rules(short=1)),
                        ("smaller set not saved before writing", Rules(replace_first=False)),
                        ("record before the payload flush", Rules(flush_first=False)),
                        ("failed step ignored", Rules(reload=False))):
        try:
            for layout in LAYOUTS:
                search(*layout, rules=rules)
                search(*layout, repaired=True, rules=rules)
        except AssertionError as error:
            found[name] = str(error)[:2]
            continue
        raise SystemExit(f"not noticed: {name}")
    return ", ".join(f"{k} ({v})" for k, v in found.items())


# --- What a stop costs ------------------------------------------------------------------------------------------------
def repeated():
    """Restarts without a payload write cost nothing further. Each restart with an unsaved write widens every gap."""
    n, chunk, length, reach = 100, 5, 500, 3
    saved = set(range(60)) - {20}
    once = saved - in_doubt(saved, n, chunk, length, reach)
    for _ in range(50):       # nothing was written, so the saved set is unchanged and the answer is the same
        assert saved - in_doubt(saved, n, chunk, length, reach) == once
    assert saved - once == {19, 21, 59}
    lost = []
    for _ in range(4):        # replaced before a write, and stopped again before the next checkpoint
        smaller = saved - in_doubt(saved, n, chunk, length, reach)
        lost.append(len(saved) - len(smaller))
        saved = smaller
    assert lost == [3, 3, 3, 3]
    alternate = set(range(0, 100, 2))
    assert in_doubt(alternate, 100, chunk, length, reach) == alternate, "every second chunk: nothing is kept"
    apart = {i for i in range(100) if i % 10}  # ten gaps, ten chunks apart
    assert len(in_doubt(apart, 100, chunk, length, reach)) == 19
    return "repeated restarts without a write lose nothing more; each gap loses its neighbours per interrupted write"


def one_stop(length, chunk, reach, interval, window, loss, rng):
    """Octets fetched again after one stop at a random point: (unsaved, neighbours). Requests go in order."""
    n = -(-length // chunk)
    at, far = rng.randrange(n), -(-(reach or 0) // chunk)
    first = max(0, at - window - interval // chunk - far - 3)
    got = [i for i in range(first, at) if i < at - window or rng.random() >= loss]
    unsaved = set(got[len(got) - rng.randrange(max(1, -(-interval // chunk))):]) if got else set()
    if len(unsaved) == len(got):
        unsaved = set()
    last = min(n, at + far + 2)
    saved = {i - first for i in got if i not in unsaved}
    hurt = in_doubt(saved, last - first, chunk, (last - first) * chunk, reach)
    if first:
        hurt = {j for j in hurt if j > far}  # the cut-off front of the sample is not a gap
    return len(unsaved) * chunk, len(hurt) * chunk


def human(x):
    return f"{x/1e6:,.1f} MB" if x >= 1e5 else f"{x/1e3:,.0f} KB"


def costs():
    MiB = 2**20
    print("| Object, chunk | Checkpoint interval | Unsaved, mean / most | Neighbours, mean / most |\n|---|---:|---:|---:|")
    for name, length, chunk, window in (("1.47 GB, 785,849 (ARQS Chat)", 1_470_000_000, 785_849, 16),
                                        ("107 GB, 65,496", 100 << 30, 65_496, 64)):
        for label, interval in (("one chunk", 1), ("8 MiB", 8 * MiB), ("64 MiB", 64 * MiB)):
            rng = random.Random(1)
            runs = [one_stop(length, chunk, 65535, interval, window, .05, rng) for _ in range(400)]
            a, b = zip(*runs)
            print(f"| {name} | {label} | {human(sum(a)/len(a))} / {human(max(a))} | {human(sum(b)/len(b))} / {human(max(b))} |")
    print("\n| Declared reach | Chunks lost on each side of a gap, 785,849 | 65,496 | 984 |\n|---:|---:|---:|---:|")
    for reach in (4095, 65535, MiB - 1):
        cells = []
        for chunk in (785_849, 65_496, 984):
            far = -(-reach // chunk)
            count = len(in_doubt(set(range(2 * far + 3)) - {far + 1}, 2 * far + 3, chunk, chunk * (2 * far + 3), reach)) // 2
            cells.append(f"{count:,} ({human(count * chunk)})")
        print(f"| {reach + 1:,} − 1 | " + " | ".join(cells) + " |")


TESTS = {"geometry": geometry, "schedules": schedules, "broken": broken, "repeated": repeated}

if __name__ == "__main__":
    if "--costs" in sys.argv:
        costs()
    else:
        for name in sys.argv[1:] or TESTS:
            print(f"check_crash {name}: ok, {TESTS[name]()}")
