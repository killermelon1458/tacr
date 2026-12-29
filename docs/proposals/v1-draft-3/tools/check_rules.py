#!/usr/bin/env python3
"""Directed, deterministic regressions for the PROPOSED V1 Draft 3, one group per audit finding.

Where practical each test first runs the rule of the earlier proposal (4607a47) and requires it to FAIL in the
way the Codex audit described, then runs the corrected rule. These are design models. The file system, journal and
budgets here are small abstractions; passing says nothing about a real disk, database or library.
Usage: check_rules.py [name ...]     names: see TESTS at the end; the default is all of them
"""
import itertools
import sys

from check_layout import chunk_count, leaf, page_layout, plan, root
from check_lifecycle import Crash, Receiver, Sender

GiB = 2**30


def dead_at(*points):
    """Fault hook: die at each named point in turn, once."""
    left = list(points)

    def fault(point):
        if left and point == left[0]:
            left.pop(0)
            return True
        return False
    return fault


# --- B1: restored progress -----------------------------------------------------------------------------------
def b1():
    def repair(bounded=False, durable=False, held=()):
        r = Receiver(4, None, 2, cache=2, durable_pages=durable, bounded=bounded)
        r.phase, r.rlist, r.recoveries = "REPAIR", 0, 1
        r.valid, r.checked, r.store = {0, 2, 3}, {0, 1}, [0, None, 2, 3]
        r.held = {("sha", p): False for p in held}
        return r

    old = repair()  # B=137, N=4: the earlier rule only removed pages from K
    old.store[0] = -1000
    old.checked.clear()
    try:
        old.check()
        raise SystemExit("B1: the earlier rule was expected to report damaged progress")
    except AssertionError:
        pass

    r = repair()
    r.restart(damaged=[0])
    assert r.status() is None and r.retry() == [], "no progress or request before the checkpoint"
    r.receive(("DATA", 1, 1))
    assert 1 not in r.valid, "input is ignored while restoring"
    r.work()
    r.check()
    assert (r.status(), r.checked, r.phase) == (0, set(), "REPAIR")

    r = repair(bounded=True)
    r.restart(damaged=[0])
    r.work()
    assert (r.valid, r.checked) == ({2, 3}, {1}), "a bounded adapter loses only what was affected"
    r = repair(durable=True, held=(0, 1))
    r.restart(damaged=[0])
    r.work()
    assert (r.valid, r.checked) == ({2, 3}, {1}), "retained pages prove the undamaged chunks"
    r.store[0] = 0  # the right bytes reappear, but the bit was cleared
    r.work()
    assert 0 not in r.valid, "a cached page must not resurrect a cleared bit"

    count = 0
    for phase, bounded, durable, death, damaged in itertools.product(
            ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR"), (0, 1), (0, 1),
            ((), ("restore",), ("before-commit",), ("after-commit",), ("restore", "before-commit", "after-commit")),
            ((), (0,), (1, 3))):
        for process_dies in (True, False):
            r = Receiver(4, 2, 2, cache=2, durable_pages=bool(durable), bounded=bool(bounded))
            r.phase, r.store = phase, [0, 1, 2, 3]
            r.valid = {0, 1, 2, 3} - ({2} if phase in ("RECEIVING", "REPAIR") else set())
            if phase in ("REPAIR", "VERIFY_REPAIR"):
                r.rlist, r.recoveries, r.checked = 0, 1, {0, 1}
            r.held = {(r.kind(), 0): False, (r.kind(), 1): False}
            (r.restart if process_dies else r.stop)(damaged)
            r.fault = dead_at(*death)
            for _ in range(8):
                assert r.restoring and r.status() is None and not r.retry()
                try:
                    r.work()
                    break
                except Crash:
                    if not r.restoring:  # died just after the checkpoint: a restart begins again
                        r.stop()
                    r.held = r.held if durable else {}
            r.check()
            assert not r.valid & set(damaged)
            holes = len(r.valid) < 4
            assert r.phase == {"VERIFY_NORMAL": "RECEIVING" if holes else phase,
                               "VERIFY_REPAIR": "REPAIR" if holes or len(r.checked) < 2 else phase}.get(phase, phase)
            count += 1
    return f"earlier rule reproduced; {count} restore cases, status hidden until the checkpoint"


# --- B2: publication -----------------------------------------------------------------------------------------
class Disk:
    """Names and contents with explicit barriers. Unsynced name changes may each survive a power loss or not."""

    def __init__(self, foreign):
        self.names, self.pending, self.inodes, self.next = {}, [], {}, 1
        if foreign:
            self.names["final"] = self.create_inode("foreign")
        self.synced = dict(self.names)

    def create_inode(self, data):
        self.next += 1
        self.inodes[self.next] = [data, data]  # visible, durable
        return self.next

    def change(self, **names):  # one atomic name operation; None removes
        self.pending.append(names)
        self.apply(self.names, names)

    @staticmethod
    def apply(table, names):
        for k, v in names.items():
            table.pop(k, None) if v is None else table.update({k: v})

    def barrier(self):
        self.synced, self.pending = dict(self.names), []

    def power_loss(self, keep):
        for k, op in enumerate(self.pending):
            if keep >> k & 1:
                self.apply(self.synced, op)
        self.names, self.pending = dict(self.synced), []
        for i in self.inodes.values():
            i[0] = i[1]


def publish(rec, disk, old, linked, racer, cancel):
    """One incarnation, resumed from the durable record. Each yield is a possible stop."""
    if rec["phase"] == "NEW":
        rec["temp"] = "temp"  # recorded before the file exists, so an orphan can be found and removed
        yield
        if "temp" in disk.names:
            disk.change(temp=None)
        disk.change(temp=disk.create_inode(None))
        yield
        disk.barrier()
        yield
        rec.update(phase="RECEIVING", id=disk.names["temp"])
        yield
    if rec["phase"] == "RECEIVING":
        disk.inodes[rec["id"]][0] = "object"
        yield
        disk.inodes[rec["id"]][1] = disk.inodes[rec["id"]][0]  # payload flush, then the whole-object check
        yield
        rec["phase"] = "PUBLISHING"
        yield
    if racer and "final" not in disk.names and rec["phase"] == "PUBLISHING":
        disk.names["final"] = disk.synced["final"] = disk.create_inode("foreign")  # someone else takes the name
    while rec["phase"] == "PUBLISHING":
        ours = {n for n in ("temp", "final") if disk.names.get(n) == rec["id"]}
        if cancel and "final" not in ours:
            rec["phase"] = "ABANDONED"
            yield
            break
        if "final" in ours:
            if not (old and rec.get("restarted")):
                disk.barrier()  # always redone: a visible name proves nothing about durability
                yield
            assert disk.inodes[rec["id"]][0] == "object"
            rec["phase"] = "VERIFIED"
            yield
        elif "final" in disk.names:
            rec["blocked"] = True  # never replaced; the application picks another name or cancels
            return
        elif not ours:
            rec["phase"] = "FAILED"
            return
        elif linked:
            disk.change(final=rec["id"])
            yield
        else:
            disk.change(final=rec["id"], temp=None)
            yield
    if rec["phase"] == "VERIFIED":
        rec["COMPLETE"] = True
        yield
    if disk.names.get("temp") == rec["id"] and rec["phase"] in ("VERIFIED", "ABANDONED"):
        disk.change(temp=None)  # cleanup obligation, identity checked, repeatable
        yield
        disk.barrier()
        yield


def b2():
    def trace(script, old, linked, foreign, racer, cancel):
        """script: (stop step, kind) pairs. kind None = process death, otherwise the unsynced changes kept."""
        disk, rec = Disk(foreign), {"phase": "NEW"}
        for stop, kind in script + ((None, None),):
            steps = 0
            for _ in publish(rec, disk, old, linked, racer, cancel):
                steps += 1
                if steps == stop:
                    break
            rec["restarted"] = True
            if kind is not None:
                disk.power_loss(kind)
            if rec.get("COMPLETE") and disk.inodes.get(disk.names.get("final"), [None])[0] != "object":
                return "LOST"
        if foreign or racer:
            if "final" in disk.names and rec["phase"] != "VERIFIED":
                assert disk.inodes[disk.names["final"]][0] == "foreign", "a foreign file was replaced"
        if rec["phase"] == "ABANDONED":
            assert disk.names.get("temp") != rec["id"] and disk.names.get("final") != rec["id"]
        return "BLOCKED" if rec.get("blocked") and rec["phase"] == "PUBLISHING" else rec["phase"]

    faults = [(s, k) for s in range(1, 13) for k in (None, 0, 1, 2, 3)]
    scripts = [()] + [(a,) for a in faults] + list(itertools.product(faults, faults))
    deep = [(a, b, c) for a in faults for b in faults for c in faults if a[1] is None and b[1] in (None, 0) and c[1] == 0]
    assert any(trace(s, True, False, False, False, False) == "LOST" for s in scripts), "earlier rule should lose data"
    runs = 0
    for linked, foreign, racer, cancel in itertools.product((0, 1), repeat=4):
        for script in scripts + (deep if not (foreign or racer) else []):
            end = trace(script, False, linked, foreign, racer, cancel)
            if foreign or racer:
                assert end in ("BLOCKED", "ABANDONED", "VERIFIED")
                assert not (foreign and end == "VERIFIED")
            else:
                assert end == "VERIFIED" or (cancel and end == "ABANDONED"), (end, script)
            runs += 1

    # What a destination can promise decides whether the engine may promise it.
    def outcome(durable_data, durable_names, no_replace, policy, handed_off=False):
        if policy == "engine-durable":
            return "VERIFIED" if durable_data and durable_names and no_replace else "REFUSED"
        return "VERIFIED" if handed_off else "AWAITING HANDOFF"  # COMPLETE only after the application confirms
    for caps in itertools.product((0, 1), repeat=3):
        assert (outcome(*caps, "engine-durable") == "VERIFIED") == all(caps)
        assert outcome(*caps, "application") == "AWAITING HANDOFF"
        assert outcome(*caps, "application", handed_off=True) == "VERIFIED"
    return f"earlier rule loses a completed file; {runs} traces with up to three stops lose none"


# --- H1: admission ------------------------------------------------------------------------------------------
def h1():
    budget, n = 1024, 7865
    window = 8 * (budget - 41)
    assert window == 7864 and chunk_count(n * 984, 984) == n
    pending, cursor, refused = bytearray(b"\1" * window + b"\0"), 0, 0  # earlier rule: drop when full
    for _ in range(2 * window):
        i = pending.find(1, cursor)
        i = pending.find(1) if i < 0 else i
        pending[i], cursor = 0, i + 1
        pending[i] = 1  # a stale duplicate takes the slot back first
        refused += 1    # then the request for item 7,864 finds the set full
    assert not pending[window] and refused == 15728

    s = Sender(n, None, None)
    s.receive(("REQUEST", "chunk", range(window)))
    served = None
    for pull in range(1, 2 * window):
        _, i, _ = s.pull()
        if i == window:
            served = pull
            break
        s.receive(("REQUEST", "chunk", (i,)))
        s.receive(("REQUEST", "chunk", (window,)))
    assert served == n, served

    # Every class saturated and re-raised before every pull: each item is served within classes x items pulls.
    s = Sender(60, 7, 3, gen_steps=1)
    worst, waiting, limit = 0, {}, 5 * 60
    for pull in range(4000):
        s.receive(("REQUEST_RECOVERY",))
        s.bits["manifest"][0] = 1
        for target, count in (("chunk", 60), ("crc", 9), ("sha", 20)):
            s.receive(("REQUEST", target, range(count)))
            for i in range(count):
                waiting.setdefault((target, i), pull)
        s.work()
        m = s.pull()
        key = {"DATA": ("chunk", m[1] if len(m) > 1 else 0), "PAGE": (m[1:3])}.get(m[0])
        if key:
            worst = max(worst, pull - waiting.pop(key))
    assert worst <= limit and all(4000 - t <= limit for t in waiting.values())
    s.restart()
    assert s.pull() is None, "nothing pending survives a restart; receivers ask again"
    return f"earlier rule refused {refused:,} of {refused:,}; now served at pull {served:,}; worst mixed wait {worst} of {limit}"


# --- H2: productive residency -------------------------------------------------------------------------------
def h2():
    n, width = 246, 237
    assert page_layout(1, n, 1024) == (1, width, 2)
    held, discarded = 0, 0  # earlier rule: only the current selection pins a page
    for _ in range(100):
        wanted, held = held, 1 - held   # request a hole on the held page, then switch before its DATA arrives
        discarded += wanted != held
    assert discarded == 100

    r = Receiver(n, width, None, cache=1)
    r.receive(("MANIFEST",))
    turns, page = 0, 0
    while r.phase == "RECEIVING":  # the same application now wants to switch after every request
        r.receive(("PAGE", "crc", page, True))
        hole = next(i for i in r.span("crc", page) if i not in r.valid)
        assert not r.release(("crc", page)), "a page is kept until it has been productive"
        r.receive(("PAGE", "crc", 1 - page, True))
        assert ("crc", page) in r.held, "an arriving page does not displace it"
        r.receive(("DATA", hole, hole))
        assert hole in r.valid
        assert r.release(("crc", page))
        page = 1 - page if r.needed("crc", 1 - page) else page
        turns += 1
    assert turns == n

    # Recovery with nothing missing: V is full, and one SHA-256 page is lost repeatedly.
    r = Receiver(6, None, 2, cache=1)
    r.phase, r.rlist, r.recoveries, r.valid, r.store = "REPAIR", 0, 1, set(range(6)), [0, 1, 2, 3, 4, 5]
    for _ in range(5):
        assert r.retry(window=1)[0][:2] == ("REQUEST", "sha"), "unchecked pages are requested with no holes"
        r.restart()
        r.bounded = True
        r.work()
    for p in range(3):
        r.receive(("PAGE", "sha", p, True))
        assert r.work() and p in r.checked  # local work, no further message
        assert r.phase == ("REPAIR" if p < 2 else "VERIFY_REPAIR")

    # A page of the list that no longer governs the phase must not hold the only slot (found by the random model).
    r = Receiver(4, 2, 2, cache=1, durable_pages=True)
    r.phase, r.rlist, r.recoveries, r.valid, r.store = "REPAIR", 0, 1, {0, 1}, [0, 1, None, None]
    r.held = {("crc", 1): False}
    assert r.retry(window=1)
    r.receive(("PAGE", "sha", 0, True))
    assert ("sha", 0) in r.held
    return f"earlier rule discarded {discarded} of 100; now {turns} of {turns} accepted with one slot"


# --- H3: generation, binding, conflicts ---------------------------------------------------------------------
def h3():
    for first in (("REQUEST_RECOVERY",), ("REQUEST", "sha", (0,))):  # also a cold resume that sees only a page request
        s = Sender(8, None, 2, gen_steps=3)
        for _ in range(50):
            s.receive(first)
            s.receive(("REQUEST", "sha", (1, 3)))
            s.receive(("REQUEST_RECOVERY",))
            s.work()
            s.pull()
        assert s.passes == 1, "one pass per incarnation however often it is requested"
    s = Sender(8, None, 2, gen_steps=3)
    s.receive(("REQUEST_RECOVERY",))
    assert s.pull() is None, "nothing is sent from an unfinished list"
    s.job = "paused"
    for _ in range(20):
        s.receive(("REQUEST_RECOVERY",))
        s.receive(("REQUEST", "sha", (0,)))
        s.work()
    assert s.passes == 1 and s.pull() is None, "the wire cannot restart a paused pass"
    s.resume()
    for _ in range(3):
        s.work()
    assert s.pull()[0] == "RECOVERY_MANIFEST" and s.pull()[0] == "PAGE"
    s = Sender(8, None, 2, gen_steps=3)
    s.receive(("REQUEST", "sha", (0,)))
    s.receive(("COMPLETE",))
    for _ in range(5):
        s.work()
    assert s.pull() == ("ACK",) and s.pull() is None and s.job == "none", "completion discards the pass"

    # A CRC recomputed from the bytes being sent always matches itself. Only the committed root exposes a change.
    entries = [bytes([i]) * 8 for i in range(5)]
    committed = root([leaf(1, e) for e in entries])
    changed = entries[:2] + [b"\xff" * 8] + entries[3:]
    assert root([leaf(1, e) for e in changed]) != committed

    # Which phases take, ignore or fail on a recovery list. A=0 is accepted first; B=1 is a different list.
    def at(phase, restoring=False):
        r = Receiver(2, None, 1, cache=1)
        r.phase, r.store, r.valid, r.restoring = phase, [0, 1], {0, 1}, restoring
        if phase in ("REPAIR", "VERIFY_REPAIR"):
            r.rlist, r.recoveries, r.checked = 0, 1, {0}
        return r
    cases = 0
    for phase in ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR", "PUBLISHING", "VERIFIED",
                  "CONFIRMED", "FAILED", "ABANDONED"):
        for ident, tag_ok, restoring in itertools.product((0, 1), (True, False), (False, True)):
            r = at(phase, restoring)
            before = (r.phase, set(r.checked), set(r.valid), r.rlist)
            r.receive(("RECOVERY_MANIFEST", ident, tag_ok))
            after = (r.phase, r.checked, r.valid, r.rlist)
            if restoring or not tag_ok:
                assert after == before
            elif phase == "WAIT_RECOVERY":
                assert after == ("REPAIR", set(), {0, 1}, ident)
            elif phase in ("REPAIR", "VERIFY_REPAIR") and ident == 1:
                assert r.reason == "RECOVERY_CONFLICT"
            else:
                assert after == before, (phase, ident)
            cases += 1
    r = at("WAIT_RECOVERY")
    r.receive(("RECOVERY_MANIFEST", 0, True))      # A
    r.receive(("PAGE", "sha", 0, True))
    r.work()
    r.bounded = True
    r.restart()
    r.work()
    r.receive(("RECOVERY_MANIFEST", 0, True))      # A again keeps progress
    assert r.checked == {0} and r.phase == "REPAIR"
    r.receive(("RECOVERY_MANIFEST", 1, False))     # B with a bad tag
    assert r.phase == "REPAIR"
    r.receive(("RECOVERY_MANIFEST", 1, True))      # B
    assert (r.phase, r.reason) == ("FAILED", "RECOVERY_CONFLICT")

    # SHA-256 alone decides in REPAIR, and a wrong whole digest ends the transfer without a second recovery.
    r = Receiver(1, None, None)
    r.phase, r.rlist, r.recoveries, r.checked = "REPAIR", 0, 1, {0}
    r.receive(("DATA", 0, -1))
    assert not r.valid, "late DATA with the right CRC and the wrong SHA-256 is rejected"
    r.phase, r.valid, r.store = "VERIFY_REPAIR", {0}, [-1]
    r.work()
    assert (r.phase, r.reason) == ("FAILED", "INTEGRITY_INCONSISTENCY")
    return f"one pass per incarnation; {cases} recovery-list cases and the A, restart, A, bad B, B sequence"


# --- H4: admission and reservations -------------------------------------------------------------------------
class Budget:
    """Shared budget. A reservation is returned only when cleanup is known to be finished."""

    def __init__(self, **limits):
        self.limits, self.used, self.live = limits, dict.fromkeys(limits, 0), {}

    def reserve(self, key, need):
        if any(self.used[k] + need[k] > self.limits[k] for k in self.limits):
            return False
        for k in self.limits:
            self.used[k] += need[k]
        self.live[key] = need
        return True

    def release(self, key, reconciled):
        if reconciled:
            for k, v in self.live.pop(key).items():
                if k in self.used:
                    self.used[k] -= v


def h4():
    direct = plan(GiB, 65496, 65536, "receiver", staging_copies=0)
    sequential = plan(GiB, 65496, 65536, "receiver", staging_copies=1)
    assert direct["payload"] == GiB and sequential["payload"] == 2 * GiB
    assert plan(GiB, 65496, 65536, "receiver", staging_copies=0, payload_in_memory=True)["memory"] > GiB
    limits = {"payload": 3 * GiB // 2, "metadata": 2**28, "memory": 2**24}
    assert GiB <= limits["payload"], "the earlier estimate (payload_bytes) would have admitted this"
    assert not Budget(**limits).reserve("a", sequential) and Budget(**limits).reserve("a", direct)

    for order in itertools.permutations(("a", "b")):  # two acceptances against the last reservation
        shared = Budget(**limits)
        assert [shared.reserve(k, direct) for k in order] == [True, False]
        shared.release(order[0], reconciled=False)      # ambiguous commit, or staging not yet deleted
        assert not shared.reserve(order[1], direct), "an unreconciled reservation is still in use"
        shared.release(order[0], reconciled=True)
        assert shared.reserve(order[1], direct) and shared.used == {k: direct[k] for k in limits}

    small = {**limits, "memory": direct["memory"] - 1}   # quotas lowered before a restart
    assert not Budget(**small).reserve("a", direct), "the restored transfer pauses, keeping its record"
    # The representation is what costs: a dense window is one small frame, scattered indices are not.
    huge = 2**20
    assert 8 * (huge - 41) == 8388280
    sender = plan(100 * GiB, 984, 1024, "sender")
    n, crc_pages, sha_pages = 109120105, 1417145, 21824021
    assert sender["pending_bits"] == n + crc_pages + sha_pages
    assert plan(2**20, 1, 65536, "sender")["recovery_list"] == 32 * 2**20, "1 MiB of one-octet chunks"
    return "2x staging refused at 1.5 GiB, last reservation given once, held until reconciled"


# --- M4: progress records -----------------------------------------------------------------------------------
def m4():
    def replay(header, journal):
        gen, phase, valid, checked = header
        valid, checked, expect = set(valid), set(checked), 0
        for r_gen, seq, op, item, intact in journal:
            if not intact or r_gen != gen or seq != expect:
                break
            (valid if op == "V" else checked).add(item)
            expect += 1
        return phase, valid, checked

    # Why clears are not journal records: losing the last one would bring a damaged chunk back.
    _, valid, _ = replay((1, "REPAIR", {0, 1}, set()), [(1, 0, "V", 2, True), (1, 1, "clear 0", 0, False)])
    assert 0 in valid
    traces = 0
    ops = ("V0", "V1", "V2", "K0", "clear0", "clear1", "fold")
    for script in itertools.product(ops, repeat=5):
        header, journal, valid, checked, seq = (1, "REPAIR", frozenset(), frozenset()), [], set(), set(), 0
        for op in script:
            states = [(header, list(journal))]               # stop before anything reaches storage
            may = (set(valid), set(checked))
            if op[0] in "VK":                                # monotone additions only
                if op[0] == "K" or int(op[1]) not in valid:
                    target = valid if op[0] == "V" else checked
                    states.append((header, journal + [(header[0], seq, op[0], int(op[1]), False)]))  # torn
                    target.add(int(op[1]))
                    may[0].update(valid), may[1].update(checked)
                    journal.append((header[0], seq, op[0], int(op[1]), True))
                    seq += 1
            else:                                            # a clear or a fold writes a new checkpoint
                if op != "fold":
                    may = None                               # either side of the clear is a correct answer
                    before = (set(valid), set(checked))
                    valid.discard(int(op[-1]))
                    checked.discard(0)
                header = (header[0] + 1, "REPAIR", frozenset(valid), frozenset(checked))
                states.append((header, list(journal)))       # header switched, old journal still present
                journal, seq = [], 0
            for h, j in states:
                _, v, k = replay(h, j)
                if may is None:
                    assert (v, k) in (before, (valid, checked)), "a clear is seen whole or not at all"
                else:
                    assert v <= may[0] and k <= may[1]
            for cut in range(len(journal)):                  # damage to an acknowledged record only loses work
                bad = [(*r[:4], r[4] and i != cut) for i, r in enumerate(journal)]
                _, v, k = replay(header, bad)
                assert v <= valid and k <= checked
            _, v, k = replay(header, journal)
            assert (v, k) == (valid, checked)
            traces += 1
    return f"journalled clears can resurrect a chunk; {traces:,} commit points with additions only cannot"


TESTS = {"b1": b1, "b2": b2, "h1": h1, "h2": h2, "h3": h3, "h4": h4, "m4": m4}

if __name__ == "__main__":
    for name in sys.argv[1:] or TESTS:
        print(f"check_rules {name}: ok, {TESTS[name]()}")
