"""Indexed verification and reconstruction with caller-owned checkpoints."""

from enum import Enum, auto

from .chunks import Layout
from .integrity import crc32c, sha256
from .storage import Destination, Source, read_exact


class ChunkCheck(Enum):
    VALID = auto()
    MISMATCH = auto()
    INCONSISTENT = auto()


def check_chunk(data, expected_crc: int, expected_sha: bytes | None = None):
    if expected_sha is not None and sha256(data).digest() != expected_sha:
        return ChunkCheck.MISMATCH
    if crc32c(data) == expected_crc:
        return ChunkCheck.VALID
    return ChunkCheck.MISMATCH if expected_sha is None else ChunkCheck.INCONSISTENT


class ObjectHash:
    """Incrementally hash exactly the original logical bytes in order."""

    def __init__(self, source: Source, length: int):
        self.source = source
        self.length = length
        self.offset = 0
        self.hash = sha256()

    def step(self, budget: int) -> bytes | None:
        if budget < 1:
            raise ValueError("positive work budget required")
        if self.source.length != self.length:
            raise OSError("storage length changed")
        length = min(budget, self.length - self.offset)
        if length:
            self.hash.update(read_exact(self.source, self.offset, length))
            self.offset += length
        return self.hash.digest() if self.offset == self.length else None


class Reconstruction:
    """Prepare writes independently of how the caller checkpoints progress."""

    def __init__(self, layout: Layout, destination: Destination):
        if layout.length != destination.length:
            raise ValueError("destination length does not match layout")
        self.layout = layout
        self.destination = destination

    def write_chunk(self, index, data, expected_crc, expected_sha=None, *,
                    is_valid, commit):
        _, length = self.layout.span(index)
        if is_valid(index) or len(data) != length:
            return ChunkCheck.MISMATCH
        result = check_chunk(data, expected_crc, expected_sha)
        if result is ChunkCheck.VALID:
            self.store_verified(index, data, commit)
        return result

    def store_verified(self, index, data, commit):
        """Store the caller-verified bytes of a missing chunk, then publish progress."""
        offset, length = self.layout.span(index)
        if len(data) != length:
            raise ValueError("wrong chunk length")
        self.destination.write(offset, data)
        self.destination.sync()
        commit(index)
