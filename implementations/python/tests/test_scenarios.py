"""Execute normative lifecycle traces using real endpoints and storage."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from tacr.engine import Engine, Limits, Phase, TransferError
from tacr.records import MemoryStore
from tacr.sqlite_store import SQLiteStore
from tacr.storage import BytesSource, FileSource
from tacr.wire import decode, encode_data, indexes, parse_message

from test_engine import CONTEXT, MID, ORIGINAL, admit, incoming, work
from test_wire import FRAMES, MANIFESTS, fixtures


class SimulatedCrash(BaseException):
    pass


class _Faults:
    def save(self, key, record):
        if self.cut:
            raise SimulatedCrash(self.cut)
        super().save(key, record)

    def source(self, record):
        if self.source_override is not None:
            return BytesSource(self.source_override)
        return super().source(record)


class FaultMemory(_Faults, MemoryStore):
    cut = None
    source_override = None


class FaultSQLite(_Faults, SQLiteStore):
    cut = None
    source_override = None


class Trace:
    def __init__(self, directory, persistent):
        self.directory = directory
        self.limits = Limits()
        self.persistent = persistent
        self.store = FaultSQLite(directory / "trace.db") if persistent else FaultMemory()
        self.engine = self.new_engine()
        self.key = CONTEXT, MID
        self.handles = {}
        self.notifications = 0
        self.completed_recovery_passes = 0

    def new_engine(self):
        return Engine(self.store, self.limits, id_factory=lambda _: self.key[1])

    def close(self):
        if self.persistent:
            self.store.close()

    def restart(self):
        if self.persistent:
            self.store.close()
            self.store = FaultSQLite(self.directory / "trace.db")
        self.engine = self.new_engine()
        rt = self.engine._states.get(self.key)
        while rt is not None and rt.revalidating and self.engine.step() is not None:
            pass

    def setup(self, step):
        name = step["manifest"]
        manifest = MANIFESTS[name]
        self.key = CONTEXT, manifest.transfer_id
        if step["role"] == "sender":
            if self.persistent:
                path = self.directory / "source"
                path.write_bytes(ORIGINAL)
                source = FileSource(path)
            else:
                source = BytesSource(ORIGINAL)
            self.engine.create_send(CONTEXT, source, manifest.layout.chunk_size, manifest.budget)
            work(self.engine)
            return
        self.key = admit(self.engine, name)
        if step["phase"] == "VERIFIED":
            for i in range(manifest.layout.count):
                offset, length = manifest.layout.span(i)
                self.engine.receive(CONTEXT, encode_data(manifest, i, ORIGINAL[offset:offset + length]))
            work(self.engine)
        elif step["phase"] == "REPAIR":
            for name in ("collision_data_0", "data_1", "data_2"):
                incoming(self.engine, name)
            work(self.engine)
            incoming(self.engine, "recovery_manifest")
            work(self.engine)
            for i in step.get("validated", ()):
                incoming(self.engine, f"data_{i}")
            rt = self.engine._states[self.key]
            # A fixture may start with a different durable repair mask than
            # the first collision generation above naturally yields.
            wanted = sum(1 << i for i in step["validated"])
            if wanted != rt.record.valid:
                self.engine._save(self.key, rt, replace(rt.record, valid=wanted, phase=Phase.REPAIR))
        else:
            for i in step.get("validated", ()):
                incoming(self.engine, f"data_{i}")

    def interrupted_write(self, step):
        rt = self.engine._states[self.key]
        manifest = rt.record.manifest
        damage = step.get("damage", {"index": step.get("affected", [0, 1])[-1],
                                     "xor_first_byte": 1})
        index = damage["index"]
        offset, length = manifest.layout.span(index)
        dest = self.store.destination(rt.record)
        if "source_from" in damage:
            data = FRAMES[damage["source_from"]][32:-4]
        else:
            data = bytearray(dest.read(offset, length))
            data[0] ^= damage["xor_first_byte"]
        # Emulate the persistent aftermath of an interrupted write from an
        # adapter allowed to tear neighboring ranges. The target bit stays clear.
        dest.write(offset, data)
        dest.sync()

    def run_step(self, step):
        op = step["op"]
        expected = step.get("expect", {})
        if "local_cap" in step:
            self.limits = replace(self.limits, frame=step["local_cap"])
            self.engine.set_limits(self.limits)
        result = None
        if op == "setup":
            self.setup(step)
        elif op == "receive":
            frame = FRAMES.get(step["frame"])
            if frame is None:
                entry = next(item for item in fixtures("invalid-messages")["vectors"]
                             if item["name"] == step["frame"])
                frame = bytes.fromhex(entry["frame_hex"])
            self.key = CONTEXT, decode(frame).transfer_id
            if step.get("cut") == "interrupted_write":
                self.interrupted_write(step)
            else:
                self.store.cut = step.get("cut")
                try:
                    result = self.engine.receive(CONTEXT, frame)
                except SimulatedCrash:
                    assert self.store.cut
                finally:
                    self.store.cut = None
                if result and result.offer:
                    self.notifications += 1
                    self.handles[f"h{len(self.handles) + 1}"] = result.offer
        elif op == "accept":
            try:
                self.engine.accept(self.handles[step["target"]])
            except TransferError as error:
                result = error
        elif op == "expire":
            if "target" in step:
                self.engine.reject(self.handles[step["target"]])
            else:
                self.engine.expire(*self.key)
        elif op == "restart":
            self.restart()
            self.completed_recovery_passes = 0
        elif op == "resume":
            self.engine.resume(*self.key)
            rt = self.engine._states[self.key]
            while rt.revalidating and self.engine.step() is not None:
                pass
        elif op == "pull":
            result = self.engine.pull()
        elif op == "retry":
            self.engine.retry(*self.key, selection=step.get("selection"))
        elif op == "work":
            self.store.cut = step.get("cut")
            rt = self.engine._states[self.key]
            cache = rt.cache
            try:
                work(self.engine)
            except SimulatedCrash:
                assert self.store.cut
            finally:
                self.store.cut = None
            if rt.cache is not None and cache is None:
                self.completed_recovery_passes += 1
        elif op == "release":
            assert step["target"] == "source"
            self.engine.resume(*self.key)
        elif op == "purge":
            self.engine.purge(*self.key, release_output=True)
        elif op == "substitute_source":
            manifest = self.engine._states[self.key].record.manifest
            offset, length = manifest.layout.span(step["index"])
            patch = FRAMES[step["source_from"]][32:-4]
            assert len(patch) == length
            self.store.source_override = ORIGINAL[:offset] + patch + ORIGINAL[offset + length:]
        elif op == "repeat":
            result = set()
            for _ in range(step["count"]):
                for frame in step.get("inputs", [step.get("input")]):
                    incoming(self.engine, frame)
                for _ in range(step["pulls_per_input"]):
                    outgoing = self.engine.pull()
                    if outgoing is not None:
                        result.add(outgoing[1])
        else:
            raise AssertionError(op)
        self.check(expected, result)

    def check(self, expected, result):
        status = self.engine.status(*self.key)
        rt = self.engine._states.get(self.key)
        offered = next((offer for offer in self.engine.offers() if offer.key == self.key), None)

        def reason():
            if isinstance(result, TransferError):
                return str(result)
            if getattr(result, "reason", None):
                return result.reason
            return status.reason

        values = {
            "offer": lambda: next((label for label, handle in self.handles.items()
                                   if offered is handle), None),
            "notifications": lambda: self.notifications,
            "destination": lambda: bool(rt and not rt.record.sender and rt.record.binding),
            "reason": reason,
            "manifest": lambda: next(name for name, manifest in MANIFESTS.items()
                                     if manifest.frame == rt.record.manifest.frame),
            "missing": lambda: list(self.engine.missing(*self.key)),
            "phase": lambda: status.phase,
            "pending": lambda: list(indexes(rt.pending)),
            "validated": lambda: list(indexes(rt.record.valid)),
            "verified": lambda: status.verified,
            "recognized": lambda: status is not None,
            "release_eligible": lambda: status.release_eligible,
            "source_available": lambda: bool(rt.record.binding),
            "paused": lambda: status.paused,
            "B": lambda: status.budget,
            "completed_recovery_passes": lambda: self.completed_recovery_passes,
        }
        for field, value in expected.items():
            if field == "frame":
                actual = result[1] if result is not None else None
                expected_bytes = FRAMES[value] if value is not None else None
                assert actual == expected_bytes, (field, actual, expected_bytes)
            elif field == "request_indexes":
                mask = parse_message(decode(result[1]), rt.record.manifest)
                assert list(indexes(mask)) == value, (field, mask, value)
            elif field == "handed_off_includes":
                assert {FRAMES[name] for name in value} <= result, (field, value, result)
            else:
                actual = values[field]()
                assert actual == value, (field, actual, value)


class ScenarioTests(unittest.TestCase):
    def check_scenarios(self, persistent):
        for group in ("transfer-scenarios", "recovery-scenarios"):
            for scenario in fixtures(group)["scenarios"]:
                with self.subTest(scenario=scenario["name"]), tempfile.TemporaryDirectory() as directory:
                    trace = Trace(Path(directory), persistent)
                    try:
                        for i, step in enumerate(scenario["steps"]):
                            with self.subTest(step=i, operation=step["op"]):
                                trace.run_step(step)
                    finally:
                        trace.close()

    def test_all_normative_lifecycle_traces_in_memory(self):
        self.check_scenarios(False)

    def test_all_normative_lifecycle_traces_with_sqlite(self):
        self.check_scenarios(True)
