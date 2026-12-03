"""Local checkpoints and the volatile store."""

from dataclasses import dataclass
from enum import StrEnum

from .chunks import Layout
from .storage import MemoryDestination
from .wire import Manifest, Recovery

Key = tuple[str, bytes]


class Phase(StrEnum):
    PREPARING = "PREPARING"
    OFFERED = "OFFERED"
    RECEIVING = "RECEIVING"
    VERIFY_NORMAL = "VERIFY_NORMAL"
    WAIT_RECOVERY = "WAIT_RECOVERY"
    SCAN_RECOVERY = "SCAN_RECOVERY"
    REPAIR = "REPAIR"
    VERIFY_REPAIR = "VERIFY_REPAIR"
    VERIFIED = "VERIFIED"
    VERIFIED_UNCONFIRMED_EXPIRED = "VERIFIED_UNCONFIRMED_EXPIRED"
    CONFIRMED = "CONFIRMED"
    SENT_COMPLETE = "SENT_COMPLETE"
    FAILED = "FAILED"
    ABANDONED = "ABANDONED"


SUCCESS = {Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED, Phase.CONFIRMED}
TERMINAL = SUCCESS | {Phase.SENT_COMPLETE, Phase.FAILED, Phase.ABANDONED}
RECEIVE_DATA = {Phase.RECEIVING, Phase.REPAIR}
RECOVER = {Phase.SCAN_RECOVERY, Phase.REPAIR, Phase.VERIFY_REPAIR}
RECEIVE_ACTIVE = RECEIVE_DATA | RECOVER | {Phase.VERIFY_NORMAL, Phase.WAIT_RECOVERY}


@dataclass(frozen=True, slots=True)
class Record:
    phase: Phase
    sender: bool
    length: int
    size: int
    budget: int
    binding: bytes
    manifest: Manifest | None = None
    recovery: Recovery | None = None
    valid: int = 0
    revision: int = 0
    tag: bytes = b""
    digest: bytes = b""
    reason: str | None = None

    @property
    def layout(self):
        return self.manifest.layout if self.manifest is not None else Layout(self.length, self.size)

    @property
    def count(self):
        return self.layout.count


class MemoryStore:
    """Checkpoints and storage survive reuse of this object in one process."""

    def __init__(self):
        self._records = {}
        self._sources = {}
        self._destinations = {}

    def check_limits(self, limits):
        pass

    def load(self):
        return dict(self._records)

    def install(self, key, record, *, source=None, destination=None):
        if key in self._records:
            raise ValueError("duplicate local key")
        if record.binding in self._sources or record.binding in self._destinations:
            raise ValueError("duplicate storage binding")
        if record.sender:
            self._sources[record.binding] = source
        else:
            if destination is None:
                destination = MemoryDestination(record.length)
            if destination.length != record.length:
                raise ValueError("destination length does not match")
            self._destinations[record.binding] = destination
        self._records[key] = record

    def save(self, key, record):
        self._records[key] = record

    def seal_and_save(self, key, record, destination):
        destination.seal()
        self.save(key, record)

    def source(self, record):
        return self._sources[record.binding]

    def destination(self, record):
        return self._destinations[record.binding]

    def cleanup(self, key, record):
        binding = self._records[key].binding
        if record.sender:
            self._sources.pop(binding, None)
        else:
            self._destinations.pop(binding, None)
        self.save(key, record)

    def purge(self, key):
        del self._records[key]
