#!/usr/bin/env python3
"""Abstract lifecycle model for the PROPOSED V1 Draft 3 (docs/proposals/v1-draft-3/PROTOCOL.md section 6).

Not a TACR implementation: chunks and list entries are integers, messages are tuples, and there is no codec,
hashing or real storage. It runs the proposed state rules under loss, duplication, reordering, corruption, process
death, power loss, failed flushes that drop writes but leave them visible, writes that damage other chunks,
interrupted restores, damaged sender recovery lists and applications that change their selection.
A sealed object (PUBLISHING and later) is never written: every write asserts it.
check_rules.py reuses these classes for directed traces.

Model values: chunk i's correct bytes are the integer i. The value -i-1 is wrong bytes with the same CRC-32C
(passes the CRC list, fails SHA-256). None is unwritten storage; anything else fails both lists.
Usage: check_lifecycle.py [runs] [first-seed]
"""
import random
import sys

CLASSES = ("manifest", "recovery", "crc", "sha", "data")
ACTIVE = ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR", "PUBLISHING")
WRITING = ("RECEIVING", "REPAIR")  # the only phases in which payload is written


class Crash(Exception):
    """The process stops here. Durable state stays as it was at this point."""


def pages(n, width):
    return 1 if width is None else (n + width - 1) // width


class Sender:
    """One pending bit per chunk and per page, so a delivered valid request is never refused (section 6.1)."""

    def __init__(self, n, e_crc, e_sha, gen_steps=2):
        self.n, self.width, self.gen_steps = n, {"crc": e_crc, "sha": e_sha}, gen_steps
        self.phase, self.passes = "OFFERED", 0
        self.restart()

    def restart(self):  # pending work and the recovery list may both be lost
        self.bits = {"manifest": bytearray(1), "recovery": bytearray(1), "data": bytearray(self.n),
                     **{k: bytearray(pages(self.n, self.width[k])) for k in ("crc", "sha")}}
        self.cursor = dict.fromkeys(CLASSES, 0)
        self.turn, self.ack = 0, False
        self.job, self.left, self.used = "none", 0, False  # none | running | paused | ready
        self.intact = True  # does the stored recovery list still match its committed tag and root?

    def receive(self, m):
        kind = m[0]
        if self.phase == "SENT_COMPLETE":
            self.ack |= kind == "COMPLETE"
        elif self.phase != "OFFERED":
            return
        elif kind == "REQUEST":
            target = "data" if m[1] == "chunk" else m[1]
            for i in m[2]:
                self.bits[target][i] = 1
            if target == "sha":
                self.generate()
        elif kind == "REQUEST_RECOVERY":
            self.bits["recovery"][0] = 1
            self.generate()
        elif kind == "COMPLETE":
            self.restart()  # discards pending output and any running job
            self.phase, self.ack = "SENT_COMPLETE", True

    def generate(self):
        """Both request types join one job. A wire message never restarts a paused or finished one."""
        if self.job == "none" and not self.used:
            self.job, self.left, self.used = "running", self.gen_steps, True
            self.passes += 1

    def work(self):
        if self.job == "running":
            self.left -= 1
            if self.left <= 0:
                self.job, self.intact = "ready", True  # the pass reproduces the committed tag and root

    def resume(self):  # application action after a retryable failure or a damaged stored list
        if self.job == "paused":
            self.job, self.left = "running", self.gen_steps
            self.passes += 1

    def eligible(self, c):
        if c not in ("recovery", "sha"):
            return True
        if self.job == "ready" and not self.intact:
            self.job = "paused"  # checked against the commitment before handoff; the pending bit stays
        return self.job == "ready"

    def pull(self):
        """Round-robin over classes, and a rotating cursor inside each class."""
        if self.phase == "SENT_COMPLETE":
            out, self.ack = (("ACK",) if self.ack else None), False
            return out
        if self.phase != "OFFERED":
            return None
        for step in range(len(CLASSES)):
            c = CLASSES[(self.turn + step) % len(CLASSES)]
            bits = self.bits[c]
            i = bits.find(1, self.cursor[c])
            i = bits.find(1) if i < 0 else i
            if i < 0 or not self.eligible(c):
                continue
            bits[i] = 0
            self.cursor[c], self.turn = i + 1, (self.turn + step + 1) % len(CLASSES)
            return {"manifest": ("MANIFEST",), "recovery": ("RECOVERY_MANIFEST", int(not self.intact), True),
                    "crc": ("PAGE", "crc", i, True), "sha": ("PAGE", "sha", i, True), "data": ("DATA", i, i)}[c]
        return None


class Bytes:
    """Payload bytes as readers see them (cache) and as a power loss would leave them (disk)."""

    def __init__(self, n):
        self.cache, self.disk, self.dirty = [None] * n, [None] * n, set()

    def write(self, i, value):
        self.cache[i] = value
        self.dirty.add(i)

    def flush(self, kept=None):
        """kept is None: success. Otherwise it fails: only `kept` reached the disk, the rest is dropped from the
        queue but stays visible, and the next flush will succeed without writing it."""
        for i in self.dirty if kept is None else self.dirty & set(kept):
            self.disk[i] = self.cache[i]
        self.dirty = set()
        return kept is None

    def power_loss(self, kept):
        self.flush(kept)
        self.cache = list(self.disk)

    def evict(self, i):
        if i not in self.dirty:
            self.cache[i] = self.disk[i]


class Receiver:
    """evidence: the adapter durably reports which chunks a failed or interrupted write may have changed.
    quiet: a stop while no payload write or flush is outstanding damages nothing. durable_reads: the adapter can read what is really on stable storage.
    chunk, tail: octets in a full and in the last chunk. limit: most octets requested and still owed."""

    def __init__(self, n, e_crc, e_sha, cache=1, durable_pages=False, evidence=False, durable_reads=False, limit=None,
                 quiet=False, chunk=1, tail=None):
        self.n, self.width, self.slots = n, {"crc": e_crc, "sha": e_sha}, cache
        self.durable_pages, self.evidence, self.durable_reads = durable_pages, evidence, durable_reads
        self.quiet, self.chunk, self.tail = quiet, chunk, chunk if tail is None else tail
        self.limit = max(1, n) * chunk if limit is None else limit
        if n and self.limit < max(map(self.size, (0, n - 1))):
            raise ValueError("the outstanding limit is smaller than one chunk")
        # Durable record: phase, V, U, K and the accepted recovery list. Changed only by commit().
        self.phase, self.valid, self.uncertain, self.checked, self.rlist = None, set(), set(), set(), None
        self.bytes = Bytes(n)
        self.damage = set()      # durable damage evidence, kept until a restore commits
        self.exposed = False     # the object is visible under its final name, or was offered to the application
        self.handed = False      # the application confirmed its own durable copy
        # Volatile
        self.held = {}           # (kind, page) -> True once it has been productive in this tenure
        self.asked = {}          # (kind, page) -> chunks requested from it and not yet received
        self.selected = None     # the application's selection; None means every chunk
        self.restoring = False
        self.waiting = False     # restoring cannot go on without the application
        self.writes = 0
        self.reason, self.recoveries, self.restores = None, 0, 0
        self.fault = lambda point: False   # test hook: True means the process dies at this point
        self.flush_fault = lambda: None    # test hook: a set means the flush fails and only those chunks are kept

    # --- helpers
    def at(self, point):
        if self.fault(point):
            raise Crash(point)

    def commit(self, **changes):
        self.at("before-commit")
        for k, v in changes.items():
            setattr(self, k, v)
        if self.phase in ("FAILED", "ABANDONED"):
            self.held.clear()
        self.at("after-commit")

    def size(self, i):
        return self.tail if i == self.n - 1 else self.chunk

    def kind(self):
        """The governing list: SHA-256 from the moment a recovery list is accepted, whatever the phase."""
        return "crc" if self.rlist is None else "sha"

    def page_of(self, kind, i):
        return 0 if self.width[kind] is None else i // self.width[kind]

    def span(self, kind, p):
        w = self.width[kind] or self.n
        return range(p * w, min(self.n, (p + 1) * w))

    def all_pages(self, kind):
        return range(pages(self.n, self.width[kind]))

    def has(self, kind, i):
        return self.width[kind] is None or (kind, self.page_of(kind, i)) in self.held

    def ready(self, kind, i):
        """In REPAIR a page is checked before chunks are requested or accepted against it."""
        return kind == "crc" or self.page_of("sha", i) in self.checked

    def passes(self, kind, i, value):
        return value == i or (kind == "crc" and value == -i - 1)

    def whole(self, values):
        return values == list(range(self.n))

    def wants(self, i):
        return i not in self.valid and (self.selected is None or i in self.selected)

    def needed(self, kind, p):
        """Selected or obligatory work under the governing list."""
        return kind == self.kind() and ((kind == "sha" and p not in self.checked) or any(map(self.wants, self.span(kind, p))))

    def droppable(self, key):
        """No selected work, and nothing requested from it that is still unanswered in an unproductive tenure."""
        return not self.needed(*key) and (key[0] != self.kind() or self.held[key] or not self.open(key))

    def open(self, key):
        return self.asked.get(key, set()) - self.valid

    def status(self):
        """(validated, uncertain), or None while restoring: unproven progress is never reported as validated."""
        return None if self.restoring else (len(self.valid), len(self.uncertain))

    # --- payload storage
    def read(self, i):
        b = self.bytes
        return b.disk[i] if self.durable_reads and i not in b.dirty else b.cache[i]

    def write(self, i, value):
        assert i not in self.valid, "a validated chunk was overwritten"
        assert self.phase in WRITING and not self.restoring, "wrote into a sealed object or during a restore"
        self.at("before-write")
        self.writes += 1
        self.bytes.write(i, value)
        self.at("write")

    def flush(self):
        return self.bytes.flush(self.flush_fault())

    def complete_phase(self):
        """Holes, uncertain chunks or unchecked pages never reach verification (section 6.3 step 5)."""
        if self.phase == "RECEIVING" and len(self.valid) == self.n:
            self.commit(phase="VERIFY_NORMAL")
        elif self.phase == "REPAIR" and len(self.valid) == self.n and self.checked >= set(self.all_pages("sha")):
            self.commit(phase="VERIFY_REPAIR")
        else:
            return False
        return True

    # --- restore (section 6.4)
    def stop(self, damaged=()):
        """Unclean stop, failed write or failed flush. damaged: chunk, or (chunk, new bytes, visible to readers)."""
        if self.phase not in ACTIVE:
            return
        for d in damaged:
            i, value, visible = d if isinstance(d, tuple) else (d, -d - 1000, True)
            self.bytes.disk[i] = value
            if visible:
                self.bytes.cache[i] = value
            self.damage.add(i)
        self.restoring = True

    def restart(self, damaged=(), power=None):
        """power is None: only the process died. Otherwise power was lost and only these queued writes survived."""
        if power is not None:
            self.bytes.power_loss(power)
        if not self.durable_pages:
            self.held.clear()
        self.held, self.asked = dict.fromkeys(self.held, False), {}
        self.stop(damaged)

    def restore(self):
        """Writes no payload. A sealed object is only ever read (section 6.4)."""
        if not self.flush():
            return  # stable storage not reached: stay closed and try again
        if self.evidence:
            doubt = self.valid & self.damage
        elif self.quiet and self.phase not in WRITING:
            doubt = set()  # no payload write was outstanding
        else:
            doubt = set(self.valid)
        self.at("restore")
        phase = self.phase
        if phase == "PUBLISHING" and doubt:
            if not self.durable_reads:
                self.waiting = True  # pause: only the application can confirm its copy, or abandon
                return
            if not self.whole([self.read(i) for i in range(self.n)]):
                self.commit(phase="FAILED", reason="STORAGE_LOST", restoring=False)
                return
            doubt = set()
        elif doubt and phase.startswith("VERIFY"):
            phase = "RECEIVING" if self.rlist is None else "REPAIR"
        self.commit(valid=self.valid - doubt, uncertain=self.uncertain | doubt, phase=phase, damage=set(), restoring=False)
        self.restores += 1

    def confirm(self):
        """The application holds its own durable copy that matches the whole-object SHA-256."""
        if self.phase == "PUBLISHING" and self.exposed:
            self.handed = True
            self.commit(phase="VERIFIED", restoring=False, waiting=False)

    def abandon(self):
        if self.phase in ACTIVE:
            self.commit(phase="ABANDONED", restoring=False, waiting=False)

    def settle(self, i):
        """Recheck an uncertain chunk against the governing list. Good bytes count as if they had just arrived."""
        value, key = self.read(i), (self.kind(), self.page_of(self.kind(), i))
        valid = self.valid
        if self.passes(self.kind(), i, value):
            if not self.durable_reads:
                self.write(i, value)
                if not self.flush():
                    self.stop()
                    return
            valid = valid | {i}
        self.commit(valid=valid, uncertain=self.uncertain - {i})
        self.asked.get(key, set()).discard(i)
        if key in self.held:
            self.held[key] = True

    # --- local work: resumes by itself, needs no message
    def work(self):
        if self.restoring:
            self.restore()
            return not self.waiting
        elif self.phase in ("VERIFY_NORMAL", "VERIFY_REPAIR"):
            if self.whole([self.read(i) for i in range(self.n)]):
                self.commit(phase="PUBLISHING")
            elif self.phase == "VERIFY_NORMAL":
                self.commit(phase="WAIT_RECOVERY")
            else:
                self.commit(phase="FAILED", reason="INTEGRITY_INCONSISTENCY")
        elif self.phase == "PUBLISHING":  # names, flushes and hand-over are modelled in check_storage.py
            if not self.exposed:
                self.exposed = True
                self.at("publish")
            else:
                self.commit(phase="VERIFIED")
        elif self.phase in WRITING:
            for i in sorted(self.uncertain):
                if self.has(self.kind(), i):
                    self.settle(i)
                    return True
            for p in self.all_pages("sha") if self.phase == "REPAIR" else ():
                if p not in self.checked and (self.width["sha"] is None or ("sha", p) in self.held):
                    bad = {i for i in self.span("sha", p) if i in self.valid and not self.passes("sha", i, self.read(i))}
                    self.at("check")
                    self.commit(valid=self.valid - bad, checked=self.checked | {p})
                    if ("sha", p) in self.held:
                        self.held[("sha", p)] = True
                    return True
            return self.complete_phase()
        else:
            return False
        return True

    # --- input
    def receive(self, m):
        if self.restoring:
            return
        kind = m[0]
        if kind == "MANIFEST" and self.phase is None:
            self.commit(phase="RECEIVING")
            self.complete_phase()
        elif kind == "PAGE":
            self.page(*m[1:])
        elif kind == "RECOVERY_MANIFEST":
            _, ident, usable = m  # usable: exact shape and length, then a valid tag
            if not usable:
                return
            if self.phase == "WAIT_RECOVERY":
                self.commit(phase="REPAIR", rlist=ident, checked=set())
                self.held.clear()
                self.asked.clear()
                self.recoveries += 1
            elif self.phase in ("REPAIR", "VERIFY_REPAIR") and ident != self.rlist:
                self.commit(phase="FAILED", reason="RECOVERY_CONFLICT")
        elif kind == "DATA" and self.phase in ("RECEIVING", "REPAIR"):
            self.data(*m[1:])
        elif kind == "ACK" and self.phase == "VERIFIED":
            self.commit(phase="CONFIRMED")

    def page(self, kind, p, genuine):
        """Only a page with selected or obligatory work may enter, and only into a free or droppable slot."""
        if self.phase not in ("RECEIVING", "REPAIR") or kind != self.kind() or self.width[kind] is None:
            return
        if not genuine or (kind, p) in self.held or not self.needed(kind, p):
            return
        if len(self.held) >= self.slots:
            spare = [k for k in self.held if self.droppable(k)]
            if not spare:
                return
            self.drop(spare[0])
        self.held[(kind, p)] = False

    def drop(self, key):
        del self.held[key]
        self.asked.pop(key, None)

    def data(self, i, value):
        kind = self.kind()
        if i in self.valid or not self.has(kind, i) or not self.passes(kind, i, value):
            return
        if not self.ready(kind, i):
            return
        self.write(i, value)
        if not self.flush():
            self.stop()  # nothing this flush covered is trusted; the chunk is requested and written again
            return
        self.commit(valid=self.valid | {i}, uncertain=self.uncertain - {i})
        key = (kind, self.page_of(kind, i))
        self.asked.get(key, set()).discard(i)
        if key in self.held:
            self.held[key] = True
        self.complete_phase()

    # --- the application's choices (section 6.2)
    def select(self, chunks, supersede=False):
        """Change the selection. By default each held page that still owes an answer keeps ONE chunk outstanding, until
        that page has been productive. supersede=True gives those answers up and frees the pages at once."""
        self.selected = None if chunks is None else set(chunks)
        for key in list(self.asked):
            left = self.open(key)
            chosen = {i for i in left if self.wants(i)}
            if key not in self.held or self.needed(*key):
                self.asked[key] = chosen
            else:
                self.asked[key] = {min(left)} if left and not self.held[key] and not supersede else set()
        for key in [k for k in self.held if self.droppable(k)]:
            self.drop(key)

    def release(self, key):
        """The application may give up a page once it has been productive or has no selected work."""
        if key in self.held and (self.held[key] or self.droppable(key)):
            self.drop(key)
            return True
        return False

    # --- output
    def retry(self, rng=random, window=None):
        if self.restoring or self.phase is None:
            return []
        if self.phase == "WAIT_RECOVERY":
            return [("REQUEST_RECOVERY",)]
        if self.phase == "VERIFIED":
            return [("COMPLETE",)]
        if self.phase not in ("RECEIVING", "REPAIR"):
            return []
        kind, out = self.kind(), []
        if self.width[kind] is not None:
            wanted = [p for p in self.all_pages(kind) if (kind, p) not in self.held and self.needed(kind, p)]
            room = self.slots - sum(not self.droppable(k) for k in self.held)
            if rng.random() < 0.3:
                rng.shuffle(wanted)  # the application chooses the order
            if wanted and room > 0:
                out.append(("REQUEST", kind, frozenset(wanted[:room])))
        again = sorted(i for key in self.asked for i in self.open(key))
        fresh = [i for i in range(self.n) if self.wants(i) and i not in self.uncertain and self.has(kind, i)
                 and i not in again and self.ready(kind, i)]
        size = window or rng.choice((1, 3, 8, self.n))
        batch, room = [], self.limit
        for i in again + fresh[:size]:
            if self.size(i) <= room:
                batch.append(i)
                room -= self.size(i)
        for i in batch:
            self.asked.setdefault((kind, self.page_of(kind, i)), set()).add(i)
        if batch:
            out.append(("REQUEST", "chunk", frozenset(batch)))
        return out

    def check(self):
        """Honest progress: every reported bit describes bytes on stable storage that pass the governing list."""
        if self.phase in ("VERIFIED", "CONFIRMED"):
            assert self.handed or self.whole(self.bytes.disk), "verified with wrong bytes"
            if self.handed:
                return  # COMPLETE now rests on the application's copy, not on the engine's
        if self.restoring or self.phase is None or self.phase in ("FAILED", "ABANDONED"):
            return
        for i in self.valid:
            good = {k: self.passes(k, i, self.bytes.disk[i]) for k in ("crc", "sha")}
            if self.rlist is not None and self.page_of("sha", i) in self.checked:
                assert good["sha"], "checked page is wrong"
            else:
                assert good["crc"] or (good["sha"] and self.rlist is not None), "progress describes damaged bytes"
        assert not self.valid & self.uncertain, "uncertain bytes are counted as validated"
        assert len(self.held) <= self.slots and self.recoveries <= 1
        assert sum(self.size(i) for k in self.asked for i in self.open(k)) <= self.limit, "too much outstanding"


def run(seed):
    rng = random.Random(seed)
    n = rng.randrange(0, 40)
    widths = [rng.choice((None, 1, 2, 5, 9)) for _ in range(2)]
    s = Sender(n, *widths, gen_steps=rng.randrange(1, 6))
    chunk = rng.choice((1, 5))
    r = Receiver(n, *widths, cache=rng.choice((1, 1, 2, 4)), durable_pages=rng.random() < .5, evidence=rng.random() < .5,
                 durable_reads=rng.random() < .3, limit=rng.choice((chunk, 4 * chunk + 1, 16 * chunk, None)),
                 quiet=rng.random() < .5, chunk=chunk, tail=rng.randrange(1, chunk + 1))
    loss, dup, collide = rng.choice((0, .1, .4)), rng.choice((0, .2)), rng.choice((0, .05, .3))
    rate, wander, seek, calm_at = rng.choice((0, .002, .02)), rng.choice((0, .1, .5)), rng.choice((0, 0, .01, .05)), 3000
    net, seen, step, calm = [], set(), 0, False

    def neighbours():
        """Validated chunks that a failed write also changed: on disk, and perhaps not yet visible to readers."""
        if r.quiet and r.phase not in WRITING:
            return []  # the adapter promises this; no write is outstanding
        hit = rng.sample(sorted(r.valid), min(len(r.valid), rng.choice((0, 1, 1, 3))))
        return [(i, rng.choice((-i - 1, -i - 1000)), rng.random() < .5) for i in hit]

    def some(items):
        return {i for i in items if rng.random() < .5}

    def flush_fault():
        if calm or rng.random() >= rate:
            return None
        seen.add("failed-flush")
        return some(r.bytes.dirty)

    r.fault = lambda point: not calm and rng.random() < rate
    r.flush_fault = flush_fault
    for step in range(60000):
        calm = step >= calm_at
        if r.phase in ("CONFIRMED", "FAILED", "ABANDONED"):
            break
        was = r.phase
        try:
            if rng.random() < 0.5:
                r.work()
            was = was or ""
            assert was != "PUBLISHING" or r.phase in ("PUBLISHING", "VERIFIED", "FAILED"), "a sealed object was reopened"
            if was.startswith("VERIFY") and r.phase in WRITING:
                seen.add("returned-from-verify")
            if r.waiting:  # the application copies what it can read, checks it, and confirms or gives up
                seen.add("paused-sealed")
                if r.exposed and r.whole(r.bytes.cache) and rng.random() < .5:
                    seen.add("confirmed-by-application")
                    r.confirm()
                else:
                    r.abandon()
            for _ in range(2):
                if not net:
                    break
                side, m = net.pop(rng.randrange(len(net)))
                if not calm:
                    if rng.random() < dup:
                        net.append((side, m))
                    if rng.random() < loss:
                        continue
                    if m[0] == "DATA" and rng.random() < collide:
                        m = ("DATA", m[1], rng.choice((-m[1] - 1, -m[1] - 1000)))
                    if m[0] == "PAGE" and rng.random() < collide:
                        m = (*m[:3], False)
                if side == "r":
                    s.receive(m)
                    continue
                before = len(r.valid)
                r.receive(m)
                if m[0] == "DATA" and len(r.valid) > before and r.phase == "RECEIVING" and widths[0] and any(
                        r.needed("crc", p) and ("crc", p) not in r.held for p in r.all_pages("crc")):
                    seen.add("interleaved")  # a chunk was validated while another needed page was not held
        except Crash as crash:
            seen.add("crash-" + str(crash))
            power = some(r.bytes.dirty) if rng.random() < .5 else None
            seen.add("power-loss" if power is not None else "process-death")
            if power is not None:  # stored pages have no flush of their own, so a power loss may take them
                r.held = {k: False for k in some(r.held)}
            torn = neighbours() if str(crash) in ("write", "before-write") or rng.random() < .2 else ()
            r.restart(torn, power)
        if not calm:
            if rng.random() < rate / 4:
                s.restart()
            if rng.random() < rate / 4 and r.phase in ACTIVE:
                seen.add("failed-write")
                r.stop(neighbours())
            if n and rng.random() < rate:
                r.bytes.evict(rng.randrange(n))
            if s.job == "ready" and rng.random() < rate:
                seen.add("damaged-list")
                s.intact = False
        if s.job == "paused" and rng.random() < .1:
            s.resume()
        if r.held and rng.random() < wander:
            r.release(rng.choice(sorted(r.held)))
        if n and rng.random() < (seek / 4 if calm else seek):  # the application jumps to another part of the object
            seen.add("seek")
            a = rng.randrange(n)
            r.select(range(a, min(n, a + rng.choice((1, 4, 12)))), supersede=rng.random() < .3)
        if r.selected is not None and not r.selected - r.valid:
            r.select(None)  # what it wanted is finished, so it goes on with the rest
        if step % 12 == 0:
            if r.phase is None:
                s.bits["manifest"][0] = 1
            net += [("r", m) for m in r.retry(rng)]
        s.work()
        if len(net) < 200 and (m := s.pull()):
            net.append(("s", m))
        if r.uncertain:
            seen.add("uncertain")
        if r.exposed:
            seen.add("exposed")
        r.check()
        if s.phase == "SENT_COMPLETE":
            assert r.phase in ("VERIFIED", "CONFIRMED"), "sender completed first"
    if r.recoveries:
        seen.add("recovery")
    if r.phase == "CONFIRMED" and s.phase != "SENT_COMPLETE":
        raise AssertionError("confirmed without sender completion")
    if r.phase == "FAILED":
        assert r.reason == "STORAGE_LOST" and r.durable_reads, "failed without stable proof of damage to a sealed object"
    if r.phase == "ABANDONED":
        assert not (r.quiet or r.evidence and not r.damage or r.durable_reads), "an ordinary stop needed the application"
    return r.phase, r.reason, seen, step


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    totals, lost, given_up = {}, 0, 0
    for seed in range(first, first + runs):
        try:
            phase, reason, seen, step = run(seed)
        except AssertionError as error:
            raise SystemExit(f"seed {seed}: {error}")
        if phase == "FAILED" and reason == "STORAGE_LOST":
            lost += 1  # bytes destroyed after the object was sealed, reported as a storage failure
        elif phase == "ABANDONED":
            given_up += 1  # sealed bytes in doubt, no way to read stable storage: paused, then the application decided
        elif phase != "CONFIRMED":
            raise SystemExit(f"seed {seed}: ended in {phase} ({reason}) at step {step}")
        for name in seen:
            totals[name] = totals.get(name, 0) + 1
    print(f"check_lifecycle: ok, {runs} runs from seed {first}; {runs - lost - given_up} confirmed, "
          f"{lost} storage lost, {given_up} paused and abandoned")
    print("  runs that covered:", ", ".join(f"{k} {v}" for k, v in sorted(totals.items())))


if __name__ == "__main__":
    main()
