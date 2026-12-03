"""Run a deterministic TACR wire exchange between independent Linux processes."""

import argparse
from base64 import b64decode, b64encode
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import random
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from time import monotonic

from wire_observer import WireObserver

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FIXTURES = REPO / "spec/v1/test-vectors"
CONTEXT = "m6"
CAP = 65536
TIMEOUT = 20
CONTROL_MAX = 2 * 1024 * 1024

MANIFEST, REQUEST_MANIFEST, DATA, REQUEST_DATA, REQUEST_RECOVERY, RECOVERY, COMPLETE, ACK = range(1, 9)
COLLISION_ORIGINAL = bytes.fromhex("616263646566676869")
COLLISION_MODIFIED = bytes.fromhex("6062636465ca087951")


def b64(raw):
    return b64encode(raw).decode("ascii")


def raw64(data):
    return b64decode(data, validate=True)


class DriverError(RuntimeError):
    pass


class DriverDied(DriverError):
    pass


def ready(fd, writing, deadline):
    remaining = max(0, deadline - monotonic())
    readable, writable, _ = select.select([] if writing else [fd], [fd] if writing else [], [], remaining)
    if not (readable or writable):
        raise DriverError("driver control timeout")


@dataclass(frozen=True)
class Status:
    phase: str
    paused: str
    validated: str
    count: int
    budget: int
    progress: int
    verified: bool
    confirmed: bool
    reason: str
    release: bool

    @classmethod
    def read(cls, fields):
        if fields == ("-",):
            return None
        phase, paused, validated, count, budget, progress, verified, confirmed, reason, release = fields
        return cls(phase, paused, validated, int(count), int(budget), int(progress),
                   verified == "1", confirmed == "1", reason, release == "1")


class Endpoint:
    def __init__(self, name, command, root, trace):
        self.name = name
        self.command = command
        self.root = root
        self.trace = trace
        self.process = None
        self.incarnation = 0
        self.inbox = bytearray()
        self.root.mkdir()
        (self.root / "source").mkdir()

    def start(self, cap=CAP):
        if self.process is not None:
            raise DriverError("endpoint already running")
        self.incarnation += 1
        self.inbox.clear()
        args = [*self.command, str(self.root), "--frame", str(cap)]
        self.trace("start", endpoint=self.name, args=args, incarnation=self.incarnation)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO / "implementations/python")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        stderr = self.root / f"stderr-{self.incarnation}.log"
        with stderr.open("wb") as log:
            self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=log, env=env, bufsize=0)
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)
        line = self.read_line(monotonic() + TIMEOUT)
        if line != "READY\t1":
            raise DriverError(f"{self.name} did not acknowledge driver contract v1: {line!r}")
        self.trace("ready", endpoint=self.name, incarnation=self.incarnation, pid=self.process.pid)

    def read_line(self, deadline):
        fd = self.process.stdout.fileno()
        while b"\n" not in self.inbox:
            ready(fd, False, deadline)
            chunk = os.read(fd, 65536)
            if not chunk:
                status = self.process.wait(timeout=TIMEOUT)
                self.trace("eof", endpoint=self.name, status=status)
                raise DriverDied(f"{self.name} exited with {status}")
            self.inbox.extend(chunk)
            if len(self.inbox) > CONTROL_MAX:
                raise DriverError("oversized driver response")
        newline = self.inbox.index(b"\n")
        line = self.inbox[:newline].decode("utf-8")
        del self.inbox[:newline + 1]
        return line

    def request(self, *args):
        request = "\t".join(map(str, args))
        if "\n" in request or "\r" in request:
            raise ValueError("control request contains a newline")
        self.trace("request", endpoint=self.name, control=request)
        data = memoryview((request + "\n").encode("utf-8"))
        deadline = monotonic() + TIMEOUT
        fd = self.process.stdin.fileno()
        while data:
            ready(fd, True, deadline)
            data = data[os.write(fd, data):]
        response = self.read_line(deadline)
        self.trace("response", endpoint=self.name, control=response)
        kind, *fields = response.split("\t")
        if kind not in {"OK", "ERR"}:
            raise DriverError(f"unknown response: {response}")
        return kind, tuple(fields)

    def call(self, *args):
        kind, fields = self.request(*args)
        if kind != "OK":
            raise DriverError(f"{self.name} refused {args[0]}: {fields}")
        return fields

    def stop(self, *, abrupt=False):
        if self.process is None:
            return
        try:
            if self.process.poll() is None:
                if abrupt:
                    self.trace("kill", endpoint=self.name, pid=self.process.pid, signal="SIGKILL")
                    self.process.send_signal(signal.SIGKILL)
                else:
                    self.call("CLOSE")
            self.process.wait(timeout=TIMEOUT)
            if not abrupt and self.process.returncode != 0:
                raise DriverError(f"{self.name} did not close cleanly: {self.process.returncode}")
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=TIMEOUT)
            self.trace("exit", endpoint=self.name, code=self.process.returncode)
            self.process.stdin.close()
            self.process.stdout.close()
            self.process = None

    def restart(self, cap=CAP):
        self.stop(abrupt=True)
        self.start(cap)

    def put(self, name, data):
        (self.root / "source" / name).write_bytes(data)
        digest = sha256(data).hexdigest()
        inputs = self.root.parent / "inputs"
        inputs.mkdir(exist_ok=True)
        if not (inputs / digest).exists():
            (inputs / digest).write_bytes(data)
        self.trace("source", endpoint=self.name, name=name, bytes=len(data), sha256=digest)

    def remove_source(self, name):
        (self.root / "source" / name).unlink()
        self.trace("remove_source", endpoint=self.name, name=name)

    def status(self, identifier):
        return Status.read(self.call("STATUS", CONTEXT, identifier))

    def missing(self, identifier):
        fields = self.call("MISSING", CONTEXT, identifier)
        return [] if fields == ("-",) else list(map(int, fields[0].split(",")))

    def pull(self):
        fields = self.call("PULL", CONTEXT)
        if fields == ("-",):
            return None
        context, frame = fields
        if context != CONTEXT:
            raise DriverError(f"wrong routing context {context!r}")
        return raw64(frame)

    def receive(self, frame):
        return self.call("IN", CONTEXT, b64(frame))

    def send(self, identifier, name, size, budget):
        assert self.call("SEND", CONTEXT, identifier, name, size, budget) == (identifier,)

    def retry(self, identifier, selection="*"):
        self.call("RETRY", CONTEXT, identifier, selection)

    def accept(self, handle, identifier):
        self.call("ACCEPT", handle, identifier)

    def drain(self, bound=10000):
        for _ in range(bound):
            if self.call("STEP") == ("0",):
                return
        raise AssertionError(f"work did not quiesce for {self.name}")

    def verify_output(self, identifier, data):
        self.check_output_file(identifier, data, len(data), sha256(data).digest())

    def check_output_file(self, identifier, expected, length, digest):
        name = identifier + ".bin"
        if self.call("OUTPUT", CONTEXT, identifier, name) != (str(length),):
            raise AssertionError(f"{self.name} did not export verified output")
        actual = (self.root / "export" / name).read_bytes()
        assert actual == expected, (self.name, "output bytes")
        assert sha256(actual).digest() == digest, (self.name, "output digest")


class Case:
    def __init__(self, artifacts, name, python_command, peer_command, *, keep=False):
        self.directory = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=artifacts))
        self.log = (self.directory / "trace.jsonl").open("w", encoding="utf-8", buffering=65536)
        self.sequence = 0
        self.keep = keep
        self.endpoints = [
            Endpoint("python", python_command, self.directory / "python", self.event),
            Endpoint("peer", peer_command, self.directory / "peer", self.event),
        ]

    def event(self, event, **fields):
        self.sequence += 1
        self.log.write(json.dumps({"n": self.sequence, "event": event, **fields}) + "\n")

    def __enter__(self):
        try:
            for endpoint in self.endpoints:
                endpoint.start()
        except BaseException:
            self.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, kind, error, traceback):
        cleanup_error = None
        for endpoint in self.endpoints:
            try:
                endpoint.stop(abrupt=kind is not None)
            except Exception as caught:
                cleanup_error = caught
        if error or cleanup_error:
            self.event("failure", message=str(error or cleanup_error))
        self.log.close()
        if not (error or cleanup_error or self.keep):
            shutil.rmtree(self.directory)
        if error or cleanup_error:
            print(f"Preserved reproducer: {self.directory}", file=sys.stderr)
        if not error and cleanup_error:
            raise cleanup_error


@dataclass(frozen=True)
class Transfer:
    identifier: str
    sender: int
    data: bytes
    chunk: int
    budget: int = 384

    @property
    def receiver(self):
        return 1 - self.sender

    @property
    def name(self):
        return self.identifier + ".bin"


@dataclass(frozen=True)
class Packet:
    arrives: int
    side: int
    path: str
    frame: bytes


class Network:
    """Schedule raw bytes and record each deliberate transport intervention."""

    def __init__(self, case, rng):
        self.case = case
        self.rng = rng
        self.flight = []
        self.collided = False
        self.delivered = {}
        self.dropped = {}
        self.mutated = {}

    def emit(self, side, frame, tick, *, fault=False, directed=False, collision=False, blocked=False):
        kind = frame[5]
        path = "relay" if tick % 2 else "direct"
        arriving = tick
        original = frame
        if blocked:
            disposition = "interrupted"
        elif directed and self.dropped.get(kind, 0) == 0:
            disposition = "lost"
        elif fault:
            disposition = self.rng.choice(("lost", "copy", "corrupt", "deliver", "deliver", "deliver"))
            arriving += self.rng.randrange(5)
        else:
            disposition = "deliver"
        if directed and disposition == "deliver" and self.mutated.get(kind, 0) == 0:
            disposition = "corrupt"
        if disposition in {"lost", "interrupted"}:
            self.dropped[kind] = self.dropped.get(kind, 0) + 1
        else:
            if disposition == "corrupt":
                index = self.rng.randrange(len(frame))
                frame = frame[:index] + bytes([frame[index] ^ 1]) + frame[index + 1:]
                self.mutated[kind] = self.mutated.get(kind, 0) + 1
            elif (collision and kind == DATA and not self.collided and
                  frame[28:32] == bytes(4) and frame[32:41] == COLLISION_ORIGINAL):
                frame = frame[:32] + COLLISION_MODIFIED + frame[41:]
                self.collided = True
                disposition = "crc32c-collision"
            if directed:
                arriving += 1 + (path == "relay")
            self.flight.append(Packet(arriving, 1 - side, path, frame))
            if disposition == "copy" or directed and disposition != "corrupt":
                self.flight.append(Packet(arriving + 1, 1 - side, path, frame))
        self.case.event("handoff", side=side, tick=tick, path=path, fault=disposition,
                        frame=b64(original), delivered=b64(frame), due=arriving)

    def arrivals(self, tick, *, shuffle=False):
        due = [p for p in self.flight if p.arrives <= tick]
        self.flight = [p for p in self.flight if p.arrives > tick]
        if shuffle:
            self.rng.shuffle(due)
        for packet in due:
            self.case.event("delivery", side=packet.side, tick=tick, path=packet.path,
                            frame=b64(packet.frame))
            kind = packet.frame[5]
            self.delivered[kind] = self.delivered.get(kind, 0) + 1
            yield packet


def identifier(seed, index=0):
    return sha256(f"tacr-m6:{seed}:{index}".encode()).hexdigest()[:32]


def exchange(case, transfers, seed, *, fault=False, directed=False, collide=False, restart=False,
             selection=False, max_ticks=10000):
    rng = random.Random(seed)
    case.event("seed", seed=seed, directed=directed, randomized=fault)
    net = Network(case, rng)
    endpoints = case.endpoints
    offers = {}
    verify_wait = set()
    authorized = [{}, {}]
    reached_recovery = set()
    interrupted_recovery = set()
    by_id = {t.identifier: t for t in transfers}
    observer = WireObserver(transfers)
    for t in transfers:
        sender = endpoints[t.sender]
        sender.put(t.name, t.data)
        sender.send(t.identifier, t.name, t.chunk, t.budget)
    for tick in range(max_ticks):
        if restart and tick in {4, 9, 16}:
            ports = {4: (0,), 9: (1,), 16: (0, 1)}[tick]
            for side in ports:
                endpoints[side].restart()
                authorized[side].clear()
                offers = {k: v for k, v in offers.items() if k[0] != side}
        for side, endpoint in enumerate(endpoints):
            for t in transfers:
                status = endpoint.status(t.identifier)
                if t.receiver == side and status and status.phase == "WAIT_RECOVERY":
                    reached_recovery.add(t.identifier)
                if (restart and collide and t.receiver == side and status
                        and status.phase == "SCAN_RECOVERY"
                        and t.identifier not in interrupted_recovery):
                    endpoint.restart()
                    authorized[side].clear()
                    offers = {k: v for k, v in offers.items() if k[0] != side}
                    interrupted_recovery.add(t.identifier)
                    status = endpoint.status(t.identifier)
                if t.receiver == side and status is not None and not status.verified:
                    assert endpoint.call("OUTPUT", CONTEXT, t.identifier, "unverified") == ("-",)
                if status is not None and status.phase in {"FAILED", "ABANDONED"}:
                    raise AssertionError((side, t.identifier, status))
                if tick % 7 == 0:
                    if status is None and t.receiver == side and (side, t.identifier) not in offers:
                        endpoint.call("SOLICIT", CONTEXT, t.identifier)
                    elif (status is not None and status.paused == "-" and status.phase not in {
                          "SENT_COMPLETE", "CONFIRMED", "VERIFIED_UNCONFIRMED_EXPIRED"
                      }):
                        if selection and status.phase in {"RECEIVING", "REPAIR"}:
                            missing = endpoint.missing(t.identifier)
                            chosen = [i for i in missing if (i + tick) % 3 != 0] if missing else []
                            endpoint.retry(t.identifier, ",".join(map(str, chosen)) or "-")
                        else:
                            endpoint.retry(t.identifier)
                pending_offer = offers.pop((side, t.identifier), None)
                if pending_offer is not None:
                    assert endpoint.call("OUTPUT", CONTEXT, t.identifier, "unverified") == ("-",)
                    endpoint.accept(pending_offer, t.identifier)
                    verify_wait.add(t.identifier)
            endpoint.call("STEP")
            frame = endpoint.pull()
            if frame is not None:
                observer.inspect(frame, side)
                kind = frame[5]
                key = frame[8:24].hex()
                if kind in {MANIFEST, REQUEST_DATA, REQUEST_RECOVERY, RECOVERY, COMPLETE, ACK}:
                    at_handoff = endpoint.status(key)
                    allowed = {
                        MANIFEST: {"OFFERED"},
                        REQUEST_DATA: {"RECEIVING", "REPAIR"},
                        REQUEST_RECOVERY: {"WAIT_RECOVERY"},
                        RECOVERY: {"OFFERED"},
                        COMPLETE: {"VERIFIED", "VERIFIED_UNCONFIRMED_EXPIRED", "CONFIRMED"},
                        ACK: {"SENT_COMPLETE"},
                    }
                    assert at_handoff is not None and at_handoff.phase in allowed[kind], (
                        "control handoff from ineligible phase", kind, at_handoff
                    )
                if kind == DATA:
                    outgoing_id = frame[8:24].hex()
                    index = int.from_bytes(frame[28:32], "big")
                    transfer = by_id.get(outgoing_id)
                    assert transfer is not None and index * transfer.chunk < len(transfer.data), (
                        "invalid outgoing DATA index", side, outgoing_id, index
                    )
                    mask = authorized[side].get(outgoing_id, 0)
                    assert mask & (1 << index), (
                        "DATA without a delivered request", side, outgoing_id, index
                    )
                    authorized[side][outgoing_id] = mask ^ (1 << index)
                net.emit(side, frame, tick, fault=fault and tick < 20, directed=directed,
                         collision=collide, blocked=restart and 5 <= tick <= 8)
        for packet in net.arrivals(tick, shuffle=fault or directed):
            handle, diagnostic = endpoints[packet.side].receive(packet.frame)
            if not (fault or directed or restart or collide):
                # A well-formed late frame may be ineligible after a state
                # transition. No wire conformance diagnostic is expected.
                assert diagnostic.upper() in {"-", "PHASE", "UNKNOWN"}, (
                    "clean delivery rejected", diagnostic, packet.frame[5], packet.side
                )
            if diagnostic == "-" and packet.frame[5] == REQUEST_DATA:
                requested_id = packet.frame[8:24].hex()
                assert requested_id in by_id
                queue = authorized[packet.side]
                queue[requested_id] = queue.get(requested_id, 0) | int.from_bytes(packet.frame[28:-4], "little")
            if handle != "-":
                transfer_id = packet.frame[8:24].hex()
                assert transfer_id in by_id and by_id[transfer_id].receiver == packet.side
                offers[packet.side, transfer_id] = handle
        if tick % 3 == 0:
            if all((endpoints[t.receiver].status(t.identifier) is not None and
                    endpoints[t.receiver].status(t.identifier).confirmed)
                   for t in transfers):
                break
    else:
        raise AssertionError(f"exchange failed to confirm, seed {seed}")
    for t in transfers:
        sender_status = endpoints[t.sender].status(t.identifier)
        receiver_status = endpoints[t.receiver].status(t.identifier)
        assert sender_status.phase == "SENT_COMPLETE" and sender_status.release
        assert receiver_status.phase == "CONFIRMED" and receiver_status.verified
        endpoints[t.receiver].verify_output(t.identifier, t.data)
        assert t.identifier in verify_wait
    if collide:
        assert net.collided and reached_recovery, "a collision must reach SHA-256 recovery"
        if restart:
            assert interrupted_recovery, "recovery must be interrupted in SCAN_RECOVERY"
    if directed:
        assert set(net.dropped) == set(range(1, 9)), net.dropped
        assert set(net.mutated) == set(range(1, 9)), net.mutated
    return tick + 1


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--kotlin-command", help="direct JVM launch command before ROOT and --frame")
    choice.add_argument("--loopback", action="store_true", help="harness development only")
    parser.add_argument("--artifacts", type=Path, default=REPO / ".work/m6")
    parser.add_argument("--keep", action="store_true", help="retain successful traces and native storage")
    parser.add_argument("--random", type=int, default=100, help="seeded trials per direction")
    parser.add_argument("--seed", type=int, default=631000)
    parser.add_argument("--only", choices=("directed", "random", "fixtures", "invalid", "benchmark"))
    args = parser.parse_args()
    args.artifacts.mkdir(parents=True, exist_ok=True)
    python = [sys.executable, str(HERE / "python_driver.py")]
    peer = python if args.loopback else shlex.split(args.kotlin_command)
    provenance = {
        "mode": "loopback" if args.loopback else "cross-language",
        "python_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO, text=True
        ).strip(),
        "python_dirty": bool(subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO, text=True
        ).strip()),
    }
    if "-jar" in peer:
        jar = Path(peer[peer.index("-jar") + 1])
        with jar.open("rb") as source:
            provenance["jar_sha256"] = file_digest(source, "sha256").hexdigest()

    def new_case(name):
        case = Case(args.artifacts, name, python, peer, keep=args.keep)
        case.event("provenance", **provenance)
        return case

    if args.only in (None, "directed"):
        for direction in range(2):
            ordinary = [
                Transfer(identifier(10, 0), direction, b"", 17),
                Transfer(identifier(10, 1), direction, b"xyz", 5),
                Transfer(identifier(10, 2), 1 - direction, bytes(range(239)), 37),
            ]
            with new_case(f"simultaneous-{direction}") as case:
                exchange(case, ordinary, 10, selection=True)
            for size, chunk, label in ((1048576, 513, "baseline"), (2 * 1048576, 65500, "larger")):
                data = (bytes(range(256)) * ((size + 255) // 256))[:size]
                with new_case(f"{label}-{direction}") as case:
                    exchange(case, [Transfer(identifier(size), direction, data, chunk, CAP)], size)
            with new_case(f"collision-{direction}") as case:
                data = COLLISION_ORIGINAL + bytes(range(32))
                t = Transfer(identifier(33), direction, data, 9)
                exchange(case, [t], 33, directed=True, collide=True, restart=True, selection=True)
        from lifecycle import additional
        additional(new_case)
        print("Directed exchange passed", flush=True)
    if args.only in (None, "fixtures"):
        from lifecycle import fixtures
        fixtures(new_case)
        print("Directed lifecycle fixtures passed", flush=True)
    if args.only in (None, "invalid"):
        from lifecycle import invalid_fixtures
        invalid_fixtures(new_case)
        print("Invalid-message fixtures passed", flush=True)
    if args.only in (None, "random"):
        for direction in range(2):
            for seed in range(args.seed, args.seed + args.random):
                rng = random.Random(seed)
                chunk = rng.randrange(1, 40)
                data = rng.randbytes(rng.randrange(chunk * 9 + 1))
                transfer = Transfer(identifier(seed), direction, data, chunk)
                with new_case(f"random-{direction}-{seed}") as case:
                    exchange(case, [transfer], seed, fault=True, restart=seed % 8 == 0, selection=True)
            print(f"Seeded direction {direction} passed {args.random} trials", flush=True)
    if args.only == "benchmark":
        from lifecycle import benchmark
        benchmark(new_case)
