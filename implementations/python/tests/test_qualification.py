"""Directed and seeded qualification against live sender/receiver engines."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import random
import tempfile
import unittest

from tacr.engine import Engine, Limits, Phase, TransferError
from tacr.records import MemoryStore
from tacr.sqlite_store import SQLiteStore
from tacr.storage import BytesSource, FileSource
from tacr.wire import (
    Kind, decode, encode_data, encode_manifest, encode_recovery, layout_for,
)
from tacr.integrity import sha256

from test_engine import CONTEXT, MID, ORIGINAL, admit, incoming, sender, work
from test_wire import FRAMES, MANIFESTS


class MixedDelivery:
    def __init__(self, rng, data, size):
        self.rng = rng
        self.data = data
        self.stores = [MemoryStore(), MemoryStore()]
        self.engines = [Engine(store, id_factory=rng.randbytes) for store in self.stores]
        self.transfer_id = self.engines[0].create_send(CONTEXT, BytesSource(data), size, 320)
        self.transit = []

    def run(self):
        for turn in range(256):
            faulty = turn < 32
            for side, engine in enumerate(self.engines):
                if faulty and self.rng.randrange(25) == 0:
                    engine = Engine(self.stores[side], id_factory=self.rng.randbytes)
                    self.engines[side] = engine
                status = engine.status(CONTEXT, self.transfer_id)
                if turn % 5 == 0 and status:
                    if status.phase in {Phase.RECEIVING, Phase.REPAIR}:
                        holes = list(engine.missing(CONTEXT, self.transfer_id))
                        selection = [i for i in holes if self.rng.randrange(2)] if faulty else holes
                        engine.retry(CONTEXT, self.transfer_id, selection)
                    else:
                        engine.retry(CONTEXT, self.transfer_id)
                engine.step()
                outgoing = engine.pull()
                if outgoing is not None:
                    context, raw = outgoing
                    outcome = self.rng.randrange(8) if faulty else 7
                    if outcome == 0:
                        continue
                    if outcome == 1:
                        position = self.rng.randrange(len(raw))
                        raw = raw[:position] + bytes([raw[position] ^ 1]) + raw[position + 1:]
                    deliver_at = turn + self.rng.randrange(5) if faulty else turn
                    self.transit.append((deliver_at, 1 - side, context, raw))
                    if outcome == 2:
                        self.transit.append((deliver_at + 1, 1 - side, context, raw))
            ready = [packet for packet in self.transit if packet[0] <= turn]
            self.transit = [packet for packet in self.transit if packet[0] > turn]
            if faulty:
                self.rng.shuffle(ready)
            for _, side, context, raw in ready:
                engine = self.engines[side]
                outcome = engine.receive(context, raw)
                if outcome.offer is not None:
                    assert side == 1
                    engine.accept(outcome.offer)
            receiver = self.engines[1]
            status = receiver.status(CONTEXT, self.transfer_id)
            if status is not None:
                output = receiver.verified_output(CONTEXT, self.transfer_id)
                if not status.verified:
                    assert output is None
                if status.confirmed:
                    assert output.read(0, len(self.data)) == self.data
                    assert self.engines[0].status(CONTEXT, self.transfer_id).phase is Phase.SENT_COMPLETE
                    return
        raise AssertionError("no confirmation after the fault-free interval")


class QualificationTests(unittest.TestCase):
    def test_1000_mixed_delivery_trials(self):
        for seed in range(714000, 715000):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                size = rng.randrange(1, 24)
                data = rng.randbytes(rng.randrange(8 * size + 1))
                MixedDelivery(rng, data, size).run()

    def test_loss_duplicates_corruption_and_delay_for_all_types_with_sqlite(self):
        # First delivery of each kind is lost, the second is corrupted, and
        # further copies cross alternating delivery paths with reversed order.
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            path = directory / "source"
            path.write_bytes(ORIGINAL)
            with SQLiteStore(directory / "s.db") as s, SQLiteStore(directory / "r.db") as r:
                a = Engine(s, id_factory=lambda _: MID)
                b = Engine(r)
                key = sender(a, source=FileSource(path))
                self.assertEqual(a.pull()[1], FRAMES["manifest"])
                counts = {kind: 0 for kind in Kind}
                delayed = []
                substituted = False

                def handoff(side, frame, turn):
                    nonlocal substituted
                    context, raw = frame
                    kind = decode(raw).kind
                    counts[kind] += 1
                    if counts[kind] == 1:
                        return
                    if counts[kind] == 2:
                        raw = raw[:-1] + bytes([raw[-1] ^ 1])
                    elif raw == FRAMES["data_0"] and not substituted:
                        raw = FRAMES["collision_data_0"]
                        substituted = True
                    channel = turn % 2
                    delayed.extend([(turn + 1 + channel, side, context, raw),
                                    (turn + 2 + channel, side, context, raw)])

                a.retry(*key)
                for turn in range(160):
                    if b.status(*key) is None and not b.offers():
                        b.request_manifest(*key)
                    elif counts[Kind.REQUEST_MANIFEST] < 3:
                        # Finish qualifying this optional exchange before admission.
                        pass
                    elif b.offers():
                        b.accept(b.offers()[0])
                    else:
                        b.retry(*key)
                    if turn > 12 and turn % 5 == 0 and a.status(*key).phase is Phase.OFFERED:
                        a.retry(*key)
                    for side, endpoint in ((0, a), (1, b)):
                        endpoint.step()
                        frame = endpoint.pull()
                        if frame:
                            handoff(1 - side, frame, turn)
                    due = [item for item in delayed if item[0] <= turn]
                    delayed = [item for item in delayed if item[0] > turn]
                    for _, side, context, raw in reversed(due):
                        (a, b)[side].receive(context, raw)
                    status = b.status(*key)
                    if status and status.confirmed:
                        break
                self.assertTrue(b.status(*key).confirmed)
                self.assertTrue(substituted)
                self.assertEqual(b.verified_output(*key).read(0, len(ORIGINAL)), ORIGINAL)
                self.assertTrue(all(count >= 3 for count in counts.values()), counts)

    def test_repair_inconsistency_and_conflict(self):
        engine = Engine()
        key = admit(engine)
        for name in ("collision_data_0", "data_1", "data_2"):
            incoming(engine, name)
        work(engine)
        incoming(engine, "recovery_manifest")
        other = encode_recovery(MANIFESTS["manifest"], bytes(96))
        self.assertEqual(engine.receive(CONTEXT, other).reason, "RECOVERY_CONFLICT")
        self.assertIsNone(engine.verified_output(*key))

        # The ordinary CRC matches the good object, but the certified list
        # now expects a SHA whose bytes have a different CRC.
        engine = Engine()
        key = admit(engine)
        for name in ("collision_data_0", "data_1", "data_2"):
            incoming(engine, name)
        work(engine)
        unexpected = b"!" * 9
        hashes = sha256(unexpected).digest() + FRAMES["recovery_manifest"][60:-36]
        engine.receive(CONTEXT, encode_recovery(MANIFESTS["manifest"], hashes))
        work(engine)
        self.assertEqual(engine.status(*key).phase, Phase.REPAIR)
        data = encode_data(MANIFESTS["manifest"], 0, unexpected)
        self.assertEqual(engine.receive(CONTEXT, data).reason, "INTEGRITY_INCONSISTENCY")
        self.assertIsNone(engine.verified_output(*key))

    def test_repair_final_mismatch_is_terminal(self):
        manifest = MANIFESTS["manifest"]
        wrong = encode_manifest(MID, manifest.layout, manifest.budget, bytes(32), manifest.crc_list)
        engine = Engine()
        offer = engine.receive(CONTEXT, wrong).offer
        engine.accept(offer)
        for name in ("data_0", "data_1", "data_2"):
            incoming(engine, name)
        work(engine)
        self.assertEqual(engine.status(*offer.key).phase, Phase.WAIT_RECOVERY)
        hashes = FRAMES["recovery_manifest"][28:-36]
        engine.receive(CONTEXT, encode_recovery(offer.manifest, hashes))
        work(engine)
        self.assertEqual(engine.status(*offer.key).phase, Phase.FAILED)
        self.assertEqual(engine.status(*offer.key).reason, "INTEGRITY_INCONSISTENCY")
        self.assertIsNone(engine.pull())

    def test_general_purpose_profile_and_simultaneous_roles(self):
        length = 1048576
        data = bytes(length)
        geometry = layout_for(length, 513, 65536)
        self.assertEqual(geometry.count, 2045)
        a = Engine(id_factory=lambda _: b"A" * 16)
        b = Engine(id_factory=lambda _: b"B" * 16)
        send_a = a.create_send(CONTEXT, BytesSource(data), 513, 65536)
        send_b = b.create_send(CONTEXT, BytesSource(b"abc"), 3, 116)
        for engine in (a, b):
            work(engine)
        b.accept(b.receive(*a.pull()).offer)
        a.accept(a.receive(*b.pull()).offer)
        for engine, incoming_id in ((a, send_b), (b, send_a)):
            engine.retry(CONTEXT, incoming_id)
        for source, sink in ((a, b), (b, a)):
            source.receive(*sink.pull())
        for source, sink in ((a, b), (b, a)):
            while (message := source.pull()) is not None:
                sink.receive(*message)
        for engine in (a, b):
            work(engine)
        self.assertEqual(a.verified_output(CONTEXT, send_b).read(0, 3), b"abc")
        self.assertEqual(b.verified_output(CONTEXT, send_a).read(0, length), data)

    def test_concurrent_allocator_collision_and_restored_retention(self):
        store = MemoryStore()
        engine = Engine(store, id_factory=lambda _: MID)

        def create(context):
            try:
                return engine.create_send(context, BytesSource(b"a"), 1, 116)
            except TransferError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=8) as pool:
            contexts = [str(i) for i in range(8)]
            results = list(pool.map(create, contexts))
        self.assertEqual(results.count(MID), 1)
        self.assertEqual(results.count("ID_COLLISION"), 7)
        key = contexts[results.index(MID)], MID
        engine.cancel(*key)
        engine = Engine(store, id_factory=lambda _: MID)
        self.assertEqual(create("another context"), "ID_COLLISION")

    def test_app_deadline_tracks_committed_progress(self):
        engine = Engine()
        key = admit(engine)
        incoming(engine, "data_0")
        last_progress = engine.status(*key).progress
        deadline = 5
        for tick in range(deadline + 1):
            incoming(engine, "data_0")
            incoming(engine, "manifest")
            engine.receive(CONTEXT, b"malformed")
            engine.retry(*key)
            engine.pull()
            self.assertEqual(engine.status(*key).progress, last_progress)
            if tick == deadline:
                engine.expire(*key)
        self.assertEqual(engine.status(*key).phase, Phase.ABANDONED)
        self.assertIsNone(engine.verified_output(*key))
        self.assertIsNone(engine.pull())

    def test_limits_pending_active_storage_metadata_and_retention(self):
        sample = MANIFESTS["manifest"]
        exact_metadata = 4 * sample.budget + 8 + 4096
        for name, threshold in (("chunk", 9), ("object", 21), ("chunks", 3),
                                ("storage", 21), ("metadata", exact_metadata)):
            for delta in (-1, 0, 1):
                with self.subTest(name=name, delta=delta):
                    limits = replace(Limits(), **{name: threshold + delta})
                    engine = Engine(limits=limits, id_factory=lambda _: MID)
                    if delta < 0:
                        with self.assertRaisesRegex(TransferError, "RESOURCES"):
                            sender(engine)
                    else:
                        self.assertEqual(sender(engine), (CONTEXT, MID))
        limits = Limits(pending=2, pending_per_context=1, active=2,
                        active_per_context=1, records=2)
        engine = Engine(limits=limits)
        first = incoming(engine, "manifest").offer
        second = incoming(engine, "manifest", "two").offer
        self.assertIsNone(incoming(engine, "manifest", "three").offer)
        self.assertEqual(incoming(engine, "same_object_other_id").reason, "RESOURCES")
        engine.accept(first)
        engine.accept(second)
        engine.cancel(*first.key)
        engine.cancel(*second.key)
        third = incoming(engine, "manifest", "three").offer
        with self.assertRaisesRegex(TransferError, "RESOURCES"):
            engine.accept(third)
        engine.purge(*first.key)
        engine.accept(third)
