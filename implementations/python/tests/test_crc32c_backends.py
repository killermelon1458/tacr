"""CRC-32C backend equivalence and selection.

Every available backend must give the pure-Python reference result for the
normative vectors, the deliberate collision pair, every frame CRC in the wire
vectors, incremental use and boundary values. Set
TACR_REQUIRE_CRC32C_BACKENDS=google-crc32c (comma-separated) to make an
unavailable backend a failure instead of a skip.
"""

import array
import json
import os
import random
import subprocess
import sys
import types
import unittest
from pathlib import Path

import tacr.integrity as integrity

VECTORS = Path(__file__).resolve().parents[3] / "spec" / "v1" / "test-vectors"
REFERENCE = integrity._crc32c_python
REQUIRED = {name for name in os.environ.get("TACR_REQUIRE_CRC32C_BACKENDS", "").split(",") if name}


def load(name):
    with open(VECTORS / name, encoding="utf-8") as stream:
        return json.load(stream)


class BackendEquivalence(unittest.TestCase):
    """Runs for every backend in integrity._ORDER; unavailable ones skip (or fail when required)."""

    def setUp(self):
        self.previous = integrity.crc32c_backend()

    def tearDown(self):
        integrity.set_crc32c_backend(self.previous)

    def backends(self):
        for name in integrity._ORDER:
            try:
                integrity.set_crc32c_backend(name)
            except ImportError as error:
                if name in REQUIRED:
                    self.fail(f"required backend unavailable: {error}")
                continue
            yield name

    def test_required_backends_are_available(self):
        available = set(integrity.available_crc32c_backends())
        self.assertIn("python", available)
        self.assertLessEqual(REQUIRED, available)
        if "google-crc32c" not in available:
            self.skipTest("google-crc32c (C extension) not installed")

    def test_normative_integrity_vectors_and_collision(self):
        data = load("integrity.json")
        collision = data["collision"]
        for name in self.backends():
            with self.subTest(backend=name):
                for vector in data["vectors"]:
                    raw = bytes.fromhex(vector["input_hex"])
                    self.assertEqual(integrity.crc32c(raw), int(vector["crc32c"], 16))
                original = bytes.fromhex(collision["original_hex"])
                modified = bytes.fromhex(collision["modified_hex"])
                self.assertNotEqual(original, modified)
                self.assertEqual(integrity.crc32c(original), int(collision["crc32c"], 16))
                self.assertEqual(integrity.crc32c(modified), int(collision["crc32c"], 16))

    def test_wire_vector_frame_crcs(self):
        frames = [bytes.fromhex(v["frame_hex"]) for v in load("wire-messages.json")["vectors"]]
        self.assertGreater(len(frames), 10)
        for name in self.backends():
            with self.subTest(backend=name):
                for raw in frames:
                    self.assertEqual(integrity.crc32c(memoryview(raw)[:-4]), int.from_bytes(raw[-4:], "big"))

    def test_lengths_splits_and_buffer_types(self):
        rng = random.Random(32)
        inputs = [b"", b"\x00", b"\xff", bytes(range(256))]
        inputs += [rng.randbytes(n) for n in list(range(1, 80)) + [255, 256, 257, 4095, 4096, 4097, 65536]]
        inputs.append(rng.randbytes((1 << 20) + 7))
        expected = [REFERENCE(data, 0) for data in inputs]
        for name in self.backends():
            with self.subTest(backend=name):
                for data, value in zip(inputs, expected):
                    self.assertEqual(integrity.crc32c(data), value)
                    self.assertEqual(integrity.crc32c(bytearray(data)), value)
                    self.assertEqual(integrity.crc32c(memoryview(b"?" + data)[1:]), value)
                    if data:
                        cut = rng.randrange(len(data) + 1)
                        self.assertEqual(integrity.crc32c(data[cut:], integrity.crc32c(data[:cut])), value)
                parts = [rng.randbytes(rng.randrange(300)) for _ in range(50)]
                chained = 0
                for part in parts:
                    chained = integrity.crc32c(part, chained)
                self.assertEqual(chained, REFERENCE(b"".join(parts), 0))
                words = array.array("I", range(1000))
                self.assertEqual(integrity.crc32c(words), REFERENCE(words.tobytes(), 0))
                self.assertEqual(integrity.crc32c(memoryview(bytes(12)).cast("B", (3, 4))), REFERENCE(bytes(12), 0))

    def test_previous_boundaries_and_invalid_input(self):
        rng = random.Random(33)
        data = rng.randbytes(1000)
        anchors = [0, 1, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFE, 0xFFFFFFFF] + [rng.getrandbits(32) for _ in range(50)]
        for name in self.backends():
            with self.subTest(backend=name):
                for previous in anchors:
                    self.assertEqual(integrity.crc32c(b"", previous), previous)
                    self.assertEqual(integrity.crc32c(data, previous), REFERENCE(data, previous))
                for previous in (-1, 1 << 32, 1 << 64):
                    with self.assertRaises(ValueError):
                        integrity.crc32c(data, previous)
                for bad in ("abc", 5, None, memoryview(bytes(16))[::2]):
                    with self.assertRaises(TypeError):
                        integrity.crc32c(bad)


class BackendSelection(unittest.TestCase):
    def setUp(self):
        self.saved = (integrity.crc32c_backend(), dict(integrity._LOADERS), dict(integrity._cache),
                      dict(integrity._errors))

    def tearDown(self):
        name, loaders, cache, errors = self.saved
        for target, value in ((integrity._LOADERS, loaders), (integrity._cache, cache), (integrity._errors, errors)):
            target.clear()
            target.update(value)
        integrity.set_crc32c_backend(name)

    def install(self, name, impl):
        integrity._LOADERS[name] = lambda: impl
        integrity._cache.pop(name, None)
        integrity._errors.pop(name, None)

    def test_explicit_python_and_unknown_names(self):
        self.assertEqual(integrity.set_crc32c_backend("python"), "python")
        self.assertEqual(integrity.crc32c_backend(), "python")
        before = integrity.crc32c_backend()
        for bad in ("", "crc32", "zlib", "Python"):
            with self.assertRaises(ValueError):
                integrity.set_crc32c_backend(bad)
        self.assertEqual(integrity.crc32c_backend(), before)

    def test_ordinary_crc32_is_rejected(self):
        import zlib
        self.install("google-crc32c", lambda data, previous: zlib.crc32(data, previous))
        integrity.set_crc32c_backend("python")
        with self.assertRaisesRegex(ImportError, "self-test"):
            integrity.set_crc32c_backend("google-crc32c")
        self.assertEqual(integrity.crc32c_backend(), "python")
        self.assertEqual(integrity.set_crc32c_backend("auto"), "python")

    def test_package_without_c_extension_is_unavailable(self):
        fake = types.ModuleType("google_crc32c")
        fake.implementation = "python"
        saved = sys.modules.get("google_crc32c")
        sys.modules["google_crc32c"] = fake
        integrity._LOADERS["google-crc32c"] = integrity._load_google
        integrity._cache.pop("google-crc32c", None)
        integrity._errors.pop("google-crc32c", None)
        try:
            with self.assertRaisesRegex(ImportError, "C extension"):
                integrity.set_crc32c_backend("google-crc32c")
            self.assertEqual(integrity.available_crc32c_backends(), ("python",))
        finally:
            if saved is None:
                sys.modules.pop("google_crc32c", None)
            else:
                sys.modules["google_crc32c"] = saved

    def test_auto_prefers_a_passing_accelerated_backend(self):
        self.install("google-crc32c", lambda data, previous: REFERENCE(data, previous))
        self.assertEqual(integrity.set_crc32c_backend("auto"), "google-crc32c")
        self.assertEqual(integrity.crc32c(b"123456789"), 0xE3069283)

    def run_import(self, value):
        env = dict(os.environ, PYTHONPATH=str(Path(integrity.__file__).resolve().parents[1]))
        env[integrity.BACKEND_ENV] = value
        return subprocess.run([sys.executable, "-c", "import tacr.integrity as i; print(i.crc32c_backend())"],
                              env=env, capture_output=True, text=True)

    def test_environment_selection(self):
        result = self.run_import("python")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "python"))
        result = self.run_import("auto")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), integrity.available_crc32c_backends()[0])
        self.assertNotEqual(self.run_import("no-such-backend").returncode, 0)
        if "google-crc32c" not in integrity.available_crc32c_backends():
            result = self.run_import("google-crc32c")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unavailable", result.stderr)


if __name__ == "__main__":
    unittest.main()
