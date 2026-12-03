"""Directed native endpoint traces and matched desktop measurements."""

from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from time import monotonic

from harness import (
    ACK, CAP, COMPLETE, CONTEXT, DATA, FIXTURES, REQUEST_DATA, DriverDied,
    Transfer, b64, identifier,
)


def load(name):
    return json.loads((FIXTURES / (name + ".json")).read_text())


WIRE = load("wire-messages")
VECTORS = {row["name"]: bytes.fromhex(row["frame_hex"]) for row in WIRE["vectors"]}
BAD = {row["name"]: bytes.fromhex(row["frame_hex"]) for row in load("invalid-messages")["vectors"]}
SOURCE = {name: bytes.fromhex(raw) for name, raw in WIRE["sources"].items()}
SHAPES = {row["name"]: row["expected"] for row in WIRE["vectors"] if row["manifest"] is None}


def manifest_id(name):
    return VECTORS[name][8:24].hex()


def send_fixture(sender, name):
    identity = manifest_id(name)
    geometry = SHAPES[name]
    sender.put(identity, SOURCE[name])
    sender.send(identity, identity, geometry["C"], geometry["B"])
    sender.drain()
    return identity


def accept_wire(receiver, frame, identity):
    handle, reason = receiver.receive(frame)
    assert handle != "-" and reason == "-", (handle, reason)
    receiver.accept(handle, identity)


def assert_empty_output(endpoint, identity):
    assert endpoint.call("OUTPUT", CONTEXT, identity, "unauthorized") == ("-",)


def assert_no_allocated_destination(endpoint):
    database = endpoint.root / "state.db"
    if database.is_file():
        connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            assert connection.execute("SELECT count(*) FROM destinations").fetchone() == (0,)
        finally:
            connection.close()
    else:
        assert not any(path.is_file() for path in (endpoint.root / "destination").glob("*"))


def stored_bytes(endpoint, identity, offset, length):
    database = endpoint.root / "state.db"
    if not database.is_file():
        with (endpoint.root / "destination" / identity).open("rb") as source:
            source.seek(offset)
            return source.read(length)
    connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row, = connection.execute(
            "SELECT d.rowid FROM destinations d JOIN records r ON d.binding = r.binding "
            "WHERE r.context = ? AND r.id = ?", (CONTEXT, bytes.fromhex(identity))
        ).fetchone()
        with connection.blobopen("destinations", "data", row, readonly=True) as blob:
            blob.seek(offset)
            return blob.read(length)
    finally:
        connection.close()


def mask_indexes(frame):
    assert frame[5] == REQUEST_DATA
    mask = int.from_bytes(frame[28:-4], "little")
    return [i for i in range(mask.bit_length()) if (mask >> i) & 1]


def event_diagnostics(result):
    return {field.upper() for field in result if field != "-"}


class FixtureTrace:
    def __init__(self, case, subject):
        self.case = case
        self.subject = case.endpoints[subject]
        self.other = case.endpoints[1 - subject]
        self.identity = manifest_id("manifest")
        self.current_manifest = None
        self.handles = {}
        self.handle_manifest = {}
        self.notified = 0
        self.live_handle = None
        self.cap = CAP
        self.crashed = False
        self.terminal_source = False
        self.expected_data = set()
        self.handed_off_data = set()
        self.requested_data = set()

    def receive(self, name):
        frame = (VECTORS | BAD)[name]
        self.identity = frame[8:24].hex()
        handle, diagnostic = self.subject.receive(frame)
        if frame[5] == REQUEST_DATA and diagnostic == "-":
            self.last_request = mask_indexes(frame)
            self.requested_data.update(self.last_request)
        if handle != "-":
            label = "h" + str(len(self.handles) + 1)
            self.handles[label] = handle
            self.handle_manifest[label] = name
            self.notified += 1
            self.live_handle = label
        return diagnostic

    def pull(self):
        frame = self.subject.pull()
        if frame is not None and frame[5] == DATA:
            index = int.from_bytes(frame[28:32], "big")
            assert index in self.requested_data, ("DATA without fixture request", index)
            self.requested_data.remove(index)
            self.handed_off_data.add(index)
        return frame

    def setup(self, step):
        name = step["manifest"]
        self.current_manifest = name
        if step["role"] == "sender":
            self.identity = send_fixture(self.subject, name)
            return
        self.identity = send_fixture(self.other, name)
        raw = self.other.pull()
        assert raw == VECTORS[name], (name, "peer generated different manifest")
        accept_wire(self.subject, raw, self.identity)
        phase = step["phase"]
        if phase == "VERIFIED":
            for index in range(self.subject.status(self.identity).count):
                self.receive("data_" + str(index))
            self.subject.drain()
        elif phase == "REPAIR":
            # Send real fixture bytes for every setup slot and induce recovery
            # with the same-CRC collision, then damage and restore to obtain
            # the exact requested sparse durable repair state.
            for frame in ("collision_data_0", "data_1", "data_2"):
                self.receive(frame)
            self.subject.drain()
            self.receive("recovery_manifest")
            self.subject.drain()
            if 0 in step["validated"]:
                self.receive("data_0")
            if 1 not in step["validated"] or 2 not in step["validated"]:
                removed = next(i for i in (1, 2) if i not in step["validated"])
                self.damage(removed, bytes([SOURCE[name][removed * 9] ^ 1]))
                self.restore()
        else:
            for index in step.get("validated", ()):
                self.receive("data_" + str(index))

    def damage(self, index, raw):
        offset = index * SHAPES[self.current_manifest]["C"]
        self.subject.call("DAMAGE", CONTEXT, self.identity, offset, b64(raw))

    def restore(self):
        self.subject.restart(self.cap)
        self.crashed = False
        self.live_handle = None
        self.requested_data.clear()
        for _ in range(3000):
            status = self.subject.status(self.identity)
            if status is None or status.paused != "RESTORE":
                return
            self.subject.call("STEP")
        raise AssertionError("fixture restore did not finish")

    def run(self, step):
        op = step["op"]
        expected = step.get("expect", {})
        self.case.event("fixture_step", op=op, step=step)
        if "local_cap" in step:
            self.cap = step["local_cap"]
            if op != "restart":
                self.subject.call("LIMITS", self.cap, 16 * 1024**2)
        response = None
        if op == "setup":
            self.setup(step)
        elif op == "receive":
            if step.get("cut") == "interrupted_write":
                damage = step.get("damage")
                target = int.from_bytes(VECTORS[step["frame"]][28:32], "big")
                if damage is None:
                    affected = [i for i in step["affected"] if i != target]
                    damage = {"index": affected[0], "xor_first_byte": 1}
                index = damage["index"]
                chunk = (VECTORS[damage["source_from"]][32:-4] if "source_from" in damage
                         else bytes([SOURCE[self.current_manifest][index * 9] ^ damage["xor_first_byte"]]))
                self.damage(index, chunk)
                self.subject.call("ARM", "CHUNK_DURABLE")
                self.kill_on(lambda: self.receive(step["frame"]), expected)
                self.check_durable_data(step["frame"])
                return
            if step.get("cut") == "after_bytes_before_progress":
                self.subject.call("ARM", "CHUNK_DURABLE")
                self.kill_on(lambda: self.receive(step["frame"]), expected)
                self.check_durable_data(step["frame"])
                return
            response = self.receive(step["frame"])
        elif op == "accept":
            label = step["target"]
            handle = self.handles[label]
            status, fields = self.subject.request("ACCEPT", handle, self.identity)
            response = fields[0] if status == "ERR" else None
            if status == "OK":
                self.live_handle = None
                # Bind the manifest label to the admitted handle, not response metadata.
                self.current_manifest = self.handle_manifest[label]
        elif op == "expire":
            if "target" in step:
                self.subject.call("REJECT", self.handles[step["target"]])
                self.live_handle = None
            else:
                self.subject.call("EXPIRE", CONTEXT, self.identity)
        elif op == "restart":
            self.restore()
        elif op == "resume":
            self.subject.call("RESUME", CONTEXT, self.identity)
            self.subject.drain()
        elif op == "pull":
            response = self.pull()
        elif op == "retry":
            selection = step.get("selection")
            status = self.subject.status(self.identity)
            _, response = self.subject.request("RETRY", CONTEXT, self.identity, "*" if selection is None
                                              else ",".join(map(str, selection)) or "-")
            if response:
                assert status.phase in {"VERIFIED_UNCONFIRMED_EXPIRED", "CONFIRMED"}, response
        elif op == "work":
            if step.get("cut") == "before_repair_checkpoint":
                self.subject.call("ARM", "SCAN_CHECKPOINT")
                self.kill_on(self.subject.drain, expected)
                return
            self.subject.drain()
        elif op == "release":
            assert self.subject.status(self.identity).release
            self.subject.remove_source(self.identity)
            self.terminal_source = True
        elif op == "purge":
            self.subject.call("PURGE", CONTEXT, self.identity)
        elif op == "substitute_source":
            source = self.subject.root / "source" / self.identity
            raw = source.read_bytes()
            offset = step["index"] * SHAPES[self.current_manifest]["C"]
            replacement = VECTORS[step["source_from"]][32:-4]
            self.subject.put(self.identity, raw[:offset] + replacement + raw[offset + len(replacement):])
        elif op == "repeat":
            response = set()
            for _ in range(step["count"]):
                for name in step.get("inputs", [step.get("input")]):
                    self.receive(name)
                if "completed_recovery_passes" in expected:
                    self.subject.drain()
                for _ in range(step["pulls_per_input"]):
                    raw = self.pull()
                    if raw:
                        response.add(raw)
        else:
            raise AssertionError(op)
        self.check(expected, response)

    def check_durable_data(self, frame_name):
        frame = VECTORS[frame_name]
        index = int.from_bytes(frame[28:32], "big")
        geometry = SHAPES[self.current_manifest or "manifest"]
        chunk = frame[32:-4]
        actual = stored_bytes(self.subject, self.identity, index * geometry["C"], len(chunk))
        assert actual == chunk, ("target bytes were not durable at the cut", frame_name)

    def kill_on(self, operation, expected):
        self.check(expected, None)
        try:
            operation()
        except DriverDied:
            assert self.subject.process.returncode in {-9, 137}
            self.crashed = True
        else:
            raise AssertionError("driver did not terminate at named durable cut")

    def check(self, expected, response):
        status = self.subject.status(self.identity)
        for field, value in expected.items():
            if field == "frame":
                actual = VECTORS[value] if value is not None else None
                assert response == actual, (field, value, response)
            elif field == "request_indexes":
                assert mask_indexes(response) == value, (field, value, response)
            elif field == "handed_off_includes":
                assert {VECTORS[x] for x in value} <= response, (field, value)
            elif field == "validated":
                assert int(status.validated) == len(value), (field, value, status)
                if status.phase in {"RECEIVING", "REPAIR"}:
                    assert sorted(set(range(status.count)) - set(self.subject.missing(self.identity))) == value
            elif field == "destination":
                assert bool(status and status.phase != "FAILED") == value, (field, value, status)
                if not value:
                    assert_empty_output(self.subject, self.identity)
            elif field == "recognized":
                assert (status is not None) == value
            elif field == "offer":
                assert self.live_handle == value, (field, value, self.live_handle)
            elif field == "notifications":
                assert self.notified == value
            elif field == "manifest":
                # The trace established the exact frame at the peer handshake
                # and checks that limits and phase still refer to that shape.
                assert self.current_manifest == value
                assert status.budget == SHAPES[value]["B"]
            elif field == "missing":
                assert self.subject.missing(self.identity) == value, (field, value, status)
            elif field == "pending":
                # Check the live sender bitmap and the later actual DATA handoffs.
                assert getattr(self, "last_request", None) == value
                expected_pending = ",".join(map(str, value)) or "-"
                assert self.subject.call("PENDING", CONTEXT, self.identity) == (expected_pending,)
                self.expected_data.update(value)
            elif field == "reason":
                diagnostic = {"OFFER_CONFLICT": "MANIFEST_CONFLICT"}.get(response, response)
                assert value == diagnostic or (status and value == status.reason), (
                    field, value, response, status
                )
            elif field == "phase":
                assert status.phase == value, (field, value, status)
            elif field == "verified":
                assert status.verified == value
                if value:
                    self.subject.verify_output(self.identity, SOURCE[self.current_manifest or "manifest"])
            elif field == "release_eligible":
                assert status.release == value
            elif field == "source_available":
                assert (not self.terminal_source) == value
            elif field == "paused":
                assert status.paused == ("-" if value is None else value.upper()), status
            elif field == "B":
                assert status.budget == value
            elif field == "completed_recovery_passes":
                reply, parts = self.subject.request("PASSES", CONTEXT, self.identity)
                assert reply == "OK" and parts == (str(value),), (field, value, reply, parts)
            else:
                raise AssertionError(field)


def fixtures(new_case):
    for side in range(2):
        for group in ("transfer-scenarios", "recovery-scenarios"):
            for scenario in load(group)["scenarios"]:
                with new_case(f"fixture-{side}-{scenario['name']}") as case:
                    trace = FixtureTrace(case, side)
                    for step in scenario["steps"]:
                        trace.run(step)
                    assert trace.expected_data <= trace.handed_off_data, (
                        "pending indexes did not reach DATA handoff", trace.expected_data,
                        trace.handed_off_data
                    )



def invalid_fixtures(new_case):
    """Run all invalid frames through the native endpoint in the specified phase."""
    for side in range(2):
        for entry in load("invalid-messages")["vectors"]:
            name, phase = entry["name"], entry["state"]
            with new_case(f"invalid-{side}-{name}") as case:
                target, origin = case.endpoints[side], case.endpoints[1 - side]
                manifest = entry["manifest"] or "manifest"
                identity = manifest_id(manifest)
                pending_handle = None
                if phase == "OFFERED":
                    assert send_fixture(target, manifest) == identity
                elif phase is not None:
                    assert send_fixture(origin, manifest) == identity
                    frame = origin.pull()
                    assert frame == VECTORS[manifest]
                    if phase == "PENDING":
                        pending_handle = target.receive(frame)[0]
                        assert pending_handle != "-"
                    else:
                        accept_wire(target, frame, identity)
                    if phase in {"WAIT_RECOVERY", "VERIFIED"}:
                        target.retry(identity)
                        origin.receive(target.pull())
                        while (chunk := origin.pull()) is not None:
                            if phase == "WAIT_RECOVERY" and chunk == VECTORS["data_0"]:
                                chunk = VECTORS["collision_data_0"]
                            target.receive(chunk)
                        target.drain()
                setup_status = target.status(identity)
                if phase is None or phase == "PENDING":
                    assert setup_status is None, (name, setup_status)
                else:
                    assert setup_status is not None and setup_status.phase == phase, (
                        name, "fixture setup did not reach prescribed phase", phase, setup_status
                    )
                while target.pull() is not None:
                    pass
                cap = min(entry["local_cap"], CAP)
                target.call("LIMITS", cap, 16 * 1024**2)
                before = target.status(identity)
                handle, _ = target.receive(BAD[name])
                assert handle == "-", (name, "unexpected offer")
                assert target.status(identity) == before, (name, "state changed")
                assert target.pull() is None, (name, "unexpected frame")
                if pending_handle is not None:
                    target.call("LIMITS", CAP, 16 * 1024**2)
                    assert target.receive(VECTORS[manifest])[0] == "-"
                    target.accept(pending_handle, identity)
                    assert target.status(identity).phase == "RECEIVING"



def additional(new_case):
    for side in range(2):
        with new_case(f"control-{side}") as case:
            sender, receiver = case.endpoints[side], case.endpoints[1 - side]
            identity = send_fixture(sender, "manifest")
            offer = sender.pull()
            assert offer == VECTORS["manifest"]
            assert sender.pull() is None
            assert receiver.request("IN", CONTEXT, "not valid Base64")[0] == "ERR"
            assert receiver.request("ARM", "UNKNOWN_CUT")[0] == "ERR"
            assert receiver.request("STATUS", CONTEXT)[0] == "ERR"
            receiver.receive(VECTORS["data_0"])
            assert receiver.status(identity) is None
            assert_empty_output(receiver, identity)
            assert_no_allocated_destination(receiver)
            receiver.call("LIMITS", 170, 1024 * 1024)
            assert receiver.receive(offer)[0] == "-"
            receiver.call("LIMITS", 192, 1024 * 1024)
            accept_wire(receiver, offer, identity)
            before = receiver.status(identity)
            for name in ("bad_crc", "early_ack", "bad_tail", "bad_chunk_crc", "out_of_range_index"):
                assert receiver.receive(BAD[name])[0] == "-"
                assert receiver.status(identity) == before
                assert receiver.pull() is None
            receiver.retry(identity, "0,2")
            request = receiver.pull()
            assert mask_indexes(request) == [0, 2]
            sender.receive(request)
            for wanted in (0, 2):
                frame = sender.pull()
                assert frame[5] == DATA and int.from_bytes(frame[28:32], "big") == wanted
                receiver.receive(frame)
            assert sender.pull() is None
            assert receiver.missing(identity) == [1]
            assert_empty_output(receiver, identity)
            receiver.call("LIMITS", 170, 1024 * 1024)
            assert receiver.status(identity).paused == "RESOURCES"
            receiver.request("RETRY", CONTEXT, identity, "*")
            assert receiver.pull() is None
            receiver.call("LIMITS", 192, 1024 * 1024)
            receiver.call("RESUME", CONTEXT, identity)
            assert receiver.status(identity).paused == "-"
            assert receiver.missing(identity) == [1]
            receiver.receive(VECTORS["same_object_other_budget"])
            assert receiver.status(identity).phase == "FAILED"
            assert receiver.status(identity).reason == "MANIFEST_CONFLICT"
            sender.call("CANCEL", CONTEXT, identity)
            assert sender.status(identity).phase == "ABANDONED"
            assert sender.pull() is None
        with new_case(f"coupled-restart-{side}") as case:
            sender, receiver = case.endpoints[side], case.endpoints[1 - side]
            identity = send_fixture(sender, "manifest")
            accept_wire(receiver, sender.pull(), identity)
            receiver.retry(identity, "0")
            sender.receive(receiver.pull())
            receiver.receive(sender.pull())
            assert receiver.status(identity).validated == "1"
            assert sender.status(identity).phase == "OFFERED"
            for endpoint in (sender, receiver):
                endpoint.stop(abrupt=True)
            for endpoint in (receiver, sender):
                endpoint.start()
            assert receiver.status(identity).paused == "RESTORE"
            receiver.drain()
            assert receiver.missing(identity) == [1, 2]
            receiver.retry(identity)
            sender.receive(receiver.pull())
            while (outgoing := sender.pull()) is not None:
                receiver.receive(outgoing)
            receiver.drain()
            sender.receive(receiver.pull())
            receiver.receive(sender.pull())
            assert sender.status(identity).phase == "SENT_COMPLETE"
            assert receiver.status(identity).phase == "CONFIRMED"
            receiver.verify_output(identity, SOURCE["manifest"])
        with new_case(f"terminal-{side}") as case:
            a, b = case.endpoints[side], case.endpoints[1 - side]
            t = Transfer(identifier(57), side, b"", 1, 112)
            a.put(t.name, t.data)
            a.send(t.identifier, t.name, t.chunk, t.budget)
            a.drain()
            m = a.pull()
            accept_wire(b, m, t.identifier)
            b.drain()
            assert b.pull()[5] == COMPLETE
            b.call("EXPIRE", CONTEXT, t.identifier)
            assert b.status(t.identifier).phase == "VERIFIED_UNCONFIRMED_EXPIRED"
            b.restart()
            b.receive(m)
            c = b.pull()
            assert c[5] == COMPLETE
            a.receive(c)
            assert a.status(t.identifier).phase == "SENT_COMPLETE"
            assert a.pull()[5] == ACK
            a.restart()
            a.receive(c)
            b.receive(a.pull())
            assert b.status(t.identifier).phase == "CONFIRMED"
            b.verify_output(t.identifier, t.data)
            b.call("PURGE", CONTEXT, t.identifier)
            assert b.status(t.identifier) is None
            assert b.receive(m)[0] != "-"


def rss(endpoint):
    path = Path(f"/proc/{endpoint.process.pid}/status")
    for row in path.read_text().splitlines():
        if row.startswith("VmHWM:"):
            return int(row.split()[1])
    raise RuntimeError("VmHWM unavailable")


def benchmark(new_case):
    """Matched native durability conditions, with bounded in-process relaying."""
    for size in (1024 * 1024, 16 * 1024 * 1024):
        data = (bytes(range(256)) * ((size + 255) // 256))[:size]
        expected_digest = sha256(data).digest()
        for direction in range(2):
            with new_case(f"benchmark-{size}-{direction}") as case:
                sender, receiver = case.endpoints[direction], case.endpoints[1 - direction]
                transfer = Transfer(identifier(size), direction, data, 65500, 65536)
                key = transfer.identifier
                sender.put(transfer.name, transfer.data)
                sender.call("LIMITS", transfer.budget, 16 * 1024**2)
                receiver.call("LIMITS", transfer.budget, 16 * 1024**2)
                initial = [rss(p) for p in case.endpoints]
                total = start = monotonic()
                sender.send(key, transfer.name, transfer.chunk, transfer.budget)
                sender.drain()
                preparation = monotonic() - start
                start = monotonic()
                accept_wire(receiver, sender.pull(), key)
                receiver.retry(key)
                sender.receive(receiver.pull())
                frames = 0
                input_seconds = 0.0
                while (frame := sender.pull()) is not None:
                    assert frame[5] == DATA
                    started = monotonic()
                    receiver.receive(frame)
                    input_seconds += monotonic() - started
                    frames += 1
                delivery = monotonic() - start
                assert frames == (size + transfer.chunk - 1) // transfer.chunk
                start = monotonic()
                receiver.drain()
                sender.receive(receiver.pull())
                receiver.receive(sender.pull())
                finalization = monotonic() - start
                elapsed = monotonic() - total
                assert sender.status(key).phase == "SENT_COMPLETE"
                assert receiver.status(key).phase == "CONFIRMED"
                receiver.check_output_file(key, data, size, expected_digest)
                peaks = [rss(p) for p in case.endpoints]
                print(json.dumps({
                    "source": direction, "bytes": size, "chunk": transfer.chunk,
                    "budget": transfer.budget, "seconds": elapsed, "data_frames": frames,
                    "prepare_s": preparation, "delivery_s": delivery,
                    "data_receive_calls_s": input_seconds,
                    "verify_and_confirm_s": finalization,
                    "mib_per_second": size / 1024**2 / elapsed,
                    "initial_kib": initial, "peak_kib": peaks
                }), flush=True)
