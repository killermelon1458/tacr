#!/usr/bin/env python3
"""Abstract lifecycle model for the PROPOSED V1 Draft 3 (docs/proposals/v1-draft-3/PROTOCOL.md section 6).

Not a TACR implementation: chunks and list entries are integers, messages are tuples, and there is no codec,
hashing or real storage. It runs the proposed state rules under loss, duplication, reordering, corruption,
crashes, failed writes that damage neighbouring chunks, and interrupted restores. check_rules.py reuses these
classes for directed traces.

Model values: chunk i's correct bytes are the integer i. The value -i-1 is wrong bytes with the same CRC-32C
(passes the CRC list, fails SHA-256). None is unwritten storage; anything else fails both lists.
Usage: check_lifecycle.py [runs] [first-seed]
"""
import random
import sys

CLASSES = ("manifest", "recovery", "crc", "sha", "data")
ACTIVE = ("RECEIVING", "VERIFY_NORMAL", "WAIT_RECOVERY", "REPAIR", "VERIFY_REPAIR", "PUBLISHING")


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
                self.job = "ready"

    def resume(self):  # application action after a retryable failure
        if self.job == "paused":
            self.job, self.left = "running", self.gen_steps
            self.passes += 1

    def eligible(self, c):
        return c not in ("recovery", "sha") or self.job == "ready"

    def pull(self):
        """Round-robin over classes, and a rotating cursor inside each class."""
        if self.phase == "SENT_COMPLETE":
            out, self.ack = (("ACK",) if self.ack else None), False
            return out
        if self.phase != "OFFERED":
            return None
        for step in range(len(CLASSES)):
            c = CLASSES[(self.turn + step) % len(CLASSES)]
            if not self.eligible(c):
                continue
            bits = self.bits[c]
            i = bits.find(1, self.cursor[c])
            i = bits.find(1) if i < 0 else i
            if i < 0:
                continue
            bits[i] = 0
            self.cursor[c], self.turn = i + 1, (self.turn + step + 1) % len(CLASSES)
            return {"manifest": ("MANIFEST",), "recovery": ("RECOVERY_MANIFEST", 0, True), "crc": ("PAGE", "crc", i, True),
                    "sha": ("PAGE", "sha", i, True), "data": ("DATA", i, i)}[c]
        return None


class Receiver:
    def __init__(self, n, e_crc, e_sha, cache=1, durable_pages=False, bounded=False):
        self.n, self.width, self.slots = n, {"crc": e_crc, "sha": e_sha}, cache
        self.durable_pages, self.bounded = durable_pages, bounded
        # Durable record: phase, V, K and the accepted recovery list. Changed only by commit().
        self.phase, self.valid, self.checked, self.rlist = None, set(), set(), None
        self.store = [None] * n
        self.held = {}         # (kind, page) -> True once it has been productive in this tenure
        self.damage = set()    # what an adapter that can bound damage reports
        self.restoring = False
        self.reason, self.recoveries, self.restores = None, 0, 0
        self.fault = lambda point: False  # test hook: True means the process dies at this point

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

    def kind(self):
        return "sha" if self.phase in ("REPAIR", "VERIFY_REPAIR") else "crc"

    def page_of(self, kind, i):
        return 0 if self.width[kind] is None else i // self.width[kind]

    def span(self, kind, p):
        w = self.width[kind] or self.n
        return range(p * w, min(self.n, (p + 1) * w))

    def all_pages(self, kind):
        return range(pages(self.n, self.width[kind]))

    def has(self, kind, i):
        return self.width[kind] is None or (kind, self.page_of(kind, i)) in self.held

    def passes(self, kind, i, value):
        return value == i or (kind == "crc" and value == -i - 1)

    def needed(self, kind, p):
        """Outstanding work under the list that governs this phase. Other held pages are free to drop."""
        return kind == self.kind() and ((kind == "sha" and p not in self.checked) or any(i not in self.valid for i in self.span(kind, p)))

    def status(self):
        """Validated count, or None while restoring: unproven progress is never reported."""
        return None if self.restoring else len(self.valid)

    def complete_phase(self):
        """Holes or unchecked pages never reach verification (section 6.3 step 5)."""
        if self.phase == "RECEIVING" and len(self.valid) == self.n:
            self.commit(phase="VERIFY_NORMAL")
        elif self.phase == "REPAIR" and len(self.valid) == self.n and self.checked >= set(self.all_pages("sha")):
            self.commit(phase="VERIFY_REPAIR")
        else:
            return False
        return True

    # --- restore (section 6.4)
    def stop(self, damaged=()):
        """Unclean stop or failed write. damaged: chunks whose stored bytes changed."""
        if self.phase not in ACTIVE:
            return
        for i in damaged:
            self.store[i] = -i - 1000
        self.damage |= set(damaged)
        self.restoring = True

    def restart(self, damaged=()):
        if not self.durable_pages:
            self.held.clear()
        self.held = dict.fromkeys(self.held, False)
        self.stop(damaged)

    def restore(self):
        kind = self.kind()
        uncertain = self.valid & self.damage if self.bounded else set(self.valid)
        whole = self.phase in ("VERIFY_NORMAL", "PUBLISHING") and self.store == list(range(self.n))
        proven = {i for i in uncertain if whole or (self.has(kind, i) and self.passes(kind, i, self.store[i]))}
        lost = uncertain - proven
        self.at("restore")
        valid, checked, phase = self.valid - lost, set(self.checked), self.phase
        if kind == "sha":
            checked -= {self.page_of("sha", i) for i in lost}
        if phase == "PUBLISHING" and lost:
            self.commit(phase="FAILED", reason="STORAGE_LOST", restoring=False)
            return
        if phase == "VERIFY_NORMAL" and len(valid) < self.n:
            phase = "RECEIVING"
        if phase == "VERIFY_REPAIR" and (len(valid) < self.n or checked < set(self.all_pages("sha"))):
            phase = "REPAIR"
        self.commit(valid=valid, checked=checked, phase=phase, damage=set(), restoring=False)
        self.restores += 1

    # --- local work: resumes by itself, needs no message
    def work(self):
        if self.restoring:
            self.restore()
            return True
        if self.phase == "VERIFY_NORMAL":
            self.commit(phase="PUBLISHING" if self.store == list(range(self.n)) else "WAIT_RECOVERY")
        elif self.phase == "VERIFY_REPAIR":
            if self.store == list(range(self.n)):
                self.commit(phase="PUBLISHING")
            else:
                self.commit(phase="FAILED", reason="INTEGRITY_INCONSISTENCY")
        elif self.phase == "PUBLISHING":  # publication itself is modelled in check_rules.py
            self.commit(phase="VERIFIED")
        elif self.phase == "REPAIR":
            for p in self.all_pages("sha"):
                if p not in self.checked and (self.width["sha"] is None or ("sha", p) in self.held):
                    bad = {i for i in self.span("sha", p) if i in self.valid and self.store[i] != i}
                    self.at("check")
                    self.commit(valid=self.valid - bad, checked=self.checked | {p})
                    if ("sha", p) in self.held:
                        self.held[("sha", p)] = True
                    self.complete_phase()
                    return True
            return self.complete_phase()
        else:
            return self.complete_phase()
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
            _, ident, tag_ok = m
            if not tag_ok:
                return
            if self.phase == "WAIT_RECOVERY":
                self.commit(phase="REPAIR", rlist=ident, checked=set())
                self.held.clear()
                self.recoveries += 1
            elif self.phase in ("REPAIR", "VERIFY_REPAIR") and ident != self.rlist:
                self.commit(phase="FAILED", reason="RECOVERY_CONFLICT")
        elif kind == "DATA" and self.phase in ("RECEIVING", "REPAIR"):
            self.data(*m[1:])
        elif kind == "ACK" and self.phase == "VERIFIED":
            self.commit(phase="CONFIRMED")

    def page(self, kind, p, genuine):
        """An arriving page never displaces one that has not been productive (section 6.2)."""
        if self.phase not in ("RECEIVING", "REPAIR") or kind != self.kind() or self.width[kind] is None:
            return
        if not genuine or (kind, p) in self.held or not self.needed(kind, p):
            return
        if len(self.held) >= self.slots:
            spare = [k for k in self.held if not self.needed(*k)]
            if not spare:
                return
            del self.held[spare[0]]
        self.held[(kind, p)] = False

    def data(self, i, value):
        kind = self.kind()
        if i in self.valid or not self.has(kind, i) or not self.passes(kind, i, value):
            return
        if kind == "sha" and self.page_of("sha", i) not in self.checked:
            return
        self.at("before-write")
        self.store[i] = value
        self.at("write")
        self.commit(valid=self.valid | {i})
        key = (kind, self.page_of(kind, i))
        if key in self.held:
            self.held[key] = True
        self.complete_phase()

    def release(self, key):
        """The application may move on from a page that is resolved or has been productive."""
        if key in self.held and (self.held[key] or not self.needed(*key)):
            del self.held[key]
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
            room = self.slots - sum(self.needed(*k) for k in self.held)
            if rng.random() < 0.3:
                rng.shuffle(wanted)  # the application chooses the order
            if wanted and room > 0:
                out.append(("REQUEST", kind, frozenset(wanted[:room])))
        holes = [i for i in range(self.n) if i not in self.valid and self.has(kind, i)
                 and (kind == "crc" or self.page_of("sha", i) in self.checked)]
        if holes:
            size = window or rng.choice((1, 3, 8, len(holes)))
            out.append(("REQUEST", "chunk", frozenset(holes[:size])))
        return out

    def check(self):
        """Honest progress: every reported bit describes bytes that pass the governing list."""
        if self.restoring or self.phase is None or self.phase in ("FAILED", "ABANDONED"):
            return
        assert all(self.passes("crc", i, self.store[i]) for i in self.valid), "progress describes damaged bytes"
        for p in self.checked:
            assert all(self.store[i] == i for i in self.span("sha", p) if i in self.valid), "checked page is wrong"
        if self.phase in ("PUBLISHING", "VERIFIED", "CONFIRMED"):
            assert self.store == list(range(self.n)), "verified with wrong bytes"
        assert len(self.held) <= self.slots and self.recoveries <= 1


def run(seed):
    rng = random.Random(seed)
    n = rng.randrange(0, 40)
    widths = [rng.choice((None, 1, 2, 5, 9)) for _ in range(2)]
    s = Sender(n, *widths, gen_steps=rng.randrange(1, 6))
    r = Receiver(n, *widths, cache=rng.choice((1, 1, 2, 4)), durable_pages=rng.random() < 0.5, bounded=rng.random() < 0.5)
    loss, dup, collide = rng.choice((0, .1, .4)), rng.choice((0, .2)), rng.choice((0, .05, .3))
    rate, wander, calm_at = rng.choice((0, .002, .02)), rng.choice((0, .1, .5)), 3000
    net, seen, step = [], set(), 0

    def neighbours():
        """Chunks damaged by an interrupted write: none, or some that were already validated."""
        return rng.sample(sorted(r.valid), min(len(r.valid), rng.choice((0, 1, 1, 3))))

    r.fault = lambda point: step < calm_at and rng.random() < rate
    for step in range(60000):
        calm = step >= calm_at
        if r.phase in ("CONFIRMED", "FAILED"):
            break
        try:
            if rng.random() < 0.5:
                r.work()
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
            torn = neighbours() if str(crash) in ("write", "before-write") or rng.random() < .2 else ()
            r.restart(torn)
        if not calm and rng.random() < rate / 4:
            s.restart()
        if not calm and rng.random() < rate / 4 and r.phase in ACTIVE:
            seen.add("failed-write")
            r.stop(neighbours())
        if r.held and rng.random() < wander:
            r.release(rng.choice(sorted(r.held)))
        if step % 12 == 0:
            if r.phase is None:
                s.bits["manifest"][0] = 1
            net += [("r", m) for m in r.retry(rng)]
        s.work()
        if len(net) < 200 and (m := s.pull()):
            net.append(("s", m))
        r.check()
        if s.phase == "SENT_COMPLETE":
            assert r.phase in ("VERIFIED", "CONFIRMED"), "sender completed first"
    if r.recoveries:
        seen.add("recovery")
    if r.phase == "CONFIRMED" and s.phase != "SENT_COMPLETE":
        raise AssertionError("confirmed without sender completion")
    return r.phase, r.reason, seen, step


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    totals, lost = {}, 0
    for seed in range(first, first + runs):
        try:
            phase, reason, seen, step = run(seed)
        except AssertionError as error:
            raise SystemExit(f"seed {seed}: {error}")
        if phase == "FAILED" and reason == "STORAGE_LOST":
            lost += 1  # bytes destroyed after they were verified, reported as a storage failure
        elif phase != "CONFIRMED":
            raise SystemExit(f"seed {seed}: ended in {phase} ({reason}) at step {step}")
        for name in seen:
            totals[name] = totals.get(name, 0) + 1
    print(f"check_lifecycle: ok, {runs} runs from seed {first}; {runs - lost} confirmed, {lost} storage lost")
    print("  runs that covered:", ", ".join(f"{k} {v}" for k, v in sorted(totals.items())))


if __name__ == "__main__":
    main()
