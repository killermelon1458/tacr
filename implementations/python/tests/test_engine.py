import unittest

from tacr.engine import Engine, Limits, Phase, TransferError
from tacr.storage import BytesSource
from tacr.wire import Kind, decode, encode_data, parse_message

from test_wire import FRAMES, MANIFESTS, fixtures

CONTEXT = "peer"
MID = MANIFESTS["manifest"].transfer_id
ORIGINAL = b"".join(FRAMES[f"data_{i}"][32:-4] for i in range(3))


def work(engine):
    for _ in range(10000):
        if engine.step() is None:
            return
    raise AssertionError("work did not quiesce")


def incoming(engine, name, context=CONTEXT):
    return engine.receive(context, FRAMES[name])


def admit(engine, name="manifest"):
    offer = incoming(engine, name).offer
    assert offer is not None, name
    engine.accept(offer)
    return offer.key


def sender(engine, name="manifest", *, source=None):
    manifest = MANIFESTS[name]
    if source is None:
        source = BytesSource(ORIGINAL)
    transfer_id = engine.create_send(CONTEXT, source, manifest.layout.chunk_size,
                                     manifest.budget)
    work(engine)
    return CONTEXT, transfer_id


class EngineTests(unittest.TestCase):
    def test_end_to_end_selection_and_confirmation_loss(self):
        a = Engine(id_factory=lambda _: MID)
        b = Engine()
        key = sender(a)
        offer_frame = a.pull()
        self.assertEqual(offer_frame, (CONTEXT, FRAMES["manifest"]))
        self.assertIsNone(a.pull())
        a.retry(*key)
        offer = b.receive(*a.pull()).offer
        self.assertEqual(incoming(b, "data_0").reason, "phase")
        b.accept(offer)
        self.assertIsNone(b.verified_output(*key))
        b.retry(*key, [0, 2])
        incoming(b, "data_0")
        self.assertEqual(b.pull()[1], FRAMES["request_2"])
        a.receive(CONTEXT, FRAMES["request_2"])
        b.receive(*a.pull())
        b.retry(*key)
        a.receive(*b.pull())
        b.receive(*a.pull())
        self.assertEqual(b.status(*key).phase, Phase.VERIFY_NORMAL)
        work(b)
        self.assertEqual(b.verified_output(*key).read(0, len(ORIGINAL)), ORIGINAL)
        b.pull()  # Lost completion.
        b.retry(*key)
        a.receive(*b.pull())
        a.pull()  # Lost acknowledgement.
        self.assertTrue(a.status(*key).release_eligible)
        b.retry(*key)
        a.receive(*b.pull())
        b.receive(*a.pull())
        self.assertTrue(b.status(*key).confirmed)

    def test_exact_offer_and_declared_budget(self):
        engine = Engine(limits=Limits(frame=170))
        self.assertEqual(incoming(engine, "manifest").reason, "RESOURCES")
        engine.set_limits(Limits(frame=192))
        offer = incoming(engine, "manifest").offer
        self.assertIsNotNone(offer)
        self.assertIsNone(incoming(engine, "manifest").offer)
        self.assertEqual(incoming(engine, "same_object_other_budget").reason, "MANIFEST_CONFLICT")
        self.assertEqual(engine.offers(), (offer,))
        engine.reject(offer)
        replacement = incoming(engine, "manifest").offer
        with self.assertRaisesRegex(TransferError, "STALE_OFFER"):
            engine.accept(offer)
        engine.set_limits(Limits(frame=191))
        with self.assertRaisesRegex(TransferError, "RESOURCES"):
            engine.accept(replacement)
        engine.set_limits(Limits(frame=192))
        engine.accept(replacement)
        self.assertEqual(incoming(engine, "same_object_other_budget").reason, "MANIFEST_CONFLICT")
        self.assertEqual(engine.status(*offer.key).phase, Phase.FAILED)

    def test_lowered_live_frame_cap_pauses_without_request_loop(self):
        engine = Engine()
        key = admit(engine)
        engine.retry(*key)
        engine.set_limits(Limits(frame=170))
        self.assertEqual(engine.status(*key).paused, "resources")
        self.assertEqual(engine.status(*key).budget, 192)
        engine.retry(*key)
        self.assertIsNone(engine.pull())
        self.assertEqual(incoming(engine, "data_0").reason, "phase")
        engine.set_limits(Limits(frame=192))
        self.assertEqual(engine.status(*key).paused, "resources")
        engine.resume(*key)
        self.assertIsNone(engine.status(*key).paused)
        self.assertEqual(engine.pull()[1], FRAMES["request_all"])

    def test_fair_data_control_and_independent_transfers(self):
        ids = iter([MID, b"B" * 16])
        engine = Engine(id_factory=lambda _: next(ids))
        first = sender(engine)
        second = sender(engine)
        request_all = FRAMES["request_all"]
        incoming(engine, "request_all")
        incoming(engine, "request_recovery")
        work(engine)
        engine.retry(*second)
        kinds = set()
        chunks = set()
        seen_second = False
        for _ in range(10):
            incoming(engine, "request_0")
            incoming(engine, "request_manifest")
            incoming(engine, "request_recovery")
            engine.receive(CONTEXT, request_all)
            frame = decode(engine.pull()[1])
            if frame.transfer_id == first[1]:
                kinds.add(frame.kind)
                if frame.kind is Kind.DATA:
                    chunks.add(parse_message(frame, MANIFESTS["manifest"])[0])
            else:
                seen_second = True
        self.assertTrue(seen_second)
        self.assertEqual(kinds, {Kind.MANIFEST, Kind.RECOVERY_MANIFEST, Kind.DATA})
        self.assertEqual(chunks, {0, 1, 2})

    def test_empty_expiration_and_purge(self):
        engine = Engine()
        key = admit(engine, "empty_manifest")
        self.assertIsNone(engine.pull())
        work(engine)
        self.assertTrue(engine.status(*key).verified)
        self.assertEqual(engine.pull()[1], FRAMES["empty_complete"])
        engine.expire(*key)
        self.assertIsNone(engine.pull())
        incoming(engine, "empty_manifest")
        self.assertEqual(engine.pull()[1], FRAMES["empty_complete"])
        incoming(engine, "empty_complete_ack")
        self.assertTrue(engine.status(*key).confirmed)
        self.assertEqual(engine.verified_output(*key).read(0, 0), b"")
        engine.purge(*key, release_output=True)
        self.assertIsNone(engine.status(*key))
        self.assertIsNotNone(incoming(engine, "empty_manifest").offer)

    def test_context_and_resource_bounds(self):
        engine = Engine(limits=Limits(pending=1, active=1), id_factory=lambda _: MID)
        offer = incoming(engine, "manifest").offer
        self.assertEqual(incoming(engine, "manifest", "remote").reason, "RESOURCES")
        engine.accept(offer)
        with self.assertRaisesRegex(TransferError, "RESOURCES"):
            engine.create_send("remote", BytesSource(ORIGINAL), 9, 192)
        engine.cancel(*offer.key)
        engine.purge(*offer.key)
        key = sender(engine)
        self.assertEqual(incoming(engine, "manifest").reason, "ROLE_COLLISION")
        with self.assertRaisesRegex(TransferError, "ID_COLLISION"):
            engine.create_send("remote", BytesSource(ORIGINAL), 9, 192)
        self.assertEqual(incoming(engine, "request_all", "wrong").reason, "unknown")
        self.assertEqual(engine.pull()[1], FRAMES["manifest"])
        self.assertIsNone(engine.pull())
        engine.expire(*key)
        self.assertEqual(engine.status(*key).reason, "TIMEOUT")

    def test_invalid_fixtures_at_engine_boundary(self):
        for item in fixtures("invalid-messages")["vectors"]:
            with self.subTest(name=item["name"]):
                manifest_name = item["manifest"]
                phase = item["state"]
                engine = Engine(id_factory=lambda _: MANIFESTS[manifest_name].transfer_id)
                if phase == "OFFERED":
                    key = sender(engine, manifest_name)
                elif phase == "PENDING":
                    key = incoming(engine, manifest_name).offer.key
                elif phase:
                    key = admit(engine, manifest_name)
                    if phase == "VERIFIED":
                        for i in range(3):
                            chunk = FRAMES[f"data_{i}"][32:-4]
                            engine.receive(CONTEXT, encode_data(MANIFESTS[manifest_name], i, chunk))
                        work(engine)
                    if phase == "WAIT_RECOVERY":
                        for name in ("collision_data_0", "data_1", "data_2"):
                            incoming(engine, name)
                        work(engine)
                else:
                    key = (CONTEXT, MID)
                while engine.pull():
                    pass
                before = engine.status(*key)
                engine.set_limits(Limits(frame=item["local_cap"]))
                result = engine.receive(CONTEXT, bytes.fromhex(item["frame_hex"]))
                self.assertEqual(result.reason,
                                 item.get("expected_first_check", item.get("expected_violation")))
                self.assertIsNone(result.offer)
                self.assertEqual(engine.status(*key), before)
                self.assertIsNone(engine.pull())
