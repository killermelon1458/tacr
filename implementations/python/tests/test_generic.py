import json
import random
import unittest
from pathlib import Path

from tacr.chunks import Layout
from tacr.integrity import crc32c, sha256
from tacr.reconstruction import ChunkCheck, ObjectHash, Reconstruction
from tacr.storage import BytesSource, MemoryDestination, ReadView, WriteView, read_exact

FIXTURES = Path(__file__).resolve().parents[3] / "spec/v1/test-vectors"


class GenericTests(unittest.TestCase):
    def test_layout_partition(self):
        rng = random.Random(637)
        for length, size in [(0, 3), (1, 3), (2, 3), (3, 3), (4, 3),
                             (6, 3), (11, 1), (11, 31)] + [
                                 (rng.randrange(300), rng.randrange(1, 40))
                                 for _ in range(1000)]:
            layout = Layout(length, size)
            offset = 0
            for index in range(layout.count):
                start, actual = layout.span(index)
                self.assertEqual(start, offset)
                self.assertTrue(1 <= actual <= size)
                offset += actual
            self.assertEqual(offset, length)
            for index in (-1, layout.count):
                with self.assertRaises(IndexError):
                    layout.span(index)

    def test_unbounded_and_invalid_layouts(self):
        maximum = (1 << 128) - 1
        layout = Layout(maximum, 7)
        self.assertEqual(sum(layout.span(layout.count - 1)), maximum)
        self.assertEqual(Layout(1 << 64, 1).count, 1 << 64)
        for args in ((-1, 1), (1, 0), (1, -1), (True, 1), (1, 1.5)):
            with self.assertRaises(ValueError):
                Layout(*args)

    def test_integrity_splits_and_anchors(self):
        data = b"123456789"
        self.assertEqual(crc32c(b""), 0)
        self.assertEqual(crc32c(data), 0xE3069283)
        for split in range(len(data) + 1):
            self.assertEqual(crc32c(data[split:], crc32c(data[:split])), 0xE3069283)
        self.assertEqual(sha256(b"abc").hexdigest(),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_views_and_unordered_reconstruction(self):
        destination = MemoryDestination(15)
        view = WriteView(destination, 2, 9)
        reconstruction = Reconstruction(Layout(9, 4), view)
        data = b"123456789"
        seen = set()
        for index in (2, 0, 1):
            offset, length = reconstruction.layout.span(index)
            chunk = data[offset:offset + length]
            result = reconstruction.write_chunk(index, chunk, crc32c(chunk),
                                                is_valid=seen.__contains__, commit=seen.add)
            self.assertIs(result, ChunkCheck.VALID)
        self.assertEqual(destination.read(0, 15), b"\0\0" + data + b"\0" * 4)
        self.assertIs(reconstruction.write_chunk(0, b"zzzz", crc32c(b"zzzz"),
                                                is_valid=seen.__contains__, commit=seen.add),
                      ChunkCheck.MISMATCH)
        job = ObjectHash(ReadView(destination, 2, 9), 9)
        for _ in range(4):
            self.assertIsNone(job.step(2))
        self.assertEqual(job.step(2), sha256(data).digest())
        for offset, length in [(-1, 1), (9, 1), (2, 1 << 64)]:
            with self.assertRaises(ValueError):
                view.read(offset, length)
        view.seal()
        with self.assertRaises(OSError):
            view.write(0, b"a")

    def test_short_read_and_barrier_failure(self):
        class ShortSource(BytesSource):
            def read(self, offset, length):
                return b""
        with self.assertRaises(OSError):
            read_exact(ShortSource(b"a"), 0, 1)

        class FailedSync(MemoryDestination):
            def sync(self):
                raise OSError("injected")
        seen = set()
        with self.assertRaises(OSError):
            Reconstruction(Layout(1, 1), FailedSync(1)).write_chunk(
                0, b"a", crc32c(b"a"), is_valid=seen.__contains__, commit=seen.add)
        self.assertEqual(seen, set())
