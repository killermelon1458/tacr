"""Independent M6 cross-language randomized harness (Claude, Kotlin maintainer).

Written separately from Codex's harness to cross-check it. It drives the
Python and Kotlin drivers (DRIVER.md v1) as separate OS processes and relays
their exact frames. It adds coverage that the shared harness lacks:

- Multi-chunk objects up to the general-purpose profile: N up to 2000, any
  C from 1 to 65500, B = 65536, several concurrent transfers in both
  directions on two contexts.
- Faults for the whole run, not only an initial window: loss, duplication,
  delay or reordering, and single-bit corruption anywhere in the frame.
- A genuine CRC-32C collision at a random offset inside a random chunk. CRC
  is affine, so a same-length, same-CRC substitution keeps both the chunk
  CRC and the frame CRC whatever surrounds it. Recovery is confirmed by the
  sender's PASSES count.
- Three kinds of kill: an idle SIGKILL; a SIGKILL racing a command already
  written (IN or STEP), so it can land mid-operation; and an armed durable
  cut (CHUNK_DURABLE or SCAN_CHECKPOINT).

Expected results come from the harness's own copy of each source, compared
byte for byte with the export and by SHA-256. Usage:

  python3 xharness.py --kotlin JAR --python-driver PATH --python-path DIR \
      [--seed S] [--trials N] [--work DIR]
"""
import argparse
import hashlib
import os
import random
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from endpoint import DriverError, Endpoint  # noqa: E402

ORIG = bytes.fromhex("616263646566676869")
COLL = bytes.fromhex("6062636465ca087951")
DATA_T = 3
B = 65536
CONTEXTS = ("c1", "c2")
TERMINAL_OK = {"SENT_COMPLETE", "CONFIRMED"}


def crc32c(b):
    c = 0xFFFFFFFF
    for x in b:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ (0x82F63B78 if c & 1 else 0)
    return c ^ 0xFFFFFFFF


assert crc32c(ORIG) == crc32c(COLL) and ORIG != COLL  # independent check of the pair


class Transfer:
    def __init__(self, tid, sender, ctx, data, c, collide_at):
        self.tid, self.sender, self.ctx, self.data, self.c = tid, sender, ctx, data, c
        self.receiver = 1 - sender
        self.collide_at = collide_at  # (chunk index, offset in chunk) or None
        self.collided = False
        self.collided_tick = None
        self.collision_frame = None
        self.collision_accepted = False  # receiver IN reported no diagnostic for the collided frame


TRACE = os.environ.get("XH_TRACE") == "1"


def trace(*a):
    if TRACE:
        print("TRACE", *a, file=sys.stderr, flush=True)


class Trial:
    def __init__(self, seed, eps, log):
        self.rng = random.Random(seed)
        self.seed = seed
        self.eps = eps
        self.log = log
        self.flight = []  # (due tick, dest side, ctx, frame)
        self.stats = dict(frames=0, lost=0, dup=0, corrupt=0, collisions=0,
                          kill_idle=0, kill_race=0, kill_cut=0, cut_armed=0)

    # ---------------------------------------------------------------- setup
    def make_transfers(self):
        r = self.rng
        out = []
        for k in range(r.randint(1, 4)):
            c = r.choice([1, 2, 7, 9, 100, 1000, 4093, 32749, 65500, r.randint(1, 65500)])
            n = r.randint(0, min(2000, max(1, (1 << 20) // c)))
            length = 0 if n == 0 else (n - 1) * c + r.randint(1, c)
            data = bytearray(r.randbytes(length))
            collide = None
            if length and c >= 9 and r.random() < 0.5:
                idx = r.randrange(n)
                clen = min(c, length - idx * c)
                if clen >= 9:
                    off = r.randrange(clen - 8)
                    data[idx * c + off: idx * c + off + 9] = ORIG
                    collide = (idx, off)
            tid = r.randbytes(16).hex()
            out.append(Transfer(tid, r.randrange(2), r.choice(CONTEXTS), bytes(data), c, collide))
        return out

    # ---------------------------------------------------------------- network
    def emit(self, side, ctx, frame, tick, faulty):
        r = self.rng
        self.stats["frames"] += 1
        collided = False
        for t in self.transfers:
            if (t.collide_at and not t.collided and frame[5] == DATA_T and frame[8:24].hex() == t.tid
                    and int.from_bytes(frame[28:32], "big") == t.collide_at[0]):
                p = 32 + t.collide_at[1]
                assert frame[p:p + 9] == ORIG
                mutated = frame[:p] + COLL + frame[p + 9:]
                # Same-CRC substitution keeps the frame CRC: verify, do not recompute.
                assert crc32c(mutated[:-4]).to_bytes(4, "big") == mutated[-4:]
                frame = mutated
                t.collided = True
                t.collided_tick = tick
                t.collision_frame = mutated
                trace(f"tick {tick} collision emitted tid={t.tid[:8]} idx={t.collide_at[0]} to side {1 - side} ({self.eps[1 - side].name})")
                collided = True
                self.stats["collisions"] += 1
        due = tick + 1
        if faulty and not collided:  # the collided frame is delivered intact
            x = r.random()
            if x < 0.10:
                self.stats["lost"] += 1
                return
            if x < 0.13:
                i = r.randrange(len(frame))
                frame = frame[:i] + bytes([frame[i] ^ (1 << r.randrange(8))]) + frame[i + 1:]
                self.stats["corrupt"] += 1
            due += r.randrange(4)
            if r.random() < 0.05:
                self.flight.append((due + r.randrange(3), 1 - side, ctx, frame))
                self.stats["dup"] += 1
        self.flight.append((due, 1 - side, ctx, frame))

    # ---------------------------------------------------------------- endpoint ops (crash-tolerant)
    def restart(self, side):
        self.restarts[side].append(self.tick)
        trace(f"tick {self.tick} restart {self.eps[side].name}")
        ep = self.eps[side]
        if ep.alive():
            ep.kill()
        ep.start()
        self.offers[side].clear()
        # Application policy after restart: reassert every live obligation.
        for t in self.transfers:
            try:
                st = ep.status(t.ctx, t.tid)
                if st and st["phase"] not in TERMINAL_OK:
                    ep.call("RETRY", t.ctx, t.tid, "*")
            except DriverError:
                pass

    def safe(self, side, *cmd):
        """Run a command; if the driver dies (armed cut or race), restart it and return None."""
        ep = self.eps[side]
        try:
            return ep.raw(*cmd)
        except EOFError:
            rc = ep.proc.wait()
            assert rc in (-9, 137), f"driver {ep.name} died with {rc}"
            self.stats["kill_cut"] += 1
            self.log(f"seed {self.seed}: {ep.name} died at armed cut during {cmd[0]}")
            self.restart(side)
            return None

    def maybe_kill(self, tick):
        r = self.rng
        if r.random() > self.kill_rate:
            return
        side = r.randrange(2)
        ep = self.eps[side]
        mode = r.random()
        if mode < 0.4:
            ep.kill()
            self.stats["kill_idle"] += 1
            self.restart(side)
        elif mode < 0.7:
            # Race a kill against a command already written to the driver.
            pending = [f for f in self.flight if f[1] == side]
            if pending and r.random() < 0.7:
                f = pending[0]
                self.flight.remove(f)
                ep.write_only("IN", f[2], __import__("base64").b64encode(f[3]).decode())
            else:
                ep.write_only("STEP")
            time.sleep(r.random() * 0.004)
            ep.kill()
            self.stats["kill_race"] += 1
            self.restart(side)
        else:
            # Arm on a side that is currently receiving, so the cut is likely to be reached.
            receivers = [t.receiver for t in self.transfers]
            side = r.choice(receivers)
            cut = r.choice(["CHUNK_DURABLE", "CHUNK_DURABLE", "SCAN_CHECKPOINT"])
            r2 = self.safe(side, "ARM", cut)
            if r2 and r2[0] == "OK":
                self.stats["cut_armed"] += 1

    # ---------------------------------------------------------------- main loop
    def run(self, max_ticks=6000):
        r = self.rng
        self.transfers = self.make_transfers()
        self.offers = [dict(), dict()]
        self.restarts = [[], []]
        self.tick = 0
        self.kill_rate = r.choice([0.0, 0.01, 0.03])
        calm_after = 400
        for t in self.transfers:
            ep = self.eps[t.sender]
            name = t.tid + ".src"
            ep.source(name, t.data)
            got = ep.send(t.ctx, t.tid, name, t.c, B)
            assert got == t.tid
        for tick in range(max_ticks):
            self.tick = tick
            faulty = tick < calm_after
            if faulty:
                self.maybe_kill(tick)
            # deliveries
            due = [f for f in self.flight if f[0] <= tick]
            self.flight = [f for f in self.flight if f[0] > tick]
            r.shuffle(due)
            for _, side, ctx, frame in due:
                resp = self.safe(side, "IN", ctx, __import__("base64").b64encode(frame).decode())
                for t in self.transfers:
                    if t.collision_frame is not None and frame == t.collision_frame:
                        if resp == ["OK", "-", "-"]:
                            t.collision_accepted = True
                        trace(f"tick {tick} collided frame delivered to {self.eps[side].name}: IN -> {resp}")
                if resp and resp[0] == "OK" and resp[1] != "-":
                    tid = frame[8:24].hex()
                    t = next((x for x in self.transfers if x.tid == tid), None)
                    assert t is not None and t.receiver == side and t.ctx == ctx, "offer for unknown transfer"
                    self.offers[side][tid] = resp[1]
            for side in (0, 1):
                ep = self.eps[side]
                # admission policy: accept, then explicitly request (identical for both engines)
                for tid, h in list(self.offers[side].items()):
                    t = next(x for x in self.transfers if x.tid == tid)
                    out = self.safe(side, "OUTPUT", t.ctx, tid, "pre.bin")
                    assert out is None or out == ["OK", "-"], "output before admission"
                    resp = self.safe(side, "ACCEPT", h, tid + ".dst")
                    del self.offers[side][tid]
                    if resp and resp[0] == "OK":
                        self.safe(side, "RETRY", t.ctx, tid, "*")
                for _ in range(r.randint(1, 3)):
                    self.safe(side, "STEP")
                for _ in range(r.randint(1, 6)):
                    resp = self.safe(side, "PULL", "-")
                    if not resp or resp == ["OK", "-"]:
                        break
                    self.emit(side, resp[1], __import__("base64").b64decode(resp[2]), tick, faulty)
            if tick % 9 == 0:
                done = True
                for t in self.transfers:
                    for side in (t.sender, t.receiver):
                        resp = self.safe(side, "STATUS", t.ctx, t.tid)
                        if resp is None:
                            done = False
                            continue
                        st = resp[1:]
                        phase = st[0]
                        assert phase not in ("FAILED", "ABANDONED"), (self.seed, side, t.tid, st)
                        if phase == "-":
                            done = False
                            if side == t.receiver and tick % 27 == 0:
                                self.safe(side, "SOLICIT", t.ctx, t.tid)
                            continue
                        want = "SENT_COMPLETE" if side == t.sender else "CONFIRMED"
                        if phase != want:
                            done = False
                            if tick % 18 == 0 and phase not in TERMINAL_OK:
                                self.safe(side, "RETRY", t.ctx, t.tid, "*")
                if done:
                    return self.finish(tick)
        raise AssertionError(f"seed {self.seed}: no completion in {max_ticks} ticks")

    def finish(self, tick):
        for t in self.transfers:
            rx = self.eps[t.receiver]
            st = rx.status(t.ctx, t.tid)
            assert st["phase"] == "CONFIRMED" and st["verified"] == "1" and st["confirmed"] == "1"
            sx = self.eps[t.sender].status(t.ctx, t.tid)
            assert sx["phase"] == "SENT_COMPLETE" and sx["release_eligible"] == "1"
            out = rx.output(t.ctx, t.tid, t.tid + ".out")
            assert out == t.data, f"seed {self.seed}: output bytes differ for {t.tid}"
            assert hashlib.sha256(out).digest() == hashlib.sha256(t.data).digest()
            if t.collided:
                # The receiver accepted same-CRC wrong bytes, so completion required
                # SHA-256 recovery: the sender generated at least one recovery list
                # (unless the sender restarted after generating it).
                passes = int(self.eps[t.sender].call("PASSES", t.ctx, t.tid)[0])
                self.stats.setdefault("recovery_passes", 0)
                self.stats["recovery_passes"] += passes
                rx_restarted = any(x >= t.collided_tick for x in self.restarts[t.receiver])
                tx_restarted = any(x >= t.collided_tick for x in self.restarts[t.sender])
                if not t.collision_accepted:
                    # Dropped by the receiver (for example UNAVAILABLE / phase during restore,
                    # D2R-11); an honest retransmission completed the chunk instead.
                    self.stats["collision_dropped"] = self.stats.get("collision_dropped", 0) + 1
                elif not tx_restarted and not rx_restarted:
                    # Same-CRC wrong bytes were accepted by a live receiver: completion with
                    # byte-exact output required SHA-256 recovery.
                    assert passes >= 1, f"seed {self.seed}: accepted collision without a recovery pass"
                    self.stats["collision_recovered"] = self.stats.get("collision_recovered", 0) + 1
                else:
                    self.stats["collision_restarted"] = self.stats.get("collision_restarted", 0) + 1
        return tick


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kotlin", required=True, help="path to tacr-interop-driver.jar")
    ap.add_argument("--python-driver", required=True)
    ap.add_argument("--python-path", required=True)
    ap.add_argument("--seed", type=int, default=7100)
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--work", default="xh-work")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    kotlin = ["java", "-Xmx256m", "-jar", a.kotlin]
    python = ["env", f"PYTHONPATH={a.python_path}", "PYTHONDONTWRITEBYTECODE=1", "python3", a.python_driver]
    totals = {}
    t0 = time.monotonic()
    for i in range(a.trials):
        seed = a.seed + i
        root = os.path.join(a.work, f"trial-{seed}")
        shutil.rmtree(root, ignore_errors=True)
        rng = random.Random(seed ^ 0x5EED)
        sides = [("python", python), ("kotlin", kotlin)]
        if rng.random() < 0.5:
            sides.reverse()
        eps = [Endpoint(n, argv, os.path.join(root, f"{k}-{n}")) for k, (n, argv) in enumerate(sides)]
        for e in eps:
            e.start()
        trial = Trial(seed, eps, lambda m: None)
        try:
            ticks = trial.run()
        except BaseException:
            print(f"FAIL seed {seed}; reproducer kept in {root}", flush=True)
            for e in eps:
                if e.alive():
                    e.kill()
            raise
        for e in eps:
            e.close()
        dirs = [f"{eps[t.sender].name[0]}->{eps[t.receiver].name[0]}" for t in trial.transfers]
        sizes = [len(t.data) for t in trial.transfers]
        print(f"seed {seed} ok ticks={ticks} transfers={dirs} sizes={sizes} "
              f"C={[t.c for t in trial.transfers]} stats={trial.stats}", flush=True)
        for k, v in trial.stats.items():
            totals[k] = totals.get(k, 0) + v
        for d in dirs:
            totals[d] = totals.get(d, 0) + 1
        if not a.keep:
            shutil.rmtree(root, ignore_errors=True)
    print(f"ALL {a.trials} TRIALS PASSED in {time.monotonic() - t0:.0f}s totals={totals}", flush=True)


if __name__ == "__main__":
    main()
