#!/usr/bin/env python3
"""Directed, deterministic regressions for the PROPOSED V1 Draft 3, one group per finding or family of findings.

Where practical each test first runs the earlier rule and requires it to FAIL in the way the review described, then
runs the corrected rule. These are design models; passing says nothing about a real disk, database or library.
check_storage.py holds the groups about files, hand-over, progress records and budgets.
Usage: check_rules.py [name ...]     names: see TESTS at the end; the default is all of them
"""
import copy
import hashlib
import itertools
import json
import pathlib
import random
import sys

from check_layout import PREFIX, chunk_count, fold, leaf, page_layout, plan, proof, root
from check_lifecycle import WRITING, Crash, Receiver, Sender
from check_storage import Budget, affected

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


def finish(r, supply=lambda i: i, select_all=True, limit=2000):
    """A perfect sender and an application that keeps going. Returns the chunks and pages that had to be sent."""
    chunks = pages = 0
    if select_all:
        r.select(None)
    for _ in range(limit):
        try:
            while r.work():
                r.check()
            if r.phase in ("VERIFIED", "FAILED"):
                r.check()
                return chunks, pages
            for m in r.retry(random.Random(0)):
                if m[0] == "REQUEST_RECOVERY":
                    r.receive(("RECOVERY_MANIFEST", 0, True))
                elif m[1] == "chunk":
                    for i in sorted(m[2]):
                        chunks += 1
                        r.receive(("DATA", i, supply(i)))
                else:
                    for p in sorted(m[2]):
                        pages += 1
                        r.receive(("PAGE", m[1], p, True))
        except Crash:
            r.restart()
        r.check()
    raise AssertionError(f"no end: {r.phase}, {len(r.valid)} of {r.n}")


# --- B1, A10: restored progress -----------------------------------------------------------------------------
def b1():
    old = Receiver(4, None, 2)  # B=137, N=4: the first rule only removed pages from K
    old.phase, old.rlist, old.valid, old.bytes.disk = "REPAIR", 0, {0, 2, 3}, [-1000, None, 2, 3]
    try:
        old.check()
        raise SystemExit("B1: the earlier rule was expected to report damaged progress")
    except AssertionError:
        pass

    count = paused = 0
    for phase, evidence, quiet, durable, reads, death, damaged, power in itertools.product(
            ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR", "PUBLISHING"), (0, 1), (0, 1), (0, 1), (0, 1),
            ((), ("restore",), ("before-commit",), ("after-commit",), ("before-write",), ("write",),
             ("restore", "before-commit", "write", "after-commit")),
            ((), (0,), (1, 3), ((0, -1, False),)), (None, (), (2,))):
        if quiet and not evidence and damaged and phase not in WRITING:
            continue  # the adapter promises that this cannot happen
        r = Receiver(4, 2, 2, cache=2, durable_pages=bool(durable), evidence=bool(evidence), quiet=bool(quiet),
                     durable_reads=bool(reads))
        hole = {2} if phase in ("RECEIVING", "REPAIR") else set()
        r.phase, r.valid = phase, {0, 1, 2, 3} - hole
        r.bytes.cache, r.bytes.disk = ([None if i in hole else i for i in range(4)] for _ in range(2))
        if phase in ("REPAIR", "VERIFY_REPAIR"):
            r.rlist, r.recoveries, r.checked = 0, 1, {0, 1}
        r.held = {(r.kind(), 0): False, (r.kind(), 1): False}
        r.restart(damaged, power)
        hurt = {d[0] if isinstance(d, tuple) else d for d in damaged}
        assert r.restoring and r.status() is None and not r.retry()
        r.receive(("DATA", 2, 2))
        assert 2 not in r.valid or 2 not in hole, "input is ignored while restoring"
        r.fault = dead_at(*death)
        while r.restoring and not r.waiting:
            try:
                r.work()
            except Crash:
                r.restart()
        assert not r.writes, "a restore writes no payload"
        r.check()
        count += 1
        if phase == "PUBLISHING":  # sealed: read at most, never written, never reopened
            r.fault = dead_at()
            in_doubt = hurt if evidence else not quiet
            if in_doubt and not reads:
                assert r.waiting and r.phase == "PUBLISHING" and not r.work() and not r.retry()
                r.abandon()
                paused += 1
            else:
                assert r.phase == ("FAILED" if hurt else "PUBLISHING"), (damaged, evidence, quiet, reads)
                finish(r)
            assert not r.writes and r.phase in ("ABANDONED", "FAILED", "VERIFIED")
            continue
        assert not r.valid & hurt, "damage counts as valid"
        assert not (r.phase == phase and phase.startswith("VERIFY") and len(r.valid) < 4)
        sent, _ = finish(r)
        assert r.phase == "VERIFIED" and r.recoveries <= 1
        if phase != "WAIT_RECOVERY":
            assert sent <= len(hole | hurt) + 1, (sent, phase, damaged)

    # Rechecking holds one chunk at a time: read, write, flush, commit. Then stop at every step and change what readers see.
    r = Receiver(6, None, None)
    r.phase, r.valid, r.bytes.cache, r.bytes.disk = "RECEIVING", set(range(6)), list(range(6)), list(range(6))
    r.restart()
    steps, read, write = [], r.read, r.write
    r.read = lambda i: steps.append(("read", i)) or read(i)
    r.write = lambda i, v: steps.append(("write", i)) or write(i, v)
    r.work()
    assert not steps, "the restore itself reads nothing"
    while r.uncertain:
        r.work()
    assert steps == [(what, i) for i in range(6) for what in ("read", "write")]
    for repaired, first, second, change in itertools.product((0, 1), *[("before-write", "write", "before-commit", "after-commit",
                                                                       "restore")] * 2, (-3, -1003, None)):
        r = Receiver(4, None, None)
        r.phase, r.valid = ("REPAIR", {0, 1, 2, 3}) if repaired else ("RECEIVING", {0, 1, 2, 3})
        if repaired:
            r.rlist, r.recoveries, r.checked = 0, 1, {0}
        r.bytes.cache, r.bytes.disk = list(range(4)), list(range(4))
        r.restart((), ())
        r.fault, crash_restart = dead_at(first, second), r.restart

        def restart():
            r.bytes.cache[2] = r.bytes.disk[2] if change is None else change  # readers now see something else
            crash_restart()
        r.restart = restart
        finish(r)
        assert r.phase == "VERIFIED" and r.whole(r.bytes.disk) and r.recoveries <= 1

    # Evidence must name every chunk that shares a damage unit with the write, not only the written one.
    for named, honest in (((1,), False), (affected(5, 5, 4, 15, 5), True)):
        r = Receiver(3, None, None, evidence=True)
        r.phase, r.valid, r.bytes.cache, r.bytes.disk = "RECEIVING", {0, 2}, [0, None, 2], [-1000, None, -1002]
        r.damage, r.restoring = set(named), True
        r.work()
        try:
            r.check()
            assert honest
        except AssertionError:
            assert not honest, "neighbours of the written chunk are named too"

    # Only missing or damaged bytes travel again. The earlier rule cleared everything it could not recheck at once.
    def paged(**kw):
        r = Receiver(64, 8, 8, cache=1, **kw)
        r.phase, r.valid = "RECEIVING", set(range(48))
        r.bytes.cache = [i if i < 48 else None for i in range(64)]
        r.bytes.disk = list(r.bytes.cache)
        return r
    r = paged()
    r.restart([5])
    r.valid = set()   # the earlier rule
    r.restoring, r.damage = False, set()
    earlier, _ = finish(r)
    r = paged()
    r.restart([5])
    r.work()
    assert r.status() == (0, 48), "uncertain chunks are shown apart from validated ones"
    r.receive(("PAGE", "crc", 0, True))
    assert not [m for m in r.retry() if m[1] == "chunk"], "the page is here, so its chunks are rechecked before any request"
    now, _ = finish(r)
    assert (earlier, now) == (64, 17)

    # Readers see good bytes that never reached the disk. Rechecking without writing them again proves nothing.
    for reads in (False, True):
        r = Receiver(1, None, None, durable_reads=reads)
        r.phase, r.uncertain, r.bytes.cache, r.bytes.disk = "RECEIVING", {0}, [0], [None]
        r.work()
        r.check()
        assert (0 in r.valid) != reads, "written again, or seen to be absent"
    return f"earlier rule reproduced; {count} restore cases, {paused} paused with nothing written; 17 chunks sent again, not 64"


# --- R1: a whole-object mismatch cannot be overruled -----------------------------------------------------------
def crc32c(data):
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


class Real(Receiver):
    """The same rules with real octets, CRC-32C and SHA-256."""

    def __init__(self, chunks, crcs=None, **kw):
        super().__init__(len(chunks), **kw)
        self.crcs = crcs or [crc32c(c) for c in chunks]
        self.shas = [hashlib.sha256(c).digest() for c in chunks]
        self.digest = hashlib.sha256(b"".join(chunks)).digest()

    def passes(self, kind, i, value):
        return value is not None and (crc32c(value) == self.crcs[i] if kind == "crc"
                                      else hashlib.sha256(value).digest() == self.shas[i])

    def whole(self, values):
        return None not in values and hashlib.sha256(b"".join(values)).digest() == self.digest


def collision():
    path = pathlib.Path(__file__).resolve().parents[4] / "spec/v1/test-vectors/integrity.json"
    pair = json.loads(path.read_text())["collision"]
    good, bad = bytes.fromhex(pair["original_hex"]), bytes.fromhex(pair["modified_hex"])
    assert crc32c(b"123456789") == 0xE3069283 and crc32c(good) == crc32c(bad) == int(pair["crc32c"], 16)
    assert len(good) == len(bad) and hashlib.sha256(good).digest() != hashlib.sha256(bad).digest()
    return good, bad


def r1():
    good, bad = collision()
    chunks = [good, b"other"]

    class Earlier(Real):
        def restore(self):  # ee48927: when the whole check fails, passing CRCs still prove every chunk
            lost = {i for i in self.valid if not self.passes("crc", i, self.read(i))}
            self.commit(phase="FAILED" if lost else self.phase, restoring=False)

    def at(cls, repaired, width, held, sealed=True, **kw):
        r = cls(chunks, e_crc=width, e_sha=width, cache=2, durable_pages=held, **kw)
        r.phase, r.valid = "PUBLISHING" if sealed else "VERIFY_REPAIR" if repaired else "VERIFY_NORMAL", {0, 1}
        r.bytes.cache, r.bytes.disk = list(chunks), list(chunks)
        if repaired:
            r.rlist, r.recoveries, r.checked = 0, 1, set(r.all_pages("sha"))
        if width and held:
            r.held = {(r.kind(), p): False for p in range(2)}
        return r

    r = at(Earlier, False, None, False)
    r.restart([(0, bad, True)])
    while r.work():
        pass
    assert r.phase == "VERIFIED" and not r.whole(r.bytes.disk), "the earlier rule should accept the collision"

    ends, cases = {}, 0
    for sealed, repaired, width, held, exposed, evidence, reads, visible in itertools.product(
            (0, 1), (0, 1), (None, 1), (0, 1), (0, 1), (0, 1), (0, 1), (0, 1)):
        if exposed and not sealed:
            continue
        r = at(Real, repaired, width, bool(held), sealed, evidence=bool(evidence), durable_reads=bool(reads))
        r.exposed = bool(exposed)
        r.restart([(0, bad, bool(visible))])
        if sealed:
            while r.work():
                pass
            if reads:
                assert (r.phase, r.reason) == ("FAILED", "STORAGE_LOST")
            else:  # the application may still confirm a copy that it made and checked itself
                assert r.waiting and r.phase == "PUBLISHING"
                r.confirm() if exposed and r.whole(r.bytes.cache) else r.abandon()
                assert r.phase == ("VERIFIED" if exposed and not visible else "ABANDONED")
            assert not r.writes and r.bytes.disk[0] == bad, "a sealed object is never written"
        else:
            sent, _ = finish(r, lambda i: chunks[i])
            hidden = not visible and not reads  # readers still see the good bytes, which are written again
            assert (r.phase, r.recoveries, sent) == (("VERIFIED", int(repaired), 0) if hidden else ("VERIFIED", 1, 1))
        ends[r.phase] = ends.get(r.phase, 0) + 1
        cases += 1
    for repaired, kw in itertools.product((0, 1), ({"evidence": True}, {"quiet": True})):
        r = at(Real, repaired, 1, False, **kw)  # an ordinary stop: an intact sealed object goes on without being read
        r.read = lambda i: 1 / 0
        r.restart()
        while r.work():
            pass
        assert r.phase == "VERIFIED" and not r.writes

    # The offered CRC-32C of chunk 0 belongs to wrong bytes. SHA-256 alone decides once the recovery list is accepted.
    wrong = b"wrong byt"
    stops = 0
    for point, nth, power in itertools.product(("before-write", "write", "check", "restore", "before-commit", "after-commit",
                                                "publish"), range(6), (None, ())):
        r = Real(chunks, crcs=[crc32c(wrong), crc32c(chunks[1])], e_crc=None, e_sha=1, cache=1, quiet=True)
        r.receive(("MANIFEST",))
        left = [nth]

        def fault(p):
            if p == point and r.rlist is not None:
                left[0] -= 1
                return left[0] == -1
            return False
        r.fault = fault
        plain_restart = r.restart
        r.restart = lambda: plain_restart((), power)
        finish(r, lambda i: wrong if i == 0 and r.rlist is None else chunks[i])
        assert r.phase == "VERIFIED" and r.whole(r.bytes.disk) and not r.passes("crc", 0, r.bytes.disk[0])
        stops += left[0] < 0
    assert stops >= 20, stops
    return f"earlier rule verifies the fixture; {cases} cases never do ({ends}); SHA-only repair through {stops} stops"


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
    # The bound is per transfer (A13). An engine that serves T transfers in turn needs T times as many pulls.
    fleet = [Sender(1, None, None) for _ in range(6)]
    for t in fleet:
        t.bits["manifest"][0] = 1
        t.receive(("REQUEST", "chunk", (0,)))
    order = [k % 6 for k in range(60) if fleet[k % 6].pull()]
    assert order == list(range(6)) * 2, "every transfer is served once per round"
    assert len(order) == 12 > 5 * 1, "so 5 pulls cannot serve them all, and 5*T*m can"
    s.restart()
    assert s.pull() is None, "nothing pending survives a restart; receivers ask again"
    return f"earlier rule refused {refused:,} of {refused:,}; now served at pull {served:,}; worst mixed wait {worst} of {limit}"


# --- H2, R4, A2, A12: which pages stay --------------------------------------------------------------------------
class Pinned(Receiver):
    """ee48927: a page with any missing chunk stays until it is productive, whatever the application selected."""

    def needed(self, kind, p):
        return kind == self.kind() and ((kind == "sha" and p not in self.checked) or any(i not in self.valid for i in self.span(kind, p)))

    def droppable(self, key):
        return not self.needed(*key)


def h2():
    n, width = 246, 237
    assert page_layout(1, n, 1024) == (1, width, 2)
    held, discarded = 0, 0  # first version: only the current selection pins a page
    for _ in range(100):
        wanted, held = held, 1 - held   # request a hole on the held page, then switch before its DATA arrives
        discarded += wanted != held
    assert discarded == 100

    r = Receiver(n, width, None, cache=1)
    r.receive(("MANIFEST",))
    turns, page = 0, 0
    while r.phase == "RECEIVING":  # the same application wants to switch after every request
        r.select(r.span("crc", page))
        r.receive(("PAGE", "crc", page, True))
        r.select({next(i for i in r.span("crc", page) if i not in r.valid)})
        (_, _, (hole,)), = [m for m in r.retry(random.Random(1)) if m[1] == "chunk"]
        other = 1 - page if any(i not in r.valid for i in r.span("crc", 1 - page)) else page
        r.select(r.span("crc", other))
        assert ("crc", page) in r.held, "a page that owes an answer stays"
        r.receive(("PAGE", "crc", other, True))
        r.receive(("DATA", hole, hole))
        assert hole in r.valid
        page, turns = other, turns + 1
    assert turns == n

    # Recovery with nothing missing: V is full, and one SHA-256 page is lost repeatedly.
    r = Receiver(6, None, 2, cache=1, evidence=True)
    r.phase, r.rlist, r.recoveries, r.valid = "REPAIR", 0, 1, set(range(6))
    r.bytes.cache, r.bytes.disk = list(range(6)), list(range(6))
    for _ in range(5):
        assert r.retry(window=1)[0][:2] == ("REQUEST", "sha"), "unchecked pages are requested with no holes"
        r.restart()
        r.work()
    for p in range(3):
        r.receive(("PAGE", "sha", p, True))
        assert r.work() and p in r.checked  # local work, no further message
    assert r.work() and r.phase == "VERIFY_REPAIR"

    # A page of the list that no longer governs the phase must not hold the only slot (found by the random model).
    r = Receiver(4, 2, 2, cache=1, durable_pages=True)
    r.phase, r.rlist, r.recoveries, r.held = "REPAIR", 0, 1, {("crc", 1): False}
    r.receive(("PAGE", "sha", 0, True))
    assert ("sha", 0) in r.held
    return f"first rule discarded {discarded} of 100; now {turns} of {turns} accepted with one slot"


def r4():
    """Selections: a stale page, a seek before and after a request, lost requests, sparse work, 1, 2 and 4 slots."""
    def jump(cls, slots, asked, lose, supersede):
        """Hold pages 0.., perhaps request from them, then want page 7 first. Returns page 7 deliveries and chunks."""
        r = cls(64, 8, None, cache=slots)
        r.receive(("MANIFEST",))
        for p in range(slots):
            r.receive(("PAGE", "crc", p, True))
        if asked:
            r.retry(random.Random(3), window=64)  # handed off, and lost
        r.select(range(56, 64), supersede) if cls is Receiver else r.select(range(56, 64))
        rounds, sent = 0, 0
        while not set(range(56, 64)) <= r.valid and rounds < 2000:
            rounds += 1
            for m in r.retry(random.Random(rounds)):
                if rounds <= lose:
                    continue
                if m[1] == "chunk":
                    for i in m[2]:
                        r.receive(("DATA", i, i))
                        sent += 1
            r.receive(("PAGE", "crc", 0, True))  # a stale page that is no longer selected
            r.receive(("PAGE", "crc", 7, True))
        return rounds, sent, len(r.valid)

    for slots in (1, 2, 4):
        assert jump(Pinned, slots, False, 0, False) == (2000, 0, 0), "the earlier rule sends nothing for ever"
    worst = extra = cases = 0
    for slots, asked, lose, supersede in itertools.product((1, 2, 4), (False, True), (0, 5), (False, True)):
        rounds, sent, valid = jump(Receiver, slots, asked, lose, supersede)
        assert rounds <= lose + 12 and valid - 8 <= (slots if asked and not supersede else 0), (rounds, sent, valid)
        worst, extra, cases = max(worst, rounds - lose), max(extra, valid - 8), cases + 1

    # Only chunk 245 is selected. A stale genuine page 0 arrives before the requested page 1 (B = 1,024, one slot).
    for cls, enough in ((Pinned, False), (Receiver, True)):
        r = cls(246, 237, None, cache=1)
        r.receive(("MANIFEST",))
        r.select({245})
        r.receive(("PAGE", "crc", 0, True))
        for _ in range(50):
            r.receive(("PAGE", "crc", 1, True))
            for m in r.retry():
                if m[1] == "chunk":
                    assert m[2] == {245}, "nothing outside the selection is requested"
                    r.receive(("DATA", 245, 245))
        assert (r.valid == {245}) == enough
    # Withdrawn before anything was requested: the page goes at once. A selection of nothing requests nothing.
    r.select({3})
    r.receive(("PAGE", "crc", 0, True))
    r.select(())
    assert not r.held and r.retry() == []

    # An unselected page followed by delayed, correct DATA changes nothing at all (B = 1,024, N = 246).
    r = Receiver(246, 237, None, cache=1)
    r.receive(("MANIFEST",))
    r.select({245})
    r.receive(("PAGE", "crc", 0, True))
    r.receive(("DATA", 0, 0))
    assert not r.held and not r.valid and not r.writes

    # Selection decides what is requested. What arrives late is judged by its page alone (the third review's trace).
    r.select({0, 1})
    r.receive(("PAGE", "crc", 0, True))
    assert r.retry(window=9) == [("REQUEST", "chunk", {0, 1})]
    r.select({1}, supersede=True)
    r.receive(("DATA", 0, 0))
    assert r.valid == {0} and r.retry(window=9) == [("REQUEST", "chunk", {1})], "kept, but not requested again"
    r.select({245}, supersede=True)
    r.receive(("DATA", 1, 1))
    assert r.valid == {0} and not r.held, "its page is gone, so it is dropped"

    # A stable selection cannot fetch a page and give it up again without using it, whatever the work is.
    for kind, prepare in (("crc", {}), ("crc", {"uncertain": {0, 1}}), ("sha", {"phase": "REPAIR", "rlist": 0, "valid": {0, 1, 2, 3}})):
        r = Receiver(4, 2, 2, cache=1)
        r.phase, r.bytes.cache, r.bytes.disk = "RECEIVING", [0, 1, 2, 3], [0, 1, 2, 3]
        for name, value in prepare.items():
            setattr(r, name, value)
        r.receive(("PAGE", kind, 0, True))
        assert not r.release((kind, 0)) and (kind, 0) in r.held, "not before it has been useful"
        if prepare:
            r.work()                    # one uncertain chunk settled, or the page checked against stored bytes
        else:
            r.retry(window=1)
            assert not r.release((kind, 0))
            r.receive(("DATA", 0, 0))
        assert r.release((kind, 0))

    # The limit counts octets that are still owed, with a shorter last chunk. Below one chunk it is refused.
    for limit, sizes in ((10, [1, 1, 1]), (13, [2, 1]), (20, [2, 1]), (23, [3]), (99, [3])):
        r = Receiver(3, None, None, chunk=10, tail=3, limit=limit)
        r.receive(("MANIFEST",))
        got = []
        while r.phase == "RECEIVING":
            (_, _, batch), = r.retry(window=9)
            assert sum(map(r.size, batch)) <= limit
            got.append(len(batch))
            for i in batch:
                r.receive(("DATA", i, i))
        assert got == sizes, (limit, got)
    for n, limit, fits in ((3, 9, False), (3, 10, True), (1, 3, True), (1, 2, False)):
        try:
            Receiver(n, None, None, chunk=10, tail=3, limit=limit)
            assert fits
        except ValueError:
            assert not fits
    # Not a limit on what is in flight: superseded answers still travel, one more for every change of mind.
    r, flying = Receiver(64, 8, None, cache=1, limit=1), 0
    r.receive(("MANIFEST",))
    for p in range(8):
        r.select(r.span("crc", p), supersede=True)
        r.receive(("PAGE", "crc", p, True))
        flying += sum(m[1] == "chunk" for m in r.retry(window=1))
        assert sum(len(r.open(k)) for k in r.asked) == 1
    assert flying == 8

    # Outstanding work is bounded, so a change of mind wastes less than one allowance (A12).
    def restless(allowance, supersede):
        r = Receiver(512, 256, None, cache=1, limit=allowance)
        r.receive(("MANIFEST",))
        sent, page, turns = 0, 0, 0
        while r.phase == "RECEIVING" and turns < 5000:
            turns += 1
            r.select([i for i in r.span("crc", page) if i not in r.valid])
            r.receive(("PAGE", "crc", page, True))
            batch = [i for m in r.retry(random.Random(turns), window=10**9) if m[1] == "chunk" for i in sorted(m[2])]
            page = 1 - page
            r.select([i for i in r.span("crc", page) if i not in r.valid] or None, supersede)
            for i in batch:
                r.receive(("DATA", i, i))
                r.receive(("PAGE", "crc", page, True))  # takes the slot as soon as the rules allow
                sent += 1
        return sent, len(r.valid)
    kept, dropped = {a: restless(a, False) for a in (1, 16, 512)}, restless(16, True)
    assert all(done == 512 for _, done in kept.values())
    assert kept[1][0] == 512 and kept[16][0] <= 16 * 512
    assert dropped[1] == 0, "giving every answer up can prevent progress for as long as the application does it"
    r = Receiver(512, 256, None, cache=1, limit=16)
    r.receive(("MANIFEST",))
    assert finish(r)[0] == 512, "a selection that settles completes without waste"
    return (f"earlier rule sent 0 chunks in 2,000 deliveries; {cases} seeks finish within {worst} rounds and at most {extra} "
            f"unselected chunks; restless application sent {kept[1][0]}, {kept[16][0]} and {kept[512][0]} for 512 with 1, 16 and 512 outstanding")


# --- R3: known keys are classified before admission limits -------------------------------------------------------
def r3():
    def manifest(budget):  # an empty object, C = 1, one transfer ID; the envelope CRC is not needed here
        header = b"TACR" + b"\1\1\0\0" + bytes(range(16)) + (80).to_bytes(4, "big")
        body = bytes(8) + (1).to_bytes(4, "big") + budget.to_bytes(4, "big") + hashlib.sha256(b"").digest()
        return header + body + hashlib.sha256(PREFIX + header + body).digest() + bytes(4)

    def classify(frame, cap, role, known, earlier=False):
        declared, tag = int.from_bytes(frame[40:44], "big"), frame[-36:-4]
        if len(frame) > cap:
            return "drop"
        if earlier and declared > cap:
            return "drop"
        if not 112 <= declared or tag != hashlib.sha256(PREFIX + frame[:-36]).digest():
            return "drop"
        if known is None:
            return "drop" if declared > cap else "new offer"
        same = tag == known[-36:-4]
        return {"pending": ("same handle", "report a local conflict, keep the first"),
                "active": ("no effect", "fail with MANIFEST_CONFLICT"),
                "paused for resources": ("no effect", "fail with MANIFEST_CONFLICT, or drop"),
                "restoring or paused for I/O": ("drop", "drop"),
                "publishing": ("no effect", "no effect"),
                "verified": ("send COMPLETE", "no effect"),
                "failed or abandoned": ("drop", "drop"),
                "sending": ("report a role collision", "report a role collision")}[role][not same]

    first, other = manifest(4096), manifest(8192)
    assert len(first) == len(other) == 112
    assert classify(other, 4096, "active", first, earlier=True) == "drop", "the earlier order hides the conflict"
    assert classify(other, 4096, "active", first) == "fail with MANIFEST_CONFLICT"
    assert classify(other, 4096, None, None) == "drop" and classify(other, 8192, None, None) == "new offer"
    table = {}
    for role in ("pending", "active", "paused for resources", "restoring or paused for I/O", "publishing", "verified",
                 "failed or abandoned", "sending"):
        table[role] = classify(first, 4096, role, first), classify(other, 4096, role, first)
        assert table[role] == (classify(first, 8192, role, first), classify(other, 8192, role, first)), \
            "the declared budget does not matter for a known key"
        assert classify(other, 111, role, first) == "drop", "the actual frame limit always applies"
    assert table["active"][1] != table["verified"][1]
    return f"earlier order dropped the conflicting 112-octet offer; {len(table)} roles classified the same at both limits"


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
        r.phase, r.valid, r.restoring = phase, {0, 1}, restoring
        r.bytes.cache, r.bytes.disk = [0, 1], [0, 1]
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
    r.evidence = True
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
    r.phase, r.valid, r.bytes.cache = "VERIFY_REPAIR", {0}, [-1]
    r.work()
    assert (r.phase, r.reason) == ("FAILED", "INTEGRITY_INCONSISTENCY")
    # A3: one flipped bit in the stored recovery list. The committed root exposes it before anything is sent.
    n, budget = 200, 1024
    _, width, count = page_layout(2, n, budget)
    listed = [bytes([i]) * 32 for i in range(n)]
    hurt = list(listed)
    hurt[57] = b"\0" + hurt[57][1:]

    def leaves(entries):
        return [leaf(2, b"".join(entries[p * width:(p + 1) * width])) for p in range(count)]
    commitment, stored = root(leaves(listed)), leaves(hurt)
    assert root(stored) != commitment, "the earlier rule: a tree rebuilt from the damaged list is a second root"
    proofs = [proof(p, leaves(listed)) for p in range(count)]
    bad = [p for p in range(count) if fold(p, count, stored[p], proofs[p]) != commitment]
    assert bad == [57 // width], "exactly the damaged page is held back"
    s, r = Sender(8, None, 2, gen_steps=1), at("REPAIR")
    s.receive(("REQUEST_RECOVERY",))
    s.receive(("REQUEST", "sha", range(4)))
    s.work()
    assert s.pull() == ("RECOVERY_MANIFEST", 0, True)
    s.intact = False
    for _ in range(20):
        s.receive(("REQUEST_RECOVERY",))
        s.receive(("REQUEST", "sha", range(4)))
        assert s.pull() is None and s.job == "paused" and s.passes == 1
        s.work()
    s.resume()
    s.work()
    got = [s.pull() for _ in range(5)]
    assert s.passes == 2 and sum(m[0] == "PAGE" for m in got) == 4 and ("RECOVERY_MANIFEST", 0, True) in got
    for m in got:
        r.receive(m)
    assert r.reason is None, "the same list again, so no conflict"
    return f"one pass per incarnation; {cases} recovery-list cases and the A, restart, A, bad B, B sequence"


# --- Third review: a recovery commitment and a cancellation survive a damaged header --------------------------------
def older():
    """What e50c85c allowed when the newest checkpoint was unreadable, run through the ordinary transitions."""
    def wrong_value():  # one chunk with a CRC-preserving wrong value, as in the review
        r = Receiver(1, None, None)
        r.phase, r.valid, r.bytes.cache, r.bytes.disk = "WAIT_RECOVERY", {0}, [-1], [-1]
        return r
    r = wrong_value()
    r.receive(("RECOVERY_MANIFEST", 0, True))
    r.receive(("RECOVERY_MANIFEST", 1, True))
    assert r.reason == "RECOVERY_CONFLICT", "with the commitment, list B is a conflict"
    r = wrong_value()                             # the older checkpoint: no list, everything uncertain
    r.phase, r.valid, r.uncertain = "RECEIVING", set(), {0}
    while r.phase != "WAIT_RECOVERY":
        r.work()
    r.receive(("RECOVERY_MANIFEST", 1, True))
    assert (r.phase, r.rlist) == ("REPAIR", 1), "the older checkpoint accepts list B after list A"
    return "the older checkpoint accepts a second list; check_storage authority searches every order of the new rule"


# --- H4, A13: reservations --------------------------------------------------------------------------------------
def h4():
    direct = plan(GiB, 65496, 65536, "receiver", staging_copies=0)
    sequential = plan(GiB, 65496, 65536, "receiver", staging_copies=1)
    assert direct["payload"] == GiB and sequential["payload"] == 2 * GiB
    assert plan(GiB, 65496, 65536, "receiver", staging_copies=0, payload_in_memory=True)["memory"] > GiB
    limits = {"payload": 3 * GiB // 2, "metadata": 2**28, "memory": 2**24}

    def shared():
        b = Budget(limits)
        b.inventory("main", {})
        return b
    assert GiB <= limits["payload"], "the first estimate (payload_bytes) would have admitted this"
    assert not shared().reserve("a", sequential) and shared().reserve("a", direct)
    for order in itertools.permutations(("a", "b")):  # two acceptances against the last reservation
        b = shared()
        assert [b.reserve(k, direct) for k in order] == [True, False]
        b.release(order[0], reconciled=False)      # unclear commit, or staging not yet deleted
        assert not b.reserve(order[1], direct), "an unreconciled reservation is still in use"
        b.release(order[0], reconciled=True)
        assert b.reserve(order[1], direct) and all(b.used(k) == direct[k] for k in limits)

    # The representation is what costs: a dense window is one small frame, scattered indices are not.
    assert 8 * (2**20 - 41) == 8388280
    sender = plan(100 * GiB, 984, 1024, "sender")
    n, crc_pages, sha_pages = 109120105, 1417145, 21824021
    assert sender["pending_bits"] == n + crc_pages + sha_pages
    assert plan(2**20, 1, 65536, "sender")["recovery_list"] == 32 * 2**20, "1 MiB of one-octet chunks"
    base = plan(GiB, 65496, 65536, "sender")
    assert base["memory"] >= 3 * 65536, "input, output, and the page that DATA is checked against"
    assert plan(GiB, 65496, 65536, "sender", native=5000)["memory"] == base["memory"] + 5000
    return "2x staging refused at 1.5 GiB, last reservation given once, held until reconciled"


# --- The K prerequisite ---------------------------------------------------------------------------------------
def kreq():
    """Is "repair DATA only after its page is in K" needed for safety? Every reachable state of a tiny repair."""
    class Without(Receiver):
        def ready(self, kind, i):
            return True

    def explore(cls):
        r = cls(3, None, 2, cache=1, quiet=True)
        r.phase, r.rlist, r.recoveries, r.valid = "REPAIR", 0, 1, {0, 1}
        r.bytes.cache, r.bytes.disk = [0, -2, None], [0, -2, None]  # chunk 1 passes CRC-32C only

        def key(r):
            return (r.phase, frozenset(r.valid), frozenset(r.uncertain), frozenset(r.checked), tuple(r.bytes.disk),
                    tuple(r.bytes.cache), frozenset(r.held.items()), r.restoring, r.exposed)
        moves = [lambda r, p=p: r.receive(("PAGE", "sha", p, True)) for p in (0, 1)]
        moves += [lambda r, i=i, v=v: r.receive(("DATA", i, v)) for i in range(3) for v in (i, -i - 1)]
        moves += [lambda r: r.work(), lambda r: r.restart()]
        seen, todo, edges = {key(r): r}, [r], {}
        while todo:
            r = todo.pop()
            r.check()
            for move in moves:
                nxt = copy.deepcopy(r)
                move(nxt)
                edges.setdefault(key(nxt), set()).add(key(r))
                if key(nxt) not in seen:
                    seen[key(nxt)] = nxt
                    todo.append(nxt)
        ends = {k for k in seen if k[0] == "VERIFIED"}
        good, todo = set(ends), list(ends)
        while todo:
            for k in edges.get(todo.pop(), ()):
                if k not in good:
                    good.add(k)
                    todo.append(k)
        assert good == set(seen), f"a state that cannot finish: {next(k for k in seen if k not in good)}"
        return set(seen), {k[4] for k in ends}
    (with_k, ends), (without, other) = explore(Receiver), explore(Without)
    assert ends == other == {(0, 1, 2)} and with_k <= without

    # The final bytes cannot show the order. Correct repair DATA before the local scan: nothing is written, V stays.
    r = Receiver(3, None, 2, cache=1)
    r.phase, r.rlist, r.recoveries, r.valid = "REPAIR", 0, 1, {0}
    r.bytes.cache, r.bytes.disk = [0, None, None], [0, None, None]
    r.receive(("PAGE", "sha", 0, True))
    r.receive(("DATA", 1, 1))
    assert not r.writes and r.valid == {0} and not [m for m in r.retry() if m[1] == "chunk"]
    assert r.work() and r.checked == {0}
    r.receive(("DATA", 1, 1))
    assert r.writes == 1 and r.valid == {0, 1}
    return f"{len(with_k)} states with it, {len(without)} without; both safe, both always able to finish"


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


TESTS = {"b1": b1, "r1": r1, "h1": h1, "h2": h2, "r4": r4, "r3": r3, "h3": h3, "older": older, "h4": h4, "m4": m4,
         "kreq": kreq}

if __name__ == "__main__":
    for name in sys.argv[1:] or TESTS:
        print(f"check_rules {name}: ok, {TESTS[name]()}")
