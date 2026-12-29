#!/usr/bin/env python3
"""Abstract lifecycle model for the PROPOSED V1 Draft 3 (docs/proposals/v1-draft-3/PROTOCOL.md section 6).

Not a TACR implementation: chunks and list entries are integers, messages are tuples, and there is no codec,
hashing or real storage. It exercises the proposed state rules (paged acquisition interleaved with DATA,
a one-page cache, incremental recovery, restarts) under loss, duplication, reordering and corruption.

Model values: chunk i's correct bytes are the integer i. The value -i-1 is wrong bytes with the same CRC-32C
(passes the CRC list, fails SHA-256). None is unwritten storage. A page is (kind, index, genuine?).
Usage: check_lifecycle.py [runs] [first-seed]
"""
import random
import sys


class Sender:
    def __init__(self, n, e_crc, e_sha):
        self.n, self.width = n, {"crc": e_crc, "sha": e_sha}  # width None = inline list
        self.restart()
        self.done = False

    def restart(self):  # pending work and the recovery cache are volatile
        self.data, self.pages, self.control = set(), set(), set()
        self.cursor = 0

    def receive(self, m):
        kind = m[0]
        if self.done:
            if kind == "COMPLETE":
                self.control.add("ACK")
            return
        if kind == "REQUEST":
            (self.data if m[1] == "chunk" else self.pages).update(
                m[2] if m[1] == "chunk" else {(m[1], p) for p in m[2]})
        elif kind == "REQUEST_RECOVERY":
            self.control.add("RECOVERY_MANIFEST")
        elif kind == "COMPLETE":
            self.done = True
            self.restart()
            self.control.add("ACK")

    def pull(self, rng):
        ready = [c for c, on in (("control", self.control), ("pages", self.pages), ("data", self.data)) if on]
        if not ready:
            return None
        cls = rng.choice(ready)
        if cls == "control":
            return (self.control.pop(),)
        if cls == "pages":
            return ("PAGE", *self.pages.pop(), True)
        i = min((x for x in self.data if x >= self.cursor), default=min(self.data))
        self.data.discard(i)
        self.cursor = i + 1
        return ("DATA", i, i)


class Receiver:
    def __init__(self, n, e_crc, e_sha, cache, durable_pages):
        self.n, self.width, self.cache_size, self.durable_pages = n, {"crc": e_crc, "sha": e_sha}, cache, durable_pages
        self.phase = None                       # durable
        self.store = [None] * n                 # destination bytes
        self.valid, self.checked = set(), set()  # durable V and K
        self.held = {}                          # page cache; never relied on for correctness
        self.recoveries = 0
        self.progress = 0

    def page_of(self, kind, i):
        return 0 if self.width[kind] is None else i // self.width[kind]

    def span(self, kind, p):
        w = self.width[kind] or self.n
        return range(p * w, min(self.n, (p + 1) * w))

    def has(self, kind, i):
        return self.width[kind] is None or (kind, self.page_of(kind, i)) in self.held

    def accept(self):
        self.phase = "RECEIVING"
        self.advance()

    def advance(self):
        if self.phase == "RECEIVING" and len(self.valid) == self.n:
            self.phase = "VERIFY_NORMAL"
        if self.phase == "VERIFY_NORMAL":
            if self.store == list(range(self.n)):
                self.phase = "VERIFIED"
            else:
                self.phase = "WAIT_RECOVERY"
        if self.phase == "REPAIR" and len(self.valid) == self.n and self.all_checked():
            self.phase = "VERIFIED" if self.store == list(range(self.n)) else "FAILED"

    def all_checked(self):
        return all(self.page_of("sha", i) in self.checked for i in range(self.n))

    def scan(self, p):
        """Clears become durable before K. The caller may crash between the two steps."""
        bad = {i for i in self.span("sha", p) if i in self.valid and self.store[i] != i}
        self.valid -= bad
        yield
        self.checked.add(p)
        self.progress += 1

    def receive(self, m, crash):
        kind = m[0]
        if kind == "MANIFEST" and self.phase is None:
            self.accept()
        elif kind == "PAGE":
            _, lst, p, genuine = m
            want = {"RECEIVING": "crc", "REPAIR": "sha"}.get(self.phase)
            if lst != want or not genuine or self.width[lst] is None or (lst, p) in self.held:
                return
            if len(self.held) >= self.cache_size:
                spare = [k for k in self.held if k[0] != lst or not self.needed(*k)]
                if not spare:
                    return
                del self.held[spare[0]]
            self.held[(lst, p)] = True
            if lst == "sha" and p not in self.checked:
                self.run_scan(p, crash)
        elif kind == "RECOVERY_MANIFEST" and self.phase == "WAIT_RECOVERY":
            self.phase, self.checked = "REPAIR", set()
            self.held.clear()
            self.recoveries += 1
            if self.width["sha"] is None:
                self.run_scan(0, crash)
        elif kind == "DATA" and self.phase in ("RECEIVING", "REPAIR"):
            _, i, value = m
            lst = "crc" if self.phase == "RECEIVING" else "sha"
            if i in self.valid or not self.has(lst, i):
                return
            if lst == "sha" and self.page_of("sha", i) not in self.checked:
                return
            if value != i and not (lst == "crc" and value == -i - 1):
                return
            self.store[i] = value
            if crash("write"):
                return
            self.valid.add(i)
            self.progress += 1
        elif kind == "ACK" and self.phase == "VERIFIED":
            self.phase = "CONFIRMED"
        self.advance()

    def run_scan(self, p, crash):
        steps = self.scan(p)
        next(steps)
        if not crash("scan"):
            next(steps, None)
            self.advance()

    def needed(self, lst, p):
        return any(i not in self.valid for i in self.span(lst, p)) or (lst == "sha" and p not in self.checked)

    def restart(self, rng):
        if not self.durable_pages:
            self.held.clear()
        if self.phase == "RECEIVING" and rng.random() < 0.5 and self.valid:  # torn neighbour, unknown range
            i = rng.choice(sorted(self.valid))
            self.store[i] = -i - 1000
            for j in sorted(self.valid):  # section 6.4: revalidate against a held page, otherwise clear
                if not self.has("crc", j) or self.store[j] not in (j, -j - 1):
                    self.valid.discard(j)
        elif self.phase == "REPAIR" and self.checked and rng.random() < 0.5:
            i = rng.choice(sorted(self.span("sha", rng.choice(sorted(self.checked)))))
            self.store[i] = -i - 1000
            self.checked.clear()  # unknown range: every page is checked again
        if self.phase == "REPAIR" and self.width["sha"] is None and not self.checked:
            self.run_scan(0, lambda _: False)
        self.advance()

    def retry(self, rng):
        """Default policy: pages for the lowest missing work, plus DATA for chunks whose page is held."""
        if self.phase is None or self.phase in ("CONFIRMED", "FAILED"):
            return []
        if self.phase == "WAIT_RECOVERY":
            return [("REQUEST_RECOVERY",)]
        if self.phase == "VERIFIED":
            return [("COMPLETE",)]
        lst = "crc" if self.phase == "RECEIVING" else "sha"
        if lst == "sha":  # a held but unchecked page is local work; nothing on the wire would restart it
            for p in sorted(k[1] for k in self.held if k[0] == "sha" and k[1] not in self.checked):
                self.run_scan(p, lambda _: False)
            if self.phase != "REPAIR":
                return []
        out = []
        wanted = [p for p in sorted({self.page_of(lst, i) for i in range(self.n)})
                  if (lst, p) not in self.held and self.needed(lst, p)] if self.width[lst] else []
        room = self.cache_size - sum(1 for k in self.held if k[0] == lst and self.needed(*k))
        if wanted and room > 0:
            out.append(("REQUEST", lst, frozenset(wanted[:room])))
        holes = [i for i in range(self.n) if i not in self.valid and self.has(lst, i)
                 and (lst == "crc" or self.page_of("sha", i) in self.checked)]
        if holes:
            window = holes[:rng.choice((1, 3, 8, len(holes)))]
            out.append(("REQUEST", "chunk", frozenset(window)))
        return out


def run(seed):
    rng = random.Random(seed)
    n = rng.randrange(0, 40)
    widths = [rng.choice((None, 1, 2, 5, 9)) for _ in range(2)]
    s = Sender(n, *widths)
    r = Receiver(n, *widths, cache=rng.choice((1, 1, 2, 4)), durable_pages=rng.random() < 0.5)
    loss, dup, collide = rng.choice((0, .1, .4)), rng.choice((0, .2)), rng.choice((0, .05, .3))
    crash_rate, net, faults_until = rng.choice((0, .02)), [], 4000
    interleaved = False
    crashed = [False]

    def crash(_):
        crashed[0] = rng.random() < crash_rate and step < faults_until
        return crashed[0]

    for step in range(60000):
        calm = step >= faults_until
        if r.phase in ("CONFIRMED", "FAILED") and s.done:
            break
        if step % 12 == 0:
            if not s.done and r.phase is None:
                net.append(("s", ("MANIFEST",)))
            net += [("r", m) for m in r.retry(rng)]
        if (m := s.pull(rng)):
            net.append(("s", m))
            if m[0] == "DATA" and r.phase == "RECEIVING" and widths[0] and any(
                    r.needed("crc", p) and ("crc", p) not in r.held for p in range((n - 1) // widths[0] + 1)):
                interleaved = True  # payload moved while some CRC pages were still unavailable
        if net:
            side, m = net.pop(rng.randrange(len(net)))
            if not calm and rng.random() < dup:
                net.append((side, m))
            if not calm and rng.random() < loss:
                continue
            if not calm and m[0] == "DATA" and rng.random() < collide:
                m = ("DATA", m[1], rng.choice((-m[1] - 1, -m[1] - 1000)))
            if not calm and m[0] == "PAGE" and rng.random() < collide:
                m = (*m[:3], False)
            crashed[0] = False
            if side == "s":
                r.receive(m, crash)
                if crashed[0]:
                    r.restart(rng)
            else:
                s.receive(m)
        if not calm and rng.random() < crash_rate / 4:
            s.restart()
        if not calm and rng.random() < crash_rate / 4:
            r.restart(rng)
        if r.phase in ("VERIFIED", "CONFIRMED"):
            assert r.store == list(range(n)), "verified with wrong bytes"
        if s.done:
            assert r.phase in ("VERIFIED", "CONFIRMED"), "sender completed first"
        assert r.recoveries <= 1
    return r.phase, r.recoveries, interleaved, step


def main():
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    totals = {"CONFIRMED": 0, "recovered": 0, "interleaved": 0}
    for seed in range(first, first + runs):
        phase, recoveries, interleaved, step = run(seed)
        if phase != "CONFIRMED":
            raise SystemExit(f"seed {seed}: ended in {phase} at step {step}")
        totals["CONFIRMED"] += 1
        totals["recovered"] += recoveries
        totals["interleaved"] += interleaved
    print(f"check_lifecycle: ok, {runs} runs from seed {first}: {totals}")


if __name__ == "__main__":
    main()
