"""SQLite crash cuts, storage faults and durable handshake evidence."""

import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from tacr.engine import Engine, Phase
from tacr.records import MemoryStore
from tacr.sqlite_store import SQLiteStore, StoreError
from tacr.storage import FileSource, MemoryDestination, RetryableIO

from test_engine import CONTEXT, MID, ORIGINAL, admit, incoming, sender, work
from test_wire import FRAMES

KEY = CONTEXT, MID


class KillStore(SQLiteStore):
    remaining = None
    side = None

    def _commit(self):
        if self.remaining is not None:
            self.remaining -= 1
            if self.remaining == 0:
                if self.side == "after":
                    super()._commit()
                os.kill(os.getpid(), signal.SIGKILL)
        super()._commit()


def setup_operation(engine, store, name, directory):
    if name in {"prepare", "sender_complete"}:
        source = directory / "source"
        if not source.exists():
            source.write_bytes(ORIGINAL)
        if name == "prepare":
            engine.create_send(CONTEXT, FileSource(source), 9, 192)
            return lambda: work(engine)
        sender(engine, source=FileSource(source))
        return lambda: incoming(engine, "complete")
    if name == "admission":
        offer = incoming(engine, "manifest").offer
        return lambda: engine.accept(offer)
    admit(engine)
    if name == "data":
        return lambda: incoming(engine, "data_0")
    if name == "cancel":
        return lambda: engine.cancel(*KEY)
    names = ("collision_data_0", "data_1", "data_2") if name in {"list", "scan"} else (
        "data_0", "data_1", "data_2")
    for frame in names:
        incoming(engine, frame)
    if name == "verified":
        return lambda: work(engine)
    work(engine)
    if name == "list":
        return lambda: incoming(engine, "recovery_manifest")
    if name == "scan":
        incoming(engine, "recovery_manifest")
        return lambda: work(engine)
    if name == "ack":
        return lambda: incoming(engine, "complete_ack")
    if name == "expire":
        return lambda: engine.expire(*KEY)
    incoming(engine, "complete_ack")
    engine.release_output(*KEY)
    if name == "purge":
        return lambda: engine.purge(*KEY)
    raise ValueError(name)


def kill_at(path, name, transaction, side):
    directory = Path(path)
    with KillStore(directory / "state.db") as store:
        engine = Engine(store, id_factory=lambda _: MID)
        operation = setup_operation(engine, store, name, directory)
        store.remaining = transaction
        store.side = side
        operation()
    raise RuntimeError("named commit was not reached")


class PersistenceTests(unittest.TestCase):
    def test_real_process_death_before_and_after_checkpoints(self):
        cases = [
            ("prepare", 1, Phase.PREPARING, Phase.OFFERED),
            ("admission", 1, None, Phase.RECEIVING),
            ("data", 1, Phase.RECEIVING, Phase.RECEIVING),
            ("data", 2, Phase.RECEIVING, Phase.RECEIVING),
            ("verified", 1, Phase.VERIFY_NORMAL, Phase.VERIFIED),
            ("list", 1, Phase.WAIT_RECOVERY, Phase.SCAN_RECOVERY),
            ("scan", 1, Phase.SCAN_RECOVERY, Phase.REPAIR),
            ("sender_complete", 1, Phase.OFFERED, Phase.SENT_COMPLETE),
            ("sender_complete", 2, Phase.SENT_COMPLETE, Phase.SENT_COMPLETE),
            ("ack", 1, Phase.VERIFIED, Phase.CONFIRMED),
            ("cancel", 1, Phase.RECEIVING, Phase.ABANDONED),
            ("cancel", 2, Phase.ABANDONED, Phase.ABANDONED),
            ("expire", 1, Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED),
            ("purge", 1, Phase.CONFIRMED, None),
        ]
        for action, transaction, before, after in cases:
            for side, phase in (("before", before), ("after", after)):
                with self.subTest(action=action, transaction=transaction, side=side):
                    with tempfile.TemporaryDirectory() as temp:
                        process = subprocess.run(
                            (sys.executable, __file__, temp, action, str(transaction), side),
                            capture_output=True, text=True, timeout=20
                        )
                        self.assertEqual(process.returncode, -signal.SIGKILL, process.stderr)
                        with SQLiteStore(Path(temp) / "state.db") as store:
                            engine = Engine(store)
                            status = engine.status(*KEY)
                            if phase is None:
                                self.assertIsNone(status)
                                self.assertFalse(engine.offers())
                                self.assertEqual(store._query(
                                    "SELECT count(*) FROM destinations").fetchone(), (0,))
                                continue
                            self.assertEqual(status.phase, phase)
                            runtime = engine._states[KEY]
                            while runtime.revalidating:
                                self.assertEqual(engine.step(), KEY)
                            if action == "data":
                                self.assertEqual(engine.status(*KEY).validated,
                                                 int(side == "after" and transaction == 2))
                            if phase in {Phase.VERIFIED, Phase.CONFIRMED,
                                         Phase.VERIFIED_UNCONFIRMED_EXPIRED} and action != "purge":
                                self.assertEqual(engine.verified_output(*KEY).read(0, 21), ORIGINAL)
                            if phase is Phase.SENT_COMPLETE:
                                self.assertIsNone(engine.pull())
                                incoming(engine, "complete")
                                self.assertEqual(engine.pull()[1], FRAMES["complete_ack"])
                                self.assertEqual(store._query(
                                    "SELECT count(*) FROM sources").fetchone(), (0,))
                                self.assertTrue((Path(temp) / "source").exists())
                            if phase is Phase.ABANDONED:
                                self.assertEqual(store._query(
                                    "SELECT count(*) FROM destinations").fetchone(), (0,))

    def test_resume_and_post_commit_output_loss(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "receiver.db"
            with SQLiteStore(db) as store:
                engine = Engine(store)
                admit(engine)
                incoming(engine, "data_0")
            with SQLiteStore(db) as store:
                engine = Engine(store)
                self.assertEqual(engine.status(*KEY).paused, "restore")
                self.assertEqual(incoming(engine, "data_1").reason, "phase")
                self.assertIsNone(engine.status(*KEY).validated)
                self.assertIsNone(engine.pull())
                work(engine)
                self.assertEqual(engine.status(*KEY).validated, 1)
                incoming(engine, "data_1")
                incoming(engine, "data_2")
                work(engine)
                engine.release_output(*KEY)
                self.assertIsNone(engine.verified_output(*KEY))
            with SQLiteStore(db) as store:
                engine = Engine(store)
                self.assertTrue(engine.status(*KEY).verified)
                self.assertIsNone(engine.verified_output(*KEY))
                engine.retry(*KEY)
                self.assertEqual(engine.pull()[1], FRAMES["complete"])

    def test_malformed_metadata_and_missing_storage_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "broken.db"
            with SQLiteStore(db) as store:
                engine = Engine(store)
                admit(engine)
            conn = sqlite3.connect(db)
            with conn:
                conn.execute("DELETE FROM destinations")
            conn.close()
            with SQLiteStore(db) as store:
                engine = Engine(store)
                self.assertEqual(incoming(engine, "data_0").reason, "phase")
                work(engine)
                self.assertEqual(engine.status(*KEY).reason, "FATAL_IO")
            conn = sqlite3.connect(db)
            with conn:
                conn.execute("UPDATE records SET phase = 'BOGUS'")
            conn.close()
            with SQLiteStore(db) as store:
                with self.assertRaises(StoreError):
                    Engine(store)

    def test_source_identity_and_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "source"
            path.write_bytes(ORIGINAL)
            with SQLiteStore(Path(temp) / "db") as store:
                engine = Engine(store, id_factory=lambda _: MID)
                sender(engine, source=FileSource(path))
                engine.pull()
                path.write_bytes(b"X" * len(ORIGINAL))
                incoming(engine, "request_0")
                self.assertIsNone(engine.pull())
                self.assertEqual(engine.status(*KEY).reason, "SOURCE_CHANGED")
                self.assertTrue(path.exists())

    def test_receiver_uncertain_retryable_barrier_revalidates_before_progress(self):
        class Faulty(MemoryDestination):
            armed = False

            def sync(self):
                if self.armed:
                    self.armed = False
                    self.write(0, b"!")
                    raise RetryableIO("neighbor write and failed barrier")

        dest = Faulty(21)
        engine = Engine(MemoryStore())
        engine.accept(incoming(engine, "manifest").offer, dest)
        incoming(engine, "data_0")
        dest.armed = True
        self.assertEqual(incoming(engine, "data_1").reason, "PAUSED_IO")
        self.assertIsNone(engine.status(*KEY).validated)
        self.assertEqual(incoming(engine, "data_2").reason, "phase")
        engine.resume(*KEY)
        work(engine)
        self.assertEqual(list(engine.missing(*KEY)), [0, 1, 2])
        for i in range(3):
            incoming(engine, f"data_{i}")
        work(engine)
        self.assertTrue(engine.status(*KEY).verified)


if __name__ == "__main__":
    path, action, transaction, side = sys.argv[1:]
    kill_at(path, action, int(transaction), side)
