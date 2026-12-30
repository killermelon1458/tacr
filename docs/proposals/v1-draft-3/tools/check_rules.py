#!/usr/bin/env python3
"""Directed, deterministic regressions for the PROPOSED V1 Draft 3, one group per mechanism.

Where practical a group first runs an earlier rule and requires it to FAIL, then runs the present rule. These are design
models; passing says nothing about a real disk, database or library. check_crash.py covers crashes and saved progress.
Usage: check_rules.py [name ...]     names: see TESTS at the end; the default is all of them
"""
import hashlib
import itertools
import json
import pathlib
import random
import sys

from check_layout import PREFIX, chunk_count, fold, leaf, page_layout, plan, proof, root
from check_lifecycle import Crash, Receiver, Sender

GiB = 2**30


def finish(r, supply=lambda i: i, limit=3000):
    """A perfect sender and an application that keeps going. Returns the chunks and pages that had to be sent."""
    chunks = pages = 0
    for _ in range(limit):
        try:
            while r.work():
                r.check()
            if r.phase in ("HELD", "VERIFIED", "FAILED"):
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
    raise AssertionError(f"no end: {r.phase}, {len(r.missing())} of {r.n} missing")


def loaded(r, phase, saved, values=None):
    """Put a receiver into a phase with this saved set and these stored bytes."""
    values = list(range(r.n)) if values is None else values
    r.phase, r.log_disk, r.log_seen, r.saved = phase, frozenset(saved), frozenset(saved), frozenset(saved)
    r.bytes.cache = [values[i] if i in saved else None for i in range(r.n)]
    r.bytes.disk = list(r.bytes.cache)
    return r


# --- Only the whole-object SHA-256 leads to success ------------------------------------------------------------------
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
        return isinstance(value, bytes) and (crc32c(value) == self.crcs[i] if kind == "crc"
                                             else hashlib.sha256(value).digest() == self.shas[i])

    def whole(self, values):
        return all(isinstance(v, bytes) for v in values) and hashlib.sha256(b"".join(values)).digest() == self.digest


def collision_pair():
    path = pathlib.Path(__file__).resolve().parents[4] / "spec/v1/test-vectors/integrity.json"
    pair = json.loads(path.read_text())["collision"]
    good, bad = bytes.fromhex(pair["original_hex"]), bytes.fromhex(pair["modified_hex"])
    assert crc32c(b"123456789") == 0xE3069283 and crc32c(good) == crc32c(bad) == int(pair["crc32c"], 16)
    assert len(good) == len(bad) and hashlib.sha256(good).digest() != hashlib.sha256(bad).digest()
    return good, bad


POINTS = ("write", "before-flush", "after-flush", "before-save", "after-save", "check", "restore", "before-commit", "after-commit")


def collision():
    """The fixture arrives as DATA, or an offered CRC-32C belongs to wrong bytes. Stop at every step, twice."""
    good, bad = collision_pair()
    chunks, wrong = [good, b"other", b"third"], b"wrong byt"
    stops = cases = 0
    for first, second, nth, width, power, reach, hold, wrong_crc in itertools.product(
            (None, *POINTS), (None, "write", "after-commit"), range(3), (None, 1, 2), (None, ()), (0, 1, None), (0, 1), (0, 1)):
        crcs = [crc32c(wrong), *map(crc32c, chunks[1:])] if wrong_crc else None
        r = Real(chunks, crcs=crcs, e_crc=width, e_sha=width, reach=reach, hold=bool(hold), interval=1 if nth % 2 else 10**9)
        r.receive(("MANIFEST",))
        left = [(p, nth) for p in (first, second) if p]

        def fault(p):
            if left and p == left[0][0]:
                if left[0][1] == 0:
                    left.pop(0)
                    return True
                left[0] = (p, left[0][1] - 1)
            return False
        plain = r.restart
        r.fault, r.restart = fault, lambda: plain(power)
        r.damage = lambda i: [] if reach == 0 else [j for j in range(3) if reach is None or abs(i - j) <= reach]
        finish(r, lambda i: chunks[i] if i or r.rlist is not None else wrong if wrong_crc else bad)
        assert r.phase == ("HELD" if hold else "VERIFIED") and r.rlist == 0 and r.whole(r.bytes.disk)
        stops += (first is not None) + (second is not None) - len(left)
        cases += 1
    # Repair that still does not match ends the transfer. There is no second recovery.
    r = loaded(Receiver(1, None, None), "REPAIR", {0}, [-1])
    r.rlist, r.have, r.checked = 0, True, True
    r.receive(("DATA", 0, -1))
    r.work()
    r.phase = "VERIFY_REPAIR"
    r.work()
    assert (r.phase, r.reason) == ("FAILED", "INTEGRITY_INCONSISTENCY")
    return f"{cases:,} runs through {stops:,} stops always repair the fixture and never accept it"


# --- Nothing waits for ever ---------------------------------------------------------------------------------------------
def starvation():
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
    for pull in range(1, 2 * n):
        _, i, _ = s.pull()
        if i == window:
            break
        s.receive(("REQUEST", "chunk", (i,)))
        s.receive(("REQUEST", "chunk", (window,)))
    else:
        raise AssertionError("the last chunk is never served")

    # Every item of every class is asked for again before every pull. Each one is still served, again and again.
    s = Sender(60, 7, 3, gen_steps=1)
    served = {}
    for _ in range(4000):
        s.receive(("REQUEST_RECOVERY",))
        s.bits["manifest"][0] = 1
        for target, count in (("chunk", 60), ("crc", 9), ("sha", 20)):
            s.receive(("REQUEST", target, range(count)))
        s.work()
        m = s.pull()
        key = m[:2] if m[0] == "DATA" else m[:3] if m[0] == "PAGE" else m[:1]
        served[key] = served.get(key, 0) + 1
    assert len(served) == 60 + 9 + 20 + 2 and min(served.values()) >= 2
    fleet = [Sender(1, None, None) for _ in range(6)]  # one engine, several transfers: they take turns
    for t in fleet:
        t.bits["manifest"][0] = 1
        t.receive(("REQUEST", "chunk", (0,)))
    assert [k % 6 for k in range(60) if fleet[k % 6].pull()] == list(range(6)) * 2
    s.restart()
    assert s.pull() is None, "nothing pending survives a restart; receivers ask again"
    return f"the earlier rule refused chunk 7,864 on all {refused:,} tries; now served, like all {len(served)} items asked for without end"


# --- Pages stay until the download ends --------------------------------------------------------------------------------
class PageStore:
    """One possible layout: a slot per page with the page index, the leaf digest and the entries."""

    def __init__(self, n, budget):
        _, self.width, self.count = page_layout(1, n, budget)
        self.n, self.size = n, 40 + 4 * self.width
        self.raw = bytearray(self.size * self.count)

    def entries(self, p):
        return 4 * min(self.width, self.n - p * self.width)

    def put(self, p, entries):
        slot = p.to_bytes(8, "big") + leaf(1, entries) + entries
        self.raw[p * self.size:p * self.size + len(slot)] = slot

    def get(self, p):
        slot = self.raw[p * self.size:p * self.size + 40 + self.entries(p)]
        entries = bytes(slot[40:])
        return entries if slot[:8] == p.to_bytes(8, "big") and slot[8:40] == leaf(1, entries) else None


def pages():
    n, budget = 500, 1024
    store = PageStore(n, budget)
    lists = [bytes(random.Random(p).randbytes(store.entries(p))) for p in range(store.count)]
    assert store.count == 3 and [store.get(p) for p in range(3)] == [None] * 3, "an empty slot is not a page"
    for p in range(3):
        store.put(p, lists[p])
    assert [store.get(p) for p in range(3)] == lists
    flips = 0
    for at in range(0, store.size * 2 + 40 + store.entries(2)):
        store.raw[at] ^= 1 << at % 8
        p = at // store.size
        assert store.get(p) is None and all(store.get(q) == lists[q] for q in range(3) if q != p)
        store.raw[at] ^= 1 << at % 8
        flips += 1
    store.raw[:store.size] = store.raw[store.size:2 * store.size]
    assert store.get(0) is None, "a page in the wrong place is not used"

    # Earlier rules: one place that the current selection claims, or a page that stays until it was useful.
    held, discarded = 0, 0
    for _ in range(100):
        wanted, held = held, 1 - held
        discarded += wanted != held
    assert discarded == 100
    # Now an application that jumps after every request keeps every answer (B = 1,024, N = 246, two pages).
    r = Receiver(246, 237, None, interval=16)
    r.receive(("MANIFEST",))
    rng, sent = random.Random(1), 0
    while r.phase == "RECEIVING" and r.missing():
        r.select({rng.choice(sorted(r.missing()))})
        asked = r.retry(rng)
        assert all(m[2] <= r.selected for m in asked if m[1] == "chunk"), "only selected chunks are requested"
        r.select({rng.choice(sorted(r.missing()))})  # it jumps before the answer arrives
        for m in asked:
            for i in m[2]:
                r.receive(("PAGE", "crc", i, True) if m[1] == "crc" else ("DATA", i, i))
                sent += m[1] == "chunk"
    assert sent == 246 and len(r.cache) == 2
    # A stale page does not block the wanted one; both stay.
    r = Receiver(64, 8, None)
    r.receive(("MANIFEST",))
    r.select(range(56, 64))
    for p in (0, 7):
        r.receive(("PAGE", "crc", p, True))
    assert r.retry(window=64) == [("REQUEST", "chunk", set(range(56, 64)))]
    r.receive(("DATA", 0, 0))
    assert r.status() == (1, 0), "late DATA for a missing chunk counts whenever its entry is there"
    r.receive(("DATA", 9, 9))
    assert r.status() == (1, 0) and r.writes == 1, "without its entry it is dropped, and nothing is written"
    r.receive(("DATA", 0, 0))
    assert r.writes == 1, "a duplicate is not written again"
    r.select(())
    assert r.retry() == [], "an empty selection requests nothing"
    # What is saved, what is not saved yet, and nothing at all while the transfer is closed.
    q = Receiver(4, None, None, interval=2, reach=0)
    q.receive(("MANIFEST",))
    q.receive(("DATA", 0, 0))
    assert q.status() == (0, 1) and q.retry(window=9) == [("REQUEST", "chunk", {1, 2, 3})], "not saved, and not requested"
    q.receive(("DATA", 1, 1))
    q.receive(("DATA", 2, 2))
    assert q.status() == (2, 1)
    q.restart()
    assert q.status() is None and q.retry() == []
    q.receive(("DATA", 3, 3))
    q.work()
    assert q.status() == (2, 0) and q.writes == 3, "input is ignored while closed; the unsaved chunk is missing again"
    # A page that was damaged in the store is fetched again.
    r.select(None)
    r.cache[0] = False
    assert ("REQUEST", "crc", {0}) in [(*m[:2], {min(m[2])}) for m in r.retry(random.Random(3))]
    assert finish(r)[0] == 63 and r.phase == "VERIFIED"

    # Recovery goes through the SHA-256 pages in order, also when no chunk is missing and pages are lost.
    r = loaded(Receiver(6, None, 2), "REPAIR", set(range(6)))
    r.rlist, asked = 0, []
    while r.phase == "REPAIR":
        for m in r.retry():
            assert m == ("REQUEST", "sha", {r.page})
            asked.append(r.page)
            assert r.retry() == [m], "asked again until it arrives"
            r.receive(("PAGE", "sha", (r.page + 1) % 3, True))   # another page is not taken
            assert not r.have
            r.receive(("PAGE", "sha", r.page, True))
        while r.phase == "REPAIR" and r.work():
            pass
    assert asked == [0, 1, 2] and r.phase == "VERIFY_REPAIR" and not r.writes
    r.restart()
    r.work()
    assert (r.phase, r.page, r.have) == ("REPAIR", 0, False), "a restart checks the pages again from the start"
    return f"{flips:,} flipped bits all noticed; 246 of 246 answers kept while jumping (first rule: 0 of 100)"


# --- Known keys are classified before admission limits ----------------------------------------------------------------
def known_keys():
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
                "closed or paused for I/O": ("drop", "drop"),
                "held": ("no effect", "no effect"),
                "verified": ("send COMPLETE", "no effect"),
                "failed or abandoned": ("drop", "drop"),
                "unreadable, or disposed": ("drop", "drop"),
                "sending": ("report a role collision", "report a role collision")}[role][not same]

    roles = ("pending", "active", "paused for resources", "closed or paused for I/O", "held", "verified",
             "failed or abandoned", "unreadable, or disposed", "sending")
    first, other = manifest(4096), manifest(8192)
    assert len(first) == len(other) == 112
    assert classify(other, 4096, "active", first, earlier=True) == "drop", "the earlier order hides the conflict"
    assert classify(other, 4096, "active", first) == "fail with MANIFEST_CONFLICT"
    assert classify(other, 4096, None, None) == "drop" and classify(other, 8192, None, None) == "new offer"
    for role in roles:
        assert [classify(f, 4096, role, first) for f in (first, other)] \
            == [classify(f, 8192, role, first) for f in (first, other)], "the declared budget does not matter for a known key"
        assert classify(other, 111, role, first) == "drop", "the actual frame limit always applies"
    assert classify(first, 4096, "held", first) != classify(first, 4096, "verified", first)
    return f"the earlier order dropped a conflicting 112-octet offer; {len(roles)} roles classified the same at both limits"


# --- Accepting a recovery list ------------------------------------------------------------------------------------------
def recovery_list():
    cases = 0
    for phase, ident, tag_ok, closed in itertools.product(
            ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR", "HELD", "VERIFIED", "CONFIRMED",
             "FAILED", "ABANDONED"), (0, 1), (True, False), (False, True)):  # A = 0 is accepted first; B = 1 differs
        r = loaded(Receiver(2, None, 1), phase, {0, 1})
        r.closed = closed
        if phase in ("REPAIR", "VERIFY_REPAIR"):
            r.rlist, r.page = 0, 1
        before = r.phase, r.saved, r.rlist, r.page
        r.receive(("RECOVERY_MANIFEST", ident, tag_ok))
        after = r.phase, r.saved, r.rlist, r.page
        if phase == "WAIT_RECOVERY" and tag_ok and not closed:
            assert after == ("REPAIR", {0, 1}, ident, 0)
        elif phase in ("REPAIR", "VERIFY_REPAIR") and ident == 1 and tag_ok and not closed:
            assert r.reason == "RECOVERY_CONFLICT"
        else:
            assert after == before, (phase, ident)
        cases += 1
    r = loaded(Receiver(2, None, 1), "WAIT_RECOVERY", {0, 1})
    r.receive(("RECOVERY_MANIFEST", 0, True))      # A
    r.restart(())
    r.work()
    assert (r.phase, r.rlist) == ("REPAIR", 0), "the accepted list survives a restart"
    r.receive(("RECOVERY_MANIFEST", 1, False))     # B with a bad tag
    assert r.phase == "REPAIR"
    r.receive(("RECOVERY_MANIFEST", 1, True))      # B
    assert (r.phase, r.reason) == ("FAILED", "RECOVERY_CONFLICT")

    for first in (("REQUEST_RECOVERY",), ("REQUEST", "sha", (0,))):  # also a restarted sender that sees only a page request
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
    assert s.pull() is None, "nothing is sent before the pass has succeeded"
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
    for when in ("before", "after"):
        s = Sender(8, None, 2, gen_steps=1)
        if when == "before":
            s.source[3] = -4                       # the same CRC-32C, other bytes
        s.receive(("REQUEST", "sha", (0, 1)))
        s.work()
        if when == "after":
            assert s.pull()[:3] == ("PAGE", "sha", 0)
            s.source[3] = -4
        assert s.pull() is None and s.phase == "SOURCE_CHANGED", "a changed source is never sent as a recovery page"
    return f"{cases} cases, and the sequence A, restart, bad B, B; one pass per incarnation"


# --- Recovery pages calculated from the source ---------------------------------------------------------------------------
class SourceChanged(Exception):
    pass


class Regenerator:
    """Section 6.1: one checked pass keeps the tree above blocks of 2^h pages. A page is served only from a block that
    was read again and matches. The block in hand answers repeated requests without another read."""

    def __init__(self, source, digest, width, h):
        self.source, self.width, self.h, self.reads = source, width, h, 0
        self.pages = -(-len(source) // width)
        whole, kept = hashlib.sha256(), []
        for k in range(-(-self.pages >> h)):
            kept.append(root(self.block(k, whole)[0]))
        if whole.digest() != digest:
            raise SourceChanged("whole object")
        self.kept, self.root, self.hand = kept, root(kept), (None, None, None)

    def block(self, k, whole=None):
        leaves, lists = [], []
        for p in range(k << self.h, min(self.pages, (k + 1) << self.h)):
            entries = b""
            for i in range(p * self.width, min(len(self.source), (p + 1) * self.width)):
                octets = self.source[i]     # read once, then used for both digests
                self.reads += 1
                if whole:
                    whole.update(octets)
                entries += hashlib.sha256(octets).digest()
            leaves.append(leaf(2, entries))
            lists.append(entries)
        return leaves, lists

    def serve(self, p):
        k = p >> self.h
        if self.hand[0] != k:
            leaves, lists = self.block(k)
            if root(leaves) != self.kept[k]:
                raise SourceChanged(f"page {p}")
            self.hand = k, leaves, lists
        _, leaves, lists = self.hand
        at = p - (k << self.h)
        return lists[at], proof(at, leaves) + proof(k, self.kept)


def source():
    good, bad = collision_pair()
    shapes = 0
    for n, width in itertools.product((1, 2, 7, 31, 32, 33, 57), (1, 2, 5)):
        chunks = [bytes([i]) * 3 for i in range(n)]
        digest = hashlib.sha256(b"".join(chunks)).digest()
        leaves = [leaf(2, b"".join(hashlib.sha256(c).digest() for c in chunks[a:a + width])) for a in range(0, n, width)]
        for h in range(7):
            g = Regenerator(list(chunks), digest, width, h)
            assert g.root == root(leaves), "the same root however much of the tree is kept"
            for p in range(g.pages):
                entries, path = g.serve(p)
                assert path == proof(p, leaves) and fold(p, g.pages, leaf(2, entries), path) == g.root
                g.serve(p)                   # a repeated request is answered from the block in hand
            assert g.reads == 2 * n, "in order, all pages together cost one more read of the source"
            shapes += 1

    # A changed source never gives a second list, whenever it changes, even with the same length and CRC-32C.
    caught = 0
    for h, at, when in itertools.product((0, 1, 2, 5), range(6), ("before", "after", "restart")):
        chunks = [good if i == at else bytes([i]) * 9 for i in range(6)]
        digest, live = hashlib.sha256(b"".join(chunks)).digest(), list(chunks)
        try:
            if when == "before":
                live[at] = bad
            g = Regenerator(live, digest, 2, h)
            first = g.root
            if when == "after":
                live[at] = bad
                for p in range(g.pages):
                    entries, path = g.serve(p)
                    assert fold(p, g.pages, leaf(2, entries), path) == first
            if when == "restart":
                assert Regenerator(live, digest, 2, h).root == first, "an unchanged source gives the same list"
                live[at] = bad
                Regenerator(live, digest, 2, h)
        except SourceChanged:
            caught += 1
        else:
            raise AssertionError((h, at, when))
    # A list recalculated without comparing it would be a second list for the same transfer.
    changed = [leaf(2, hashlib.sha256(c).digest()) for c in (bad, b"other")]
    assert root(changed) != root([leaf(2, hashlib.sha256(c).digest()) for c in (good, b"other")])
    return f"{shapes} shapes give the proofs of the full tree; {caught} of {caught} source changes stopped before anything was sent"


# --- COMPLETE and the application's confirmation --------------------------------------------------------------------------
def confirmation():
    """Every order of the application's rename, flush, record and confirm with stops, lost messages and giving up.
    engine: HELD, VERIFIED, CONFIRMED, ABANDONED or LOST. place, durable: where the file is seen, and after a power loss."""
    def explore(kept=True, waits=True, memory=False):
        """kept: the engine's records are durable. memory: the received object disappears with the process."""
        first = ("HELD" if waits else "VERIFIED", "private", "private", False, "OFFERED", False, False)
        todo, known, back = [first], {first}, {}
        while todo:
            s = todo.pop()
            engine, place, durable, recorded, sender, complete, ack = s
            if sender == "DONE":  # its source may be gone
                assert recorded and durable == "final", "the sender finished before the object was held durably"
            out = []

            def go(**change):
                new = dict(engine=engine, place=place, durable=durable, recorded=recorded, sender=sender,
                           complete=complete, ack=ack)
                new.update(change)
                out.append(tuple(new.values()))
            # The application. After a restart it looks at its own files and records and simply goes on.
            if place == "private":
                go(place="final")             # rename, or copy
            elif durable != "final" and place == "final":
                go(durable="final")           # flush
            elif durable == "final" and not recorded:
                go(recorded=True)
            if recorded and engine == "HELD":
                go(engine="VERIFIED")         # confirm; repeating it changes nothing
            if engine == "HELD":
                go(engine="ABANDONED")
            # The engine and the network.
            if engine == "VERIFIED":
                go(complete=True)
            if complete:
                go(complete=False)
                go(complete=False, sender="DONE", ack=True)
            if ack:
                go(ack=False)
                if engine == "VERIFIED":
                    go(ack=False, engine="CONFIRMED")
            # Stops.
            after = engine if kept else "LOST"
            gone = "none" if memory else None
            go(engine=after, place=gone if memory and place == "private" else place,
               durable=gone if memory and durable == "private" else durable)
            go(engine=after, place=gone if memory and durable == "private" else durable,
               durable=gone if memory and durable == "private" else durable)
            for t in out:
                back.setdefault(t, set()).add(s)
                if t not in known:
                    known.add(t)
                    todo.append(t)
        ends = {s for s in known if s[0] in ("CONFIRMED", "ABANDONED")}
        good, todo = set(ends), list(ends)
        while todo:
            for s in back.get(todo.pop(), ()):
                if s not in good:
                    good.add(s)
                    todo.append(s)
        return known, known - good
    held, stuck = explore()
    assert not stuck, "every state can end"
    memory, stuck = explore(memory=True)
    assert not stuck
    volatile, stuck = explore(kept=False)
    assert stuck and all(s[0] == "LOST" for s in stuck), "an engine without durable records cannot repeat a lost COMPLETE"
    try:
        explore(waits=False)
        raise SystemExit("COMPLETE without waiting was expected to be too early for an application that moves the file")
    except AssertionError:
        pass
    # In the lifecycle model: nothing is sent while the object is held, confirming twice is harmless, and late is late.
    r = loaded(Receiver(2, None, None, hold=True), "VERIFY_NORMAL", {0, 1})
    r.work()
    assert r.phase == "HELD" and r.retry() == []
    r.restart(())
    r.work()
    r.receive(("MANIFEST",))
    assert r.phase == "HELD" and r.retry() == [], "still held after a restart and a repeated offer"
    assert r.confirm() and r.confirm() and r.retry() == [("COMPLETE",)]
    r = loaded(Receiver(1, None, None, hold=True), "ABANDONED", {0})
    assert not r.confirm() and r.phase == "ABANDONED"
    return f"{len(held)} states with durable records, {len(memory)} with a memory store, {len(volatile)} with volatile records: no early COMPLETE"


# --- The lifecycle record decides, and nothing older ever does ------------------------------------------------------------
def decisions():
    """Every order of commits, unclear commits, stops, power losses and damage for a receiver's decisions.
    disk, seen: the record after a power loss, and as readers see it. sure: the engine knows that its state is durable.
    acted: the last decision that had an effect outside, such as a request under list A or a COMPLETE."""
    after = {"WAIT_RECOVERY": ("REPAIR A", "ABANDONED"), "REPAIR A": ("VERIFIED", "ABANDONED"), "VERIFIED": (),
             "ABANDONED": (), "unreadable": ("disposed",), "disposed": ()}

    def follows(new, old):
        return new == old or any(follows(new, x) for x in after[old]) or new in ("unreadable", "disposed")

    def explore(confirm_first=True, older=False):
        first = ("WAIT_RECOVERY", "WAIT_RECOVERY", None, False, "WAIT_RECOVERY")
        todo, known = [first], {first}
        while todo:
            disk, seen, engine, sure, acted = todo.pop()
            assert follows(engine or acted, acted), f"{engine} after acting on {acted}"
            out = [(disk, seen, None, False, acted), (disk, disk, None, False, acted), ("unreadable",) * 2 + (None, False, acted)]
            if engine is None:                                      # load
                out.append((disk, seen, seen, not confirm_first, acted))
                if older and seen == "unreadable":
                    out.append((disk, seen, "WAIT_RECOVERY", False, acted))
            else:
                # The state that was read is committed again, or a new decision is committed.
                for new in (engine, *(after[engine] if sure or engine == "unreadable" else ())):
                    if engine == new == "unreadable":
                        continue                                    # closed: nothing is written, sent or accepted
                    out.append((new, new, new, True, acted))
                    out += [(a, b, None, False, acted) for a in (disk, new) for b in (seen, new)]  # unclear: close, read again
                if sure and engine != "unreadable":
                    out.append((disk, seen, engine, sure, engine))
            for t in out:
                if t not in known:
                    known.add(t)
                    todo.append(t)
        return len(known)
    count = explore()
    for broken in ({"confirm_first": False}, {"older": True}):
        try:
            explore(**broken)
        except AssertionError:
            continue
        raise SystemExit(f"not noticed: {broken}")
    return f"{count} states: no decision that had an effect is ever undone; acting on a record before it is known to be durable can undo one"


# --- One engine counts everything it owns before it takes more -------------------------------------------------------------
class Closed(Exception):
    pass


class Ledger:
    """store: key -> record. A record has the metadata it occupies, its payload reservation, and a readable state or None."""

    def __init__(self, limits, store):
        self.limits, self.store, self.held, self.ready = limits, store, None, False

    def open(self, stop_after=None):
        """Reads every record. Interrupted or failed, it starts again from nothing."""
        held = {}
        if self.store.get("unlistable"):
            raise Closed("the keys cannot be listed, so nothing is known about what must not be accepted again")
        for count, (key, record) in enumerate(sorted(self.store["records"].items())):
            if count == stop_after:
                raise Closed("interrupted")
            active = record["state"] in ("active", None)
            held[key] = {"metadata": record["metadata"], "payload": record["payload"] if active else 0}
        self.held, self.ready = held, True

    def used(self, k):
        return sum(h[k] for h in self.held.values())

    def offer(self, key, payload, metadata):
        if not self.ready:
            raise Closed("open() has not finished")
        if key in self.store["records"]:
            return "known"
        if self.used("payload") + payload > self.limits["payload"] or self.used("metadata") + metadata > self.limits["metadata"]:
            return "refused"
        self.store["records"][key] = {"state": "active", "payload": payload, "metadata": metadata}
        self.held[key] = {"payload": payload, "metadata": metadata}
        return "accepted"

    def dispose(self, key):
        """The application's decision about an unreadable record. The key stays known, so it is not accepted again."""
        assert self.store["records"][key]["state"] is None
        self.store["records"][key] = {"state": "terminal", "payload": 0, "metadata": 1}
        self.held[key] = {"payload": 0, "metadata": 1}

    def purge(self, key):
        """Draft 2's rule: only a terminal record, only when the application asks. It ends recognition."""
        if self.store["records"][key]["state"] != "terminal":
            return False
        del self.store["records"][key], self.held[key]
        return True


def budgets():
    limits = {"payload": 100, "metadata": 20}

    def store():
        return {"records": {"a": {"state": "active", "payload": 60, "metadata": 5},
                            "b": {"state": "active", "payload": 50, "metadata": 5},
                            "broken": {"state": None, "payload": 20, "metadata": 4},
                            "done": {"state": "terminal", "payload": 70, "metadata": 1}}}
    for stop in range(4):
        e = Ledger(limits, store())
        try:
            e.open(stop_after=stop)
            raise AssertionError
        except Closed:
            pass
        try:
            e.offer("new", 1, 1)
            raise AssertionError("accepted before everything was counted")
        except Closed:
            e.open()
    assert e.used("payload") == 130 > limits["payload"] and e.used("metadata") == 15, "charged although it is over the limit"
    assert e.offer("new", 1, 1) == "refused"
    assert e.offer("broken", 1, 1) == "known" and not e.purge("broken"), "an unreadable transfer is never taken for a new one"
    e.dispose("broken")
    assert e.used("payload") == 110 and e.offer("broken", 1, 1) == "known"
    e = Ledger(limits, e.store)
    e.open()
    assert e.offer("broken", 1, 1) == "known", "also after the next start"
    assert not e.purge("a") and e.purge("broken") and e.offer("broken", 1, 1) == "refused", "Draft 2's purge, and still no room"
    try:
        Ledger(limits, {"unlistable": True, "records": {}}).open()
        raise AssertionError
    except Closed:
        pass
    for order in itertools.permutations("xy"):  # two acceptances against the last of a budget
        e = Ledger(limits, {"records": {}})
        e.open()
        assert [e.offer(k, 60, 1) for k in order] == ["accepted", "refused"]
    # The real figures: nothing is reserved for a recovery list, and very small messages stay possible.
    s = plan(100 * GiB, 984, 1024, "sender")
    assert s["recovery"] < 2 * 2**20 and s["metadata"] < 6 * 10**8
    assert plan(2**20, 1, 65536, "sender")["recovery"] < 2**20, "1 MiB of one-octet chunks had a list of 32 MiB"
    return "open() counts everything first; unreadable transfers stay charged and known until the application decides"


TESTS = {"collision": collision, "starvation": starvation, "pages": pages, "known_keys": known_keys,
         "recovery_list": recovery_list, "source": source, "confirmation": confirmation, "decisions": decisions, "budgets": budgets}

if __name__ == "__main__":
    for name in sys.argv[1:] or TESTS:
        print(f"check_rules {name}: ok, {TESTS[name]()}", flush=True)
