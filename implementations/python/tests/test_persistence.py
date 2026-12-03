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
from tacr.storage import BytesSource, FileSource, MemoryDestination, RetryableIO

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
    if name in {"source_binding", "prepare", "sender_complete"}:
        source = directory / "source"
        if not source.exists():
            source.write_bytes(ORIGINAL)
        if name == "source_binding":
            return lambda: engine.create_send(CONTEXT, FileSource(source), 9, 192)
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
    names = ("collision_data_0", "data_1", "data_2") if name in {"wait", "list", "scan", "repair_data"} else (
        "data_0", "data_1", "data_2")
    for frame in names:
        incoming(engine, frame)
    if name in {"verified", "wait"}:
        return lambda: work(engine)
    work(engine)
    if name == "list":
        return lambda: incoming(engine, "recovery_manifest")
    if name in {"scan", "repair_data"}:
        incoming(engine, "recovery_manifest")
        if name == "scan":
            return lambda: work(engine)
        work(engine)
        return lambda: incoming(engine, "data_0")
    if name == "ack":
        return lambda: incoming(engine, "complete_ack")
    if name == "expire":
        return lambda: engine.expire(*KEY)
    incoming(engine, "complete_ack")
    if name == "release":
        return lambda: engine.release_output(*KEY)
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
            ("source_binding", 1, None, Phase.PREPARING),
            ("prepare", 1, Phase.PREPARING, Phase.OFFERED),
            ("admission", 1, None, Phase.RECEIVING),
            ("data", 1, Phase.RECEIVING, Phase.RECEIVING),
            ("data", 2, Phase.RECEIVING, Phase.RECEIVING),
            ("verified", 1, Phase.VERIFY_NORMAL, Phase.VERIFIED),
            ("wait", 1, Phase.VERIFY_NORMAL, Phase.WAIT_RECOVERY),
            ("list", 1, Phase.WAIT_RECOVERY, Phase.SCAN_RECOVERY),
            ("scan", 1, Phase.SCAN_RECOVERY, Phase.REPAIR),
            ("repair_data", 1, Phase.REPAIR, Phase.REPAIR),
            ("repair_data", 2, Phase.REPAIR, Phase.VERIFY_REPAIR),
            ("sender_complete", 1, Phase.OFFERED, Phase.SENT_COMPLETE),
            ("sender_complete", 2, Phase.SENT_COMPLETE, Phase.SENT_COMPLETE),
            ("ack", 1, Phase.VERIFIED, Phase.CONFIRMED),
            ("cancel", 1, Phase.RECEIVING, Phase.ABANDONED),
            ("cancel", 2, Phase.ABANDONED, Phase.ABANDONED),
            ("expire", 1, Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED),
            ("release", 1, Phase.CONFIRMED, Phase.CONFIRMED),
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
                                         Phase.VERIFIED_UNCONFIRMED_EXPIRED}:
                                output = engine.verified_output(*KEY)
                                if action == "purge" or (action == "release" and side == "after"):
                                    self.assertIsNone(output)
                                else:
                                    self.assertEqual(output.read(0, 21), ORIGINAL)
                            if phase is Phase.PREPARING:
                                self.assertIsNone(engine.pull())
                                work(engine)
                                self.assertEqual(engine.pull()[1], FRAMES["manifest"])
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
                            if not status.sender and not status.verified and phase is not Phase.ABANDONED:
                                self.finish_receiver(engine)

    def finish_receiver(self, engine):
        for _ in range(6):
            work(engine)
            status = engine.status(*KEY)
            if status.verified:
                self.assertEqual(engine.verified_output(*KEY).read(0, 21), ORIGINAL)
                incoming(engine, "complete_ack")
                self.assertTrue(engine.status(*KEY).confirmed)
                return
            if status.phase is Phase.WAIT_RECOVERY:
                incoming(engine, "recovery_manifest")
            elif status.phase in {Phase.RECEIVING, Phase.REPAIR}:
                for index in engine.missing(*KEY):
                    incoming(engine, f"data_{index}")
            else:
                self.fail(f"unexpected restored phase {status.phase}")
        self.fail("restored receiver did not complete")

    def test_revalidation_clears_holes_and_preserves_phase_metadata(self):
        for phase in (Phase.VERIFY_NORMAL, Phase.WAIT_RECOVERY, Phase.SCAN_RECOVERY,
                      Phase.VERIFY_REPAIR):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                db = Path(temp) / "holes.db"
                with SQLiteStore(db) as store:
                    engine = Engine(store)
                    admit(engine)
                    incoming(engine, "data_0" if phase is Phase.VERIFY_NORMAL else "collision_data_0")
                    incoming(engine, "data_1")
                    incoming(engine, "data_2")
                    if phase is not Phase.VERIFY_NORMAL:
                        work(engine)
                    if phase in {Phase.SCAN_RECOVERY, Phase.VERIFY_REPAIR}:
                        incoming(engine, "recovery_manifest")
                    if phase is Phase.VERIFY_REPAIR:
                        work(engine)
                        incoming(engine, "data_0")
                    self.assertEqual(engine.status(*KEY).phase, phase)
                    # Deliberately damage durable bytes outside SQLite's
                    # transaction failure model, then interrupt revalidation.
                    with store._transaction():
                        dest = store.destination(engine._states[KEY].record)
                        rowid, _ = dest._row()
                        with dest._blob(rowid, readonly=False) as blob:
                            blob.seek(9)
                            blob.write(b"!")
                with SQLiteStore(db) as store:
                    engine = Engine(store)
                    self.assertEqual(engine.step(), KEY)
                    self.assertEqual(engine.step(), KEY)
                    self.assertIsNone(engine.status(*KEY).validated)
                with SQLiteStore(db) as store:
                    engine = Engine(store)
                    rt = engine._states[KEY]
                    progress = engine.status(*KEY).progress
                    while rt.revalidating:
                        self.assertEqual(engine.step(), KEY)
                    self.assertEqual(engine.status(*KEY).progress, progress)
                    expected_phase = {Phase.VERIFY_NORMAL: Phase.RECEIVING,
                                      Phase.VERIFY_REPAIR: Phase.REPAIR}.get(phase, phase)
                    self.assertEqual(engine.status(*KEY).phase, expected_phase)
                    self.assertIn(engine.status(*KEY).validated, (1, 2))
                    self.assertFalse(rt.record.valid & (1 << 1))
                    self.finish_receiver(engine)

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
                engine.retry(*KEY)
                self.assertEqual(engine.pull()[1][28:-4], b"\x06")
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
                conn.execute("UPDATE records SET phase = 'ABANDONED', reason = 'CANCELLED'")
            conn.close()
            with SQLiteStore(db) as store:
                with self.assertRaises(StoreError):
                    Engine(store)

    def test_recovery_job_pauses_until_application_resumes(self):
        class Unavailable(BytesSource):
            armed = False

            def read(self, offset, length):
                if self.armed:
                    self.armed = False
                    raise RetryableIO("temporary")
                return super().read(offset, length)

        engine = Engine(id_factory=lambda _: MID)
        source = Unavailable(ORIGINAL)
        sender(engine, source=source)
        engine.pull()
        source.armed = True
        incoming(engine, "request_recovery")
        self.assertEqual(engine.step(), KEY)
        self.assertEqual(engine.status(*KEY).paused, "io")
        incoming(engine, "request_recovery")
        self.assertIsNone(engine.step())
        self.assertIsNone(engine.pull())
        self.assertEqual(engine.status(*KEY).completed_recovery_passes, 0)
        engine.resume(*KEY)
        work(engine)
        replies = {engine.pull()[1], engine.pull()[1]}
        self.assertIn(FRAMES["recovery_manifest"], replies)
        self.assertEqual(engine.status(*KEY).completed_recovery_passes, 1)
        for _ in range(3):
            incoming(engine, "request_recovery")
            self.assertIsNone(engine.step())
            self.assertEqual(engine.pull()[1], FRAMES["recovery_manifest"])
        self.assertEqual(engine.status(*KEY).completed_recovery_passes, 1)

    def test_failed_rollback_closes_store_and_fails_later_operations_safely(self):
        class FailingConnection:
            def execute(self, _):
                raise sqlite3.OperationalError("injected transaction failure")

            def rollback(self):
                raise sqlite3.OperationalError("injected rollback failure")

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            with SQLiteStore(Path(directory) / "state.db") as store:
                store._db.close()
                store._db = FailingConnection()
                with self.assertRaisesRegex(StoreError, "rollback failed"):
                    with store._transaction():
                        self.fail("unsafe transaction was entered")
                with self.assertRaisesRegex(StoreError, "store is closed"):
                    with store._transaction():
                        self.fail("closed store accepted work")

    def test_storage_full_rolls_back_admission(self):
        class SmallDB(SQLiteStore):
            max_database_bytes = 65536

        # The frame is affordable and valid while the file allocation is over
        # this store's deliberately small page cap.
        engine = Engine(id_factory=lambda _: MID)
        engine.create_send(CONTEXT, BytesSource(bytes(262144)), 65500, 65536)
        work(engine)
        frame = engine.pull()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "full.db"
            with SmallDB(path) as store:
                receiver = Engine(store)
                offer = receiver.receive(*frame).offer
                with self.assertRaises(RetryableIO):
                    receiver.accept(offer)
                self.assertEqual(receiver.offers(), (offer,))
                self.assertIsNone(receiver.status(*KEY))
                self.assertEqual(store._query("SELECT count(*) FROM destinations").fetchone(), (0,))
            with SQLiteStore(path) as store:
                receiver = Engine(store)
                receiver.accept(receiver.receive(*frame).offer)
                self.assertEqual(receiver.status(*KEY).phase, Phase.RECEIVING)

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

    def test_failed_fatal_checkpoint_cannot_resume_old_phase(self):
        class FailingMetadata(MemoryStore):
            blocked = False

            def save(self, key, record):
                if self.blocked:
                    raise RetryableIO("metadata temporarily unavailable")
                super().save(key, record)

        class FailingDestination(MemoryDestination):
            def write(self, offset, data):
                raise OSError("fatal destination error")

        store = FailingMetadata()
        engine = Engine(store)
        engine.accept(incoming(engine, "manifest").offer, FailingDestination(21))
        store.blocked = True
        self.assertEqual(incoming(engine, "data_0").reason, "FATAL_IO")
        self.assertEqual(engine.status(*KEY).paused, "checkpoint")
        engine.retry(*KEY)
        self.assertEqual(engine.status(*KEY).paused, "checkpoint")
        self.assertIsNone(engine.pull())
        store.blocked = False
        engine.resume(*KEY)
        self.assertEqual(engine.status(*KEY).phase, Phase.FAILED)
        self.assertEqual(engine.status(*KEY).reason, "FATAL_IO")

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
