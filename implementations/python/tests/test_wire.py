import json
import random
import unittest
from pathlib import Path

from tacr.chunks import Layout
from tacr.integrity import crc32c, sha256
from tacr.wire import (
    MAX_FRAME, InvalidFrame, Kind, bitmap_bytes, capacity, decode,
    encode_completion, encode_control, encode_data, encode_manifest, encode_recovery,
    encode_request, indexes, layout_for, minimum_budget, minimum_tight_chunk,
    parse_manifest, parse_message,
)

FIXTURES = Path(__file__).resolve().parents[3] / "spec/v1/test-vectors"


def fixtures(name):
    return json.loads((FIXTURES / (name + ".json")).read_text())


GOLDEN = {v["name"]: v for v in fixtures("wire-messages")["vectors"]}
FRAMES = {name: bytes.fromhex(v["frame_hex"]) for name, v in GOLDEN.items()}
MANIFESTS = {name: parse_manifest(decode(FRAMES[name])) for name, v in GOLDEN.items()
             if v["manifest"] is None}


class WireTests(unittest.TestCase):
    def test_all_integrity_vectors(self):
        data = fixtures("integrity")
        for entry in data["vectors"]:
            with self.subTest(entry=entry):
                raw = bytes.fromhex(entry["input_hex"])
                self.assertEqual(crc32c(raw), int(entry["crc32c"], 16))
                self.assertEqual(sha256(raw).hexdigest(), entry["sha256"])
        original, collision = FRAMES["data_0"], FRAMES["collision_data_0"]
        self.assertEqual(original[32:-4], bytes.fromhex(data["collision"]["original_hex"]))
        self.assertEqual(collision[32:-4], bytes.fromhex(data["collision"]["modified_hex"]))
        self.assertEqual(crc32c(original[32:-4]), int(data["collision"]["crc32c"], 16))
        self.assertFalse(data["collision"]["sha256_equal"])
        self.assertEqual(original[-4:], collision[-4:])
        self.assertEqual(crc32c(original[32:-4]), crc32c(collision[32:-4]))
        self.assertNotEqual(sha256(original[32:-4]).digest(), sha256(collision[32:-4]).digest())

    def test_all_layout_and_capacity_vectors(self):
        data = fixtures("chunk-math")
        for entry in data["layouts"]:
            layout = Layout(int(entry["L"]), int(entry["C"]))
            self.assertEqual(layout.count, int(entry["N"]))
            self.assertEqual(bitmap_bytes(layout.count), int(entry["bitmap_bytes"]))
            for span in entry["ranges"]:
                self.assertEqual(layout.span(int(span["i"])),
                                 (int(span["offset"]), int(span["length"])))
        for entry in data["invalid_layouts"]:
            with self.assertRaises(ValueError):
                Layout(int(entry["L"]), int(entry["C"]))
        for entry in data["capacities"]:
            args = int(entry["B"]), int(entry["C"])
            with self.subTest(entry=entry):
                if entry["valid"]:
                    self.assertEqual(capacity(*args), (int(entry["Ncap"]), int(entry["Lcap"])))
                else:
                    with self.assertRaises(InvalidFrame):
                        capacity(*args)
        for entry in data["admissions"]:
            args = int(entry["L"]), int(entry["C"]), int(entry["B"])
            with self.subTest(entry=entry):
                if entry["valid"]:
                    self.assertEqual(layout_for(*args).count, int(entry["N"]))
                else:
                    with self.assertRaises(InvalidFrame):
                        layout_for(*args)

    def test_all_exact_frames(self):
        for name, entry in GOLDEN.items():
            with self.subTest(name=name):
                frame = decode(FRAMES[name])
                if frame.kind is Kind.MANIFEST:
                    manifest = MANIFESTS[name]
                    encoded = encode_manifest(frame.transfer_id, manifest.layout,
                                              manifest.budget, manifest.digest, manifest.crc_list)
                else:
                    manifest = MANIFESTS[entry["manifest"]]
                    value = parse_message(frame, manifest)
                    if frame.kind is Kind.DATA:
                        self.assertEqual(value[0], entry["expected"]["index"])
                        encoded = encode_data(manifest, *value)
                    elif frame.kind is Kind.REQUEST_DATA:
                        self.assertEqual(list(indexes(value)), entry["expected"]["indexes"])
                        encoded = encode_request(manifest, value)
                    elif frame.kind is Kind.RECOVERY_MANIFEST:
                        encoded = encode_recovery(manifest, frame.payload[:-32])
                    elif frame.kind in (Kind.COMPLETE, Kind.COMPLETE_ACK):
                        encoded = encode_completion(frame.kind, frame.transfer_id, manifest.tag)
                    else:
                        encoded = encode_control(frame.kind, frame.transfer_id)
                self.assertEqual(encoded, frame.raw)
                if "preimage_hex" in entry and entry["preimage_hex"] is not None:
                    self.assertEqual(sha256(bytes.fromhex(entry["preimage_hex"])).digest(),
                                     frame.payload[-32:])

    def test_releasing_crc_view_does_not_invalidate_manifest(self):
        manifest = MANIFESTS["manifest"]
        first = manifest.crc(0)
        with manifest.crc_list as crc_values:
            self.assertTrue(crc_values.readonly)
        self.assertEqual(manifest.crc(0), first)
        self.assertEqual(len(manifest.crc_list), 12)

    def test_invalid_codec_fixtures(self):
        for item in fixtures("invalid-messages")["vectors"]:
            reason = item.get("expected_first_check", item.get("expected_violation"))
            if reason in {"unknown", "phase"}:
                continue
            with self.subTest(name=item["name"]):
                with self.assertRaisesRegex(InvalidFrame, "^" + reason + "$"):
                    frame = decode(bytes.fromhex(item["frame_hex"]), item["local_cap"])
                    if frame.kind is Kind.MANIFEST:
                        parse_manifest(frame)
                    else:
                        manifest = MANIFESTS[item["manifest"]]
                        value = parse_message(frame, manifest)
                        if frame.kind is Kind.DATA and crc32c(value[1]) != manifest.crc(value[0]):
                            raise InvalidFrame("chunk_crc")

    def test_tight_geometry_and_truncation(self):
        for length in (0, 1, 80, 81, 1048576, 576460734452465775):
            size = minimum_tight_chunk(length)
            self.assertLessEqual(minimum_budget(Layout(length, size)), size + 36)
            self.assertGreater(minimum_budget(Layout(length, size - 1)), size + 35)
        with self.assertRaises(InvalidFrame):
            minimum_tight_chunk(576460734452465776)
        self.assertEqual(capacity(MAX_FRAME, MAX_FRAME - 36)[1], 576460734452465775)
        for raw in FRAMES.values():
            for size in range(len(raw)):
                with self.assertRaises(InvalidFrame):
                    decode(raw[:size])

    def test_guaranteed_invalid_random_frames(self):
        rng = random.Random(598)
        for _ in range(1000):
            raw = b"\xff" + rng.randbytes(rng.randrange(300))
            with self.assertRaises(InvalidFrame):
                decode(raw, 256)
