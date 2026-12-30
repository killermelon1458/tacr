#!/usr/bin/env python3
"""Abstract lifecycle model for the PROPOSED V1 Draft 3 (docs/proposals/v1-draft-3/PROTOCOL.md section 6).

Not a TACR implementation: chunks and list entries are integers, messages are tuples, and there is no codec, hashing or
real storage. It runs the proposed state rules under loss, duplication, reordering, corruption, process death, power loss,
failed flushes that drop writes but leave them visible, writes that damage their neighbours, lost progress records,
damaged checksum pages in the cache, a source that changes, and applications that change their selection.
check_crash.py searches the crash rule exhaustively for a few chunks; this model combines it with everything else.
check_rules.py reuses these classes for directed traces.

Model values: chunk i's correct bytes are the integer i. The value -i-1 is wrong bytes with the same CRC-32C
(passes the CRC list, fails SHA-256). None is unwritten storage; anything else fails both lists.
Usage: check_lifecycle.py [runs] [first-seed]
"""
import random
import sys

CLASSES = ("manifest", "recovery", "crc", "sha", "data")
WRITING = ("RECEIVING", "REPAIR")  # the only phases in which payload is written
ACTIVE = ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR", "HELD")


class Crash(Exception):
    """The process stops here. Storage stays as it was at this point."""


def pages(n, width):
    return 1 if width is None else (n + width - 1) // width


class Sender:
    """One pending bit per chunk and per page, so a delivered valid request is never refused (section 6.1).
    The recovery list is never stored: one pass checks the source and keeps the tree, and pages are recalculated."""

    def __init__(self, n, e_crc, e_sha, gen_steps=2):
        self.n, self.width, self.gen_steps = n, {"crc": e_crc, "sha": e_sha}, gen_steps
        self.phase, self.passes = "OFFERED", 0
        self.source = list(range(n))  # what the source holds now
        self.restart()

    def restart(self):  # pending work and the recovery tree are volatile
        self.bits = {"manifest": bytearray(1), "recovery": bytearray(1), "data": bytearray(self.n),
                     **{k: bytearray(pages(self.n, self.width[k])) for k in ("crc", "sha")}}
        self.cursor = dict.fromkeys(CLASSES, 0)
        self.turn, self.ack = 0, False
        self.job, self.left, self.used = "none", 0, False  # none | running | paused | ready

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
            if self.left <= 0:  # the pass checks the whole-object SHA-256 of the same octets it hashes per chunk
                if self.source == list(range(self.n)):
                    self.job = "ready"
                else:
                    self.phase = "SOURCE_CHANGED"

    def resume(self):  # application action after a retryable failure
        if self.job == "paused":
            self.job, self.left = "running", self.gen_steps
            self.passes += 1

    def pull(self):
        """Rotation over classes, and a rotating cursor inside each class."""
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
            if i < 0 or (c in ("recovery", "sha") and self.job != "ready"):
                continue
            if c == "data" and self.source[i] not in (i, -i - 1):
                self.phase = "SOURCE_CHANGED"  # the committed CRC-32C does not match
                return None
            if c == "sha":  # recalculated from the source and compared with the tree of the pass
                w = self.width["sha"] or self.n
                if any(self.source[k] != k for k in range(i * w, min(self.n, (i + 1) * w))):
                    self.phase = "SOURCE_CHANGED"
                    return None
            bits[i] = 0
            self.cursor[c], self.turn = i + 1, (self.turn + step + 1) % len(CLASSES)
            return {"manifest": ("MANIFEST",), "recovery": ("RECOVERY_MANIFEST", 0, True), "crc": ("PAGE", "crc", i, True),
                    "sha": ("PAGE", "sha", i, True), "data": ("DATA", i, self.source[i] if c == "data" else 0)}[c]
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


class Receiver:
    """reach: how many chunks on each side of an interrupted write its damage can extend; None: no bound.
    interval: octets accepted before a checkpoint. chunk, tail: octets in a full and in the last chunk.
    hold: COMPLETE waits for the application's confirmation."""

    def __init__(self, n, e_crc, e_sha, reach=1, interval=1, hold=False, chunk=1, tail=None):
        self.n, self.width, self.every = n, {"crc": e_crc, "sha": e_sha}, frozenset(range(n))
        self.reach, self.interval, self.hold = reach, interval, hold
        self.chunk, self.tail = chunk, chunk if tail is None else tail
        # Lifecycle record: replaced atomically by commit().
        self.phase, self.rlist, self.reason = None, None, None
        # Saved progress on disk and as readers see it. A lost record may leave them different.
        self.log_disk = self.log_seen = frozenset()
        self.bytes = Bytes(n)
        self.cache = {}          # stored CRC-32C pages: page -> still intact? They stay until the download ends.
        # Volatile
        self.saved, self.waiting = frozenset(), set()  # V, and accepted chunks that await a checkpoint
        self.fresh = True        # the saved set must be written as a whole before the next payload write
        self.page, self.have, self.checked = 0, False, False  # recovery: the one SHA-256 page in hand
        self.selected = None     # the application's selection; None means every chunk
        self.closed = False
        self.writes = self.recoveries = self.checkpoints = self.restores = 0
        self.fault = lambda point: False      # test hook: True means the process dies at this point
        self.flush_fault = lambda: None       # test hook: a set means the flush fails and only those chunks are kept
        self.log_fault = lambda new: None     # test hook: (disk, seen) means that saving progress failed that way
        self.damage = lambda i: ()            # test hook: neighbours hurt by a failed or interrupted write

    # --- helpers
    def at(self, point):
        if self.fault(point):
            raise Crash(point)

    def commit(self, **changes):
        self.at("before-commit")
        for k, v in changes.items():
            setattr(self, k, v)
        self.at("after-commit")

    def size(self, i):
        return self.tail if i == self.n - 1 else self.chunk

    def kind(self):
        """The governing list: SHA-256 from the moment a recovery list is accepted."""
        return "crc" if self.rlist is None else "sha"

    def span(self, kind, p):
        w = self.width[kind] or self.n
        return range(p * w, min(self.n, (p + 1) * w))

    def count(self, kind):
        return pages(self.n, self.width[kind])

    def missing(self):
        return self.every - self.saved - self.waiting

    def entry(self, i):
        """Is the governing entry of chunk i available? A stored page is checked when it is read back."""
        if self.rlist is not None:
            return self.have and self.checked and i in self.span("sha", self.page)
        if self.width["crc"] is None:
            return True
        p = i // self.width["crc"]
        if self.cache.get(p) is False:
            del self.cache[p]    # damaged: it no longer matches its digest, so it is fetched again
        return p in self.cache

    def passes(self, kind, i, value):
        return value == i or (kind == "crc" and value == -i - 1)

    def whole(self, values):
        return values == list(range(self.n))

    def status(self):
        """(saved, received but not saved yet), or None while the transfer is closed."""
        return None if self.closed else (len(self.saved), len(self.waiting))

    # --- storage
    def save(self, new):
        """Replace or extend the saved set. False: failed or unclear, and either version may be read later."""
        self.at("before-save")
        outcome = self.log_fault(new)
        if outcome:
            self.log_disk, self.log_seen = outcome
            self.close()
            return False
        self.log_disk = self.log_seen = new
        self.at("after-save")
        return True

    def checkpoint(self):
        """Payload first, then the record that claims it."""
        if not self.waiting:
            return True
        self.at("before-flush")
        kept = self.flush_fault()
        if kept is not None:
            hurt = {j for i in self.bytes.dirty - set(kept) for j in self.damage(i)}
            self.bytes.flush(kept)
            self.hurt(hurt, visible=False)
            self.close()
            return False
        self.bytes.flush()
        self.at("after-flush")
        new = self.saved | self.waiting
        if not self.save(new):
            return False
        self.saved, self.waiting, self.fresh = new, set(), False
        self.checkpoints += 1
        return True

    def hurt(self, chunks, visible=True):
        for j in chunks:
            self.bytes.disk[j] = -j - 1000
            if visible:
                self.bytes.cache[j] = -j - 1000

    def write(self, i, value):
        assert self.phase in WRITING and not self.closed, "wrote into a finished object or a closed transfer"
        assert i in self.missing(), "an accepted chunk was overwritten"
        if self.fresh:           # after a restore or a repair scan: save the smaller set before any payload write
            assert not self.waiting
            if not self.save(self.saved):
                return False
            self.fresh = False
        assert i not in self.log_disk | self.log_seen, "saved progress still claims a chunk that is being written"
        self.bytes.dirty.add(i)
        self.at("write")
        self.writes += 1
        self.bytes.write(i, value)
        self.waiting.add(i)
        return True

    # --- stop and restore (section 6.4)
    def close(self):
        """A failed or unclear storage step: forget everything volatile and read the records again."""
        if self.phase in ACTIVE:
            self.closed = True

    def restart(self, power=None):
        """power is None: only the process died. Otherwise power was lost and only these queued writes survived."""
        lost = self.bytes.dirty - set(power) if power is not None else set()
        if power is not None:
            hurt = {j for i in lost for j in self.damage(i)}
            self.bytes.power_loss(power)
            self.hurt(hurt)
            self.log_seen = self.log_disk
        self.selected = None
        self.close()

    def restore(self):
        """Reads two records and drops the chunks in doubt. It writes nothing and reads no payload."""
        self.at("restore")
        saved = self.log_seen
        gone = self.every - saved
        if self.reach is None:
            doubt = saved if gone else frozenset()
        else:
            doubt = {j for i in gone for j in range(i - self.reach, i + self.reach + 1)} & saved
        self.saved, self.waiting, self.fresh = frozenset(saved - doubt), set(), True
        self.page, self.have, self.checked = 0, False, False
        if self.phase == "VERIFY_NORMAL":
            self.phase = "RECEIVING"      # neither verification phase is recorded: the work simply starts again
        elif self.phase == "VERIFY_REPAIR":
            self.phase = "REPAIR"
        self.closed = False
        self.restores += 1

    # --- local work: resumes by itself, needs no message
    def work(self):
        if self.closed:
            self.restore()
        elif self.phase in ("VERIFY_NORMAL", "VERIFY_REPAIR"):
            if self.whole(list(self.bytes.cache)):
                self.commit(phase="HELD" if self.hold else "VERIFIED")
            elif self.phase == "VERIFY_NORMAL":
                self.commit(phase="WAIT_RECOVERY")
            else:
                self.commit(phase="FAILED", reason="INTEGRITY_INCONSISTENCY")
        elif self.phase == "RECEIVING":
            if self.missing():
                return False
            if self.checkpoint():
                self.phase = "VERIFY_NORMAL"
        elif self.phase == "REPAIR":
            if self.have and not self.checked:
                wrong = {i for i in self.span("sha", self.page) if i in self.saved | self.waiting
                         and not self.passes("sha", i, self.bytes.cache[i])}
                self.at("check")
                if wrong:
                    if not self.checkpoint():
                        return True
                    self.saved, self.fresh = self.saved - wrong, True
                self.checked = True
            elif self.have and not self.missing() & set(self.span("sha", self.page)):
                if self.page + 1 < self.count("sha"):
                    self.page, self.have, self.checked = self.page + 1, self.width["sha"] is None, False
                elif self.checkpoint():
                    assert not self.missing()
                    self.phase = "VERIFY_REPAIR"
            elif self.width["sha"] is None and not self.have:
                self.have = True  # the inline list is one page that is always there
            else:
                return False
        else:
            return False
        return True

    # --- input
    def receive(self, m):
        if self.closed:
            return
        kind = m[0]
        if kind == "MANIFEST" and self.phase is None:
            self.commit(phase="RECEIVING")
        elif kind == "PAGE":
            self.take_page(*m[1:])
        elif kind == "RECOVERY_MANIFEST":
            _, ident, usable = m  # usable: exact shape and length, then a valid tag
            if not usable:
                return
            if self.phase == "WAIT_RECOVERY":
                self.commit(phase="REPAIR", rlist=ident)
                self.cache = {}
                self.page, self.have, self.checked = 0, False, False
                self.recoveries += 1
            elif self.phase in ("REPAIR", "VERIFY_REPAIR") and ident != self.rlist:
                self.commit(phase="FAILED", reason="RECOVERY_CONFLICT")
        elif kind == "DATA" and self.phase in WRITING:
            self.data(*m[1:])
        elif kind == "ACK" and self.phase == "VERIFIED":
            self.commit(phase="CONFIRMED")

    def take_page(self, kind, p, genuine):
        """Any genuine CRC-32C page is kept, whatever is selected now. Recovery takes only the page it is working on."""
        if not genuine or self.width[kind] is None:
            return
        if self.phase == "RECEIVING" and kind == "crc":
            self.cache[p] = True
        elif self.phase == "REPAIR" and kind == "sha" and p == self.page and not self.have:
            self.have = True

    def data(self, i, value):
        if i not in self.missing() or not self.entry(i) or not self.passes(self.kind(), i, value):
            return
        if self.write(i, value) and sum(map(self.size, self.waiting)) >= self.interval:
            self.checkpoint()        # work() also makes one when nothing is missing any more

    # --- the application
    def select(self, chunks):
        self.selected = None if chunks is None else set(chunks)

    def confirm(self):
        """The application holds the object durably. Idempotent; too late once the transfer has ended."""
        if self.phase == "HELD" and not self.closed:
            self.commit(phase="VERIFIED")
        return self.phase in ("VERIFIED", "CONFIRMED")

    # --- output
    def retry(self, rng=random, window=None):
        if self.closed or self.phase is None:
            return []
        if self.phase == "WAIT_RECOVERY":
            return [("REQUEST_RECOVERY",)]
        if self.phase == "VERIFIED":
            return [("COMPLETE",)]
        if self.phase not in WRITING:
            return []
        kind = self.kind()
        if kind == "sha" and not self.have:
            return [("REQUEST", "sha", frozenset({self.page}))]
        wanted = [i for i in sorted(self.missing()) if kind == "sha" or self.selected is None or i in self.selected]
        ready = [i for i in wanted if self.entry(i)][:window or rng.choice((1, 3, 8, self.n))]
        out = []
        if kind == "crc" and self.width["crc"]:
            absent = sorted({i // self.width["crc"] for i in wanted} - set(self.cache))
            if absent:
                out.append(("REQUEST", "crc", frozenset(absent[:rng.choice((1, 2))])))
        if ready:
            out.append(("REQUEST", "chunk", frozenset(ready)))
        return out

    def check(self):
        """Honest progress: every chunk reported as saved has bytes on stable storage that passed a governing list."""
        if self.phase in ("HELD", "VERIFIED", "CONFIRMED"):
            assert self.whole(self.bytes.disk), "verified with wrong bytes"
        if self.closed or self.phase not in ACTIVE:
            return
        for i in self.saved:
            value = self.bytes.disk[i]
            assert self.passes("crc", i, value) or (self.rlist is not None and self.passes("sha", i, value)), \
                "progress describes damaged bytes"
        assert not self.saved & self.waiting and self.recoveries <= 1


def run(seed):
    rng = random.Random(seed)
    n = rng.randrange(0, 40)
    widths = [rng.choice((None, 1, 2, 5, 9)) for _ in range(2)]
    s = Sender(n, *widths, gen_steps=rng.randrange(1, 6))
    chunk, reach = rng.choice((1, 5)), rng.choice((0, 1, 1, 2, None))
    r = Receiver(n, *widths, reach=reach, interval=rng.choice((1, chunk, 3 * chunk, 8 * chunk + 1, 10**9)),
                 hold=rng.random() < .5, chunk=chunk, tail=rng.randrange(1, chunk + 1))
    loss, dup, collide = rng.choice((0, .1, .4)), rng.choice((0, .2)), rng.choice((0, .05, .3))
    rate, seek, calm_at = rng.choice((0, .002, .02)), rng.choice((0, 0, .01, .05)), 3000
    changes = rng.random() < .05  # the source changes at some point
    net, seen, step, calm = [], set(), 0, False

    def some(items):
        return {i for i in items if rng.random() < .5}

    def hurt(i):
        near = range(max(0, i - reach), min(n, i + reach + 1)) if reach is not None else range(n)
        return some(near)

    def flush_fault():
        if calm or rng.random() >= rate:
            return None
        seen.add("failed-flush")
        return some(r.bytes.dirty)

    def log_fault(new):
        if calm or rng.random() >= rate:
            return None
        seen.add("unclear-save")
        def version():
            return new if rng.random() < .5 else r.log_disk | (new - r.log_disk if new >= r.log_disk and rng.random() < .5 else set())
        partial = frozenset(r.log_disk | some(new - r.log_disk)) if new >= r.log_disk else r.log_disk
        return rng.choice((partial, new, r.log_disk)), rng.choice((frozenset(version()), r.log_seen))

    r.fault = lambda point: not calm and rng.random() < rate
    r.flush_fault, r.log_fault, r.damage = flush_fault, log_fault, hurt
    for step in range(60000):
        calm = step >= calm_at
        if r.phase in ("CONFIRMED", "FAILED") or s.phase == "SOURCE_CHANGED":
            break
        try:
            if rng.random() < 0.5:
                r.work()
            if r.phase == "HELD":
                seen.add("held")
                assert not r.retry() and s.phase == "OFFERED", "nothing is sent before the application confirms"
                if rng.random() < .05:
                    r.confirm()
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
                before = len(r.missing())
                r.receive(m)
                if m[0] == "DATA" and len(r.missing()) < before and r.phase == "RECEIVING" and widths[0] \
                        and len(r.cache) < r.count("crc"):
                    seen.add("interleaved")  # a chunk was accepted while other pages had not arrived
        except Crash as crash:
            seen.add("crash-" + str(crash))
            power = some(r.bytes.dirty) if rng.random() < .5 else None
            seen.add("power-loss" if power is not None else "process-death")
            if power is not None:  # stored pages have no flush of their own, so a power loss may take them
                r.cache = {p: True for p in some(r.cache)}
            r.restart(power)
        if not calm:
            if rng.random() < rate / 4:
                s.restart()
            if r.cache and rng.random() < rate:
                seen.add("damaged-page")
                r.cache[rng.choice(sorted(r.cache))] = False
            if changes and n and rng.random() < .01:
                i = rng.randrange(n)
                s.source[i] = rng.choice((-i - 1, -i - 1000))
                seen.add("source-changed")
        if n and rng.random() < (seek / 4 if calm else seek):  # the application jumps to another part of the object
            seen.add("seek")
            a = rng.randrange(n)
            r.select(range(a, min(n, a + rng.choice((1, 4, 12)))))
        if r.selected is not None and not r.selected & r.missing():
            r.select(None)  # what it wanted has arrived, so it goes on with the rest
        if step % 12 == 0:
            if r.phase is None:
                s.bits["manifest"][0] = 1
            for m in r.retry(rng):
                if m[0] == "REQUEST" and m[1] == "chunk" and r.phase == "RECEIVING" and r.selected is not None:
                    assert m[2] <= r.selected, "an unselected chunk was requested"
                net.append(("r", m))
        s.work()
        if len(net) < 200 and (m := s.pull()):
            net.append(("s", m))
        if r.waiting:
            seen.add("unsaved")
        r.check()
        if s.phase == "SENT_COMPLETE":
            assert r.phase in ("VERIFIED", "CONFIRMED"), "sender completed first"
    if r.recoveries:
        seen.add("recovery")
    if r.restores:
        seen.add("restored")
    if r.phase == "CONFIRMED" and s.phase != "SENT_COMPLETE":
        raise AssertionError("confirmed without sender completion")
    if changes and (s.phase == "SOURCE_CHANGED" or r.phase == "FAILED"):
        return "SOURCE_CHANGED", r.reason, seen, step
    return r.phase, r.reason, seen, step


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    totals, changed = {}, 0
    for seed in range(first, first + runs):
        try:
            phase, reason, seen, step = run(seed)
        except AssertionError as error:
            raise SystemExit(f"seed {seed}: {error}")
        if phase == "SOURCE_CHANGED":
            changed += 1
        elif phase != "CONFIRMED":
            raise SystemExit(f"seed {seed}: ended in {phase} ({reason}) at step {step}")
        for name in seen:
            totals[name] = totals.get(name, 0) + 1
    print(f"check_lifecycle: ok, {runs} runs from seed {first}; {runs - changed} confirmed, {changed} stopped by a changed source")
    print("  runs that covered:", ", ".join(f"{k} {v}" for k, v in sorted(totals.items())))


if __name__ == "__main__":
    main()
