"""Application-driven V1 transfer engine."""

from collections import deque
from dataclasses import dataclass, replace
from functools import wraps
from secrets import token_bytes
from struct import pack
from threading import RLock

from .integrity import crc32c, sha256
from .reconstruction import ChunkCheck, ObjectHash, Reconstruction, check_chunk
from .records import (
    RECEIVE_ACTIVE, RECEIVE_DATA, RECOVER, SUCCESS, TERMINAL, Key, MemoryStore,
    Phase, Record,
)
from .storage import ReadView, RetryableIO, SourceChanged, read_exact
from .wire import (
    MAX_FRAME, InvalidFrame, Kind, Manifest, bitmap_bytes, check_binding,
    check_completion, decode, encode_completion, encode_control, encode_data,
    encode_manifest, encode_recovery, encode_request, indexes, layout_for,
    parse_manifest, parse_message,
)


class TransferError(ValueError):
    """Operation refused locally. The message is a stable reason string."""


@dataclass(frozen=True, slots=True)
class Limits:
    frame: int = 65536
    chunk: int = 65500
    object: int = 16 * 1024**2
    chunks: int = 2046
    pending: int = 16
    pending_per_context: int = 8
    active: int = 16
    active_per_context: int = 8
    records: int = 64
    storage: int = 128 * 1024**2
    metadata: int = 16 * 1024**2
    hash_step: int = 65536

    def __post_init__(self):
        for name in self.__slots__:
            value = getattr(self, name)
            if type(value) is not int or value <= 0:
                raise ValueError(f"invalid limit {name}")
        if not 32 <= self.frame <= MAX_FRAME:
            raise ValueError("invalid frame limit")


@dataclass(frozen=True, slots=True, eq=False)
class Offer:
    context: str
    manifest: Manifest

    @property
    def key(self) -> Key:
        return self.context, self.manifest.transfer_id


@dataclass(frozen=True, slots=True)
class InputResult:
    offer: Offer | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class Status:
    phase: Phase
    sender: bool
    validated: int | None
    chunks: int
    budget: int
    progress: int
    verified: bool
    confirmed: bool
    paused: str | None
    reason: str | None
    release_eligible: bool
    completed_recovery_passes: int = 0


@dataclass(slots=True)
class _ChunkJob:
    position: int = 0
    mask: int = 0
    digests: bytearray | None = None
    whole: object = None


@dataclass(slots=True)
class _Runtime:
    record: Record
    controls: int = 0
    pending: int = 0
    cursor: int = 0
    service: int = 0
    job: _ChunkJob | ObjectHash | None = None
    cache: bytes | None = None
    recovery_requested: bool = False
    completed_recovery_passes: int = 0
    revalidating: bool = False
    paused: str | None = None
    failed_reason: str | None = None


def _serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


def _all(count):
    return (1 << count) - 1


def _flag(kind):
    return 1 << kind


def _metadata(budget, count):
    # Reserve both exact frames, transient copies, three bitmaps and local bookkeeping.
    return 4 * budget + 8 * bitmap_bytes(count) + 4096


def _context(context):
    if type(context) is not str or not context or len(context) > 128:
        raise ValueError("context must be a nonempty string of at most 128 characters")
    try:
        context.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("context must encode as UTF-8") from None


def _id(transfer_id):
    if type(transfer_id) is not bytes or len(transfer_id) != 16:
        raise ValueError("transfer ID must be 16 immutable bytes")


class _VerifiedOutput(ReadView):
    def __init__(self, source, length, lock):
        super().__init__(source, 0, length)
        self._lock = lock

    def read(self, offset, length):
        with self._lock:
            return super().read(offset, length)


class Engine:
    """One owner per store, with serialized calls and bounded pull/step operations."""

    def __init__(self, store=None, limits=None, *, id_factory=token_bytes):
        self._lock = RLock()
        self._store = store if store is not None else MemoryStore()
        self._limits = limits if limits is not None else Limits()
        self._store.check_limits(self._limits)
        self._id_factory = id_factory
        self._offers = {}
        self._solicit = {}
        self._solicit_turn = False
        self._states = {}
        self._outgoing = deque()
        self._work = deque()
        for key, record in self._store.load().items():
            runtime = self._register(key, record)
            if record.phase not in TERMINAL:
                runtime.revalidating = not record.sender
                runtime.paused = "resources"
        for key, runtime in self._states.items():
            if runtime.paused:
                self.resume(*key)
            elif runtime.record.phase in {Phase.FAILED, Phase.ABANDONED, Phase.SENT_COMPLETE}:
                self._cleanup(key, runtime)

    @property
    def limits(self):
        return self._limits

    @_serialized
    def set_limits(self, limits: Limits):
        self._store.check_limits(limits)
        self._limits = limits
        for runtime in self._states.values():
            record = runtime.record
            if (record.phase in RECEIVE_ACTIVE and record.budget > limits.frame
                    and runtime.paused is None):
                runtime.paused = "resources"

    def _register(self, key, record):
        rt = _Runtime(record)
        self._states[key] = rt
        self._outgoing.append(key)
        self._work.append(key)
        return rt

    def _shape_fits(self, length, size, budget, count):
        lim = self._limits
        return (length <= lim.object and size <= lim.chunk
                and budget <= lim.frame and count <= lim.chunks)

    def _has_capacity(self, context, record, *, replacing=None, offer=None):
        lim = self._limits
        if not self._shape_fits(record.length, record.size, record.budget, record.count):
            return False
        storage = record.length
        metadata = _metadata(record.budget, record.count)
        active = 0
        local = 0
        slots = 0
        for key, rt in self._states.items():
            if key == replacing:
                continue
            slots += 1
            old = rt.record
            metadata += 4096
            if old.phase not in TERMINAL:
                if rt.paused != "resources":
                    active += 1
                    local += key[0] == context
                metadata += _metadata(old.budget, old.count) - 4096
            if old.binding:
                storage += old.length
        for candidate in self._offers.values():
            if candidate is not offer:
                metadata += len(candidate.manifest.frame) + 1024
        return (slots < lim.records and active < lim.active and local < lim.active_per_context
                and storage <= lim.storage and metadata <= lim.metadata)

    def _save(self, key, rt, record):
        self._store.save(key, record)
        rt.record = record

    def _transition(self, key, rt, phase, *, seal=None, **changes):
        if phase in TERMINAL:
            changes.setdefault("manifest", None)
            changes.setdefault("recovery", None)
            changes.setdefault("valid", 0)
        record = replace(rt.record, phase=phase, revision=rt.record.revision + 1, **changes)
        if seal is None:
            self._save(key, rt, record)
        else:
            self._store.seal_and_save(key, record, seal)
            rt.record = record
        rt.pending = rt.controls = 0
        rt.job = None
        rt.cache = None
        rt.recovery_requested = False
        rt.revalidating = False
        rt.paused = None
        rt.failed_reason = None
        if phase in {Phase.FAILED, Phase.ABANDONED, Phase.SENT_COMPLETE}:
            self._cleanup(key, rt)

    def _cleanup(self, key, rt):
        record = rt.record
        if not record.binding:
            return
        try:
            cleared = replace(record, binding=b"")
            self._store.cleanup(key, cleared)
            rt.record = cleared
        except OSError:
            # Terminal status is already durable. Keep the obligation for replay.
            pass

    def _fail(self, key, rt, reason):
        self._transition(key, rt, Phase.FAILED, reason=reason)

    def _on_io(self, key, rt, error, *, writing=False):
        if isinstance(error, RetryableIO):
            rt.paused = "io"
            if writing:
                rt.revalidating = True
                rt.job = None
            return "PAUSED_IO"
        reason = "SOURCE_CHANGED" if isinstance(error, SourceChanged) else "FATAL_IO"
        try:
            self._fail(key, rt, reason)
        except OSError:
            # Checkpoint medium unavailable. Suppress all work until explicit resumption.
            rt.paused = "checkpoint"
            rt.failed_reason = reason
        return reason

    @_serialized
    def create_send(self, context, source, chunk_size, budget):
        _context(context)
        layout = layout_for(source.length, chunk_size, budget)
        for _ in range(16):
            transfer_id = self._id_factory(16)
            _id(transfer_id)
            key = context, transfer_id
            if (key not in self._states and key not in self._offers
                    and not any(saved[1] == transfer_id and rt.record.sender
                                for saved, rt in self._states.items())):
                break
        else:
            raise TransferError("ID_COLLISION")
        record = Record(Phase.PREPARING, True, layout.length, chunk_size, budget, token_bytes(16))
        if not self._has_capacity(context, record):
            raise TransferError("RESOURCES")
        self._store.install(key, record, source=source)
        self._solicit.pop(key, None)
        self._register(key, record)
        return transfer_id

    @_serialized
    def offers(self):
        return tuple(self._offers.values())

    @_serialized
    def accept(self, offer: Offer, destination=None):
        if not isinstance(offer, Offer) or self._offers.get(offer.key) is not offer:
            raise TransferError("STALE_OFFER")
        manifest = offer.manifest
        length, size = manifest.layout.length, manifest.layout.chunk_size
        phase = Phase.RECEIVING if length else Phase.VERIFY_NORMAL
        record = Record(phase, False, length, size, manifest.budget, token_bytes(16),
                        manifest=manifest, tag=manifest.tag, digest=manifest.digest)
        if not self._has_capacity(offer.context, record, offer=offer):
            raise TransferError("RESOURCES")
        self._store.install(offer.key, record, destination=destination)
        del self._offers[offer.key]
        self._register(offer.key, record)

    @_serialized
    def reject(self, offer):
        """Retire this exact offer, for rejection or pending-offer expiration."""
        if not isinstance(offer, Offer) or self._offers.get(offer.key) is not offer:
            raise TransferError("STALE_OFFER")
        del self._offers[offer.key]

    def _receive_offer(self, key, rt, frame):
        if rt is not None:
            if rt.paused or rt.revalidating or rt.record.phase in {Phase.FAILED, Phase.ABANDONED}:
                return InputResult(reason="phase")
            if rt.record.sender:
                return InputResult(reason="ROLE_COLLISION")
        candidate = parse_manifest(frame)
        if rt is not None:
            record = rt.record
            if record.tag == candidate.tag:
                if record.phase in {Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED}:
                    rt.controls |= _flag(Kind.COMPLETE)
            elif record.phase not in TERMINAL:
                self._fail(key, rt, "MANIFEST_CONFLICT")
                return InputResult(reason="MANIFEST_CONFLICT")
            return InputResult()
        pending = self._offers.get(key)
        if pending is not None:
            return InputResult(reason="MANIFEST_CONFLICT" if pending.manifest.tag != candidate.tag else None)
        lim = self._limits
        if (len(self._offers) >= lim.pending
                or sum(k[0] == key[0] for k in self._offers) >= lim.pending_per_context
                or not self._shape_fits(candidate.layout.length, candidate.layout.chunk_size,
                                        candidate.budget, candidate.layout.count)):
            return InputResult(reason="RESOURCES")
        existing_metadata = sum(
            4096 if r.record.phase in TERMINAL else _metadata(r.record.budget, r.record.count)
            for r in self._states.values()
        ) + sum(len(o.manifest.frame) + 1024 for o in self._offers.values())
        if existing_metadata + len(frame.raw) + 1024 > lim.metadata:
            return InputResult(reason="RESOURCES")
        offer = Offer(key[0], candidate)
        self._offers[key] = offer
        self._solicit.pop(key, None)
        return InputResult(offer=offer)

    @_serialized
    def receive(self, context: str, raw: bytes) -> InputResult:
        _context(context)
        rt = None
        try:
            frame = decode(raw, self._limits.frame)
            key = context, frame.transfer_id
            rt = self._states.get(key)
            if frame.kind is Kind.MANIFEST:
                return self._receive_offer(key, rt, frame)
            if rt is None:
                return InputResult(reason="phase" if key in self._offers else "unknown")
            if rt.paused or rt.revalidating:
                return InputResult(reason="phase")
            reason = self._receive_known(key, rt, frame)
            return InputResult(reason=reason)
        except InvalidFrame as error:
            return InputResult(reason=str(error))
        except OSError as error:
            if rt is None:
                raise
            return InputResult(reason=self._on_io(key, rt, error, writing=frame.kind is Kind.DATA))

    def _receive_known(self, key, rt, frame):
        record = rt.record
        phase, kind = record.phase, frame.kind
        if record.sender:
            eligible = (phase is Phase.OFFERED and kind in {
                Kind.REQUEST_MANIFEST, Kind.REQUEST_DATA, Kind.REQUEST_RECOVERY, Kind.COMPLETE
            }) or (phase is Phase.SENT_COMPLETE and kind is Kind.COMPLETE)
        else:
            eligible = ((phase in RECEIVE_DATA and kind is Kind.DATA)
                        or (phase in RECOVER | {Phase.WAIT_RECOVERY} and kind is Kind.RECOVERY_MANIFEST)
                        or (phase in SUCCESS and kind is Kind.COMPLETE_ACK))
        if not eligible:
            return "phase"
        if kind in {Kind.COMPLETE, Kind.COMPLETE_ACK}:
            check_binding(frame, record.budget, key[1])
            check_completion(frame, record.tag)
            if phase is Phase.OFFERED:
                self._transition(key, rt, Phase.SENT_COMPLETE)
            elif kind is Kind.COMPLETE_ACK and phase is not Phase.CONFIRMED:
                self._transition(key, rt, Phase.CONFIRMED)
            if kind is Kind.COMPLETE:
                rt.controls |= _flag(Kind.COMPLETE_ACK)
            return None
        value = parse_message(frame, record.manifest)
        if kind is Kind.REQUEST_MANIFEST:
            rt.controls |= _flag(Kind.MANIFEST)
        elif kind is Kind.REQUEST_DATA:
            rt.pending |= value
        elif kind is Kind.REQUEST_RECOVERY:
            if rt.cache is None:
                rt.recovery_requested = True
            else:
                rt.controls |= _flag(Kind.RECOVERY_MANIFEST)
        elif kind is Kind.RECOVERY_MANIFEST:
            if phase is Phase.WAIT_RECOVERY:
                self._transition(key, rt, Phase.SCAN_RECOVERY, recovery=value)
            elif record.recovery.frame != value.frame:
                self._fail(key, rt, "RECOVERY_CONFLICT")
                return "RECOVERY_CONFLICT"
        elif kind is Kind.DATA:
            index, data = value
            bit = 1 << index
            if record.valid & bit:
                return None
            expected_sha = record.recovery.digest(index) if phase is Phase.REPAIR else None
            check = check_chunk(data, record.manifest.crc(index), expected_sha)
            if check is ChunkCheck.INCONSISTENT:
                self._fail(key, rt, "INTEGRITY_INCONSISTENCY")
                return "INTEGRITY_INCONSISTENCY"
            if check is ChunkCheck.MISMATCH:
                return "chunk_integrity" if expected_sha else "chunk_crc"
            destination = self._store.destination(record)
            if destination.length != record.length:
                raise OSError("destination length changed")
            reconstruction = Reconstruction(record.manifest.layout, destination)

            def commit(_):
                valid = record.valid | bit
                next_phase = phase
                if valid == _all(record.count):
                    next_phase = Phase.VERIFY_REPAIR if phase is Phase.REPAIR else Phase.VERIFY_NORMAL
                self._save(key, rt, replace(record, valid=valid, phase=next_phase,
                                            revision=record.revision + 1))
                if next_phase is not phase:
                    rt.pending = 0

            reconstruction.store_verified(index, data, commit)
        return None

    @_serialized
    def request_manifest(self, context, transfer_id):
        _context(context)
        _id(transfer_id)
        key = context, transfer_id
        if key in self._states or key in self._offers:
            raise TransferError("KNOWN_KEY")
        if key not in self._solicit and (
            len(self._solicit) >= self._limits.pending
            or sum(k[0] == context for k in self._solicit) >= self._limits.pending_per_context
        ):
            raise TransferError("RESOURCES")
        self._solicit[key] = None

    @_serialized
    def missing(self, context, transfer_id):
        rt = self._states[context, transfer_id]
        if rt.paused or rt.revalidating or rt.record.phase not in RECEIVE_DATA:
            return iter(())
        return indexes(_all(rt.record.count) ^ rt.record.valid)

    @_serialized
    def retry(self, context, transfer_id, selection=None):
        key = context, transfer_id
        rt = self._states[key]
        if rt.paused:
            self.resume(*key)
            if rt.paused:
                return
        if rt.revalidating:
            return
        phase = rt.record.phase
        if phase in RECEIVE_DATA:
            missing = _all(rt.record.count) ^ rt.record.valid
            if selection is None:
                rt.pending |= missing
            else:
                selected = 0
                for index in selection:
                    if type(index) is not int or not 0 <= index < rt.record.count:
                        raise IndexError(index)
                    selected |= 1 << index
                rt.pending |= selected & missing
            return
        kind = {Phase.OFFERED: Kind.MANIFEST, Phase.WAIT_RECOVERY: Kind.REQUEST_RECOVERY,
                Phase.VERIFIED: Kind.COMPLETE}.get(phase)
        if kind is not None:
            rt.controls |= _flag(kind)

    @_serialized
    def status(self, context, transfer_id):
        rt = self._states.get((context, transfer_id))
        if rt is None:
            return None
        r = rt.record
        validated = r.count if r.phase in SUCCESS else r.valid.bit_count()
        if rt.revalidating or (rt.paused and r.phase not in TERMINAL):
            validated = None
        return Status(r.phase, r.sender, validated, r.count, r.budget, r.revision,
                      r.phase in SUCCESS, r.phase is Phase.CONFIRMED,
                      rt.paused or ("restore" if rt.revalidating else None),
                      r.reason, r.phase in TERMINAL - SUCCESS, rt.completed_recovery_passes)

    @_serialized
    def verified_output(self, context, transfer_id):
        rt = self._states.get((context, transfer_id))
        if rt is None or rt.record.phase not in SUCCESS or not rt.record.binding:
            return None
        return _VerifiedOutput(self._store.destination(rt.record), rt.record.length, self._lock)

    @_serialized
    def resume(self, context, transfer_id):
        key = context, transfer_id
        rt = self._states[key]
        record = rt.record
        if record.phase in TERMINAL:
            if record.phase not in SUCCESS:
                self._cleanup(key, rt)
            return
        if rt.failed_reason is not None:
            try:
                self._fail(key, rt, rt.failed_reason)
            except OSError:
                pass
            return
        if not self._has_capacity(context, record, replacing=key):
            rt.paused = "resources"
            return
        rt.paused = None
        if record.sender:
            try:
                if self._store.source(record).length != record.length:
                    raise SourceChanged("source length")
            except OSError as error:
                self._on_io(key, rt, error)
                return
        if record.phase is Phase.OFFERED:
            rt.controls |= _flag(Kind.MANIFEST)

    def _abandon(self, key, reason):
        rt = self._states.get(key)
        if rt is None:
            self._solicit.pop(key, None)
            return
        if rt.record.phase is Phase.VERIFIED:
            self._transition(key, rt, Phase.VERIFIED_UNCONFIRMED_EXPIRED, reason=reason)
        elif rt.record.phase not in TERMINAL:
            self._transition(key, rt, Phase.ABANDONED, reason=reason)

    @_serialized
    def expire(self, context, transfer_id):
        self._abandon((context, transfer_id), "TIMEOUT")

    @_serialized
    def cancel(self, context, transfer_id):
        self._abandon((context, transfer_id), "CANCELLED")

    @_serialized
    def release_output(self, context, transfer_id):
        key = context, transfer_id
        rt = self._states[key]
        if rt.record.phase not in SUCCESS:
            raise TransferError("NOT_VERIFIED")
        self._cleanup(key, rt)
        if rt.record.binding:
            raise TransferError("CLEANUP_PENDING")

    @_serialized
    def purge(self, context, transfer_id, *, release_output=False):
        key = context, transfer_id
        rt = self._states[key]
        if rt.record.phase not in TERMINAL or rt.record.phase is Phase.VERIFIED:
            raise TransferError("NOT_RETAINED_TERMINAL")
        if rt.record.phase not in SUCCESS or release_output:
            self._cleanup(key, rt)
        if rt.record.binding:
            raise TransferError("RELEASE_REQUIRED")
        self._store.purge(key)
        del self._states[key]
        self._outgoing.remove(key)
        self._work.remove(key)

    def _source_chunk(self, record, source, index):
        if source.length != record.length:
            raise SourceChanged("source length")
        return read_exact(source, *record.layout.span(index))

    def _pull(self, key, rt):
        record = rt.record
        if rt.paused or rt.revalidating:
            return None
        if record.sender and record.phase is Phase.OFFERED:
            for advance in range(3):
                slot = (rt.service + advance) % 3
                flag = _flag(Kind.MANIFEST if slot == 0 else Kind.RECOVERY_MANIFEST)
                if slot == 0 and rt.controls & flag:
                    raw = record.manifest.frame
                elif slot == 1 and rt.controls & flag:
                    raw = rt.cache
                elif slot == 2 and rt.pending:
                    suffix = rt.pending >> rt.cursor
                    if suffix:
                        index = rt.cursor + (suffix & -suffix).bit_length() - 1
                    else:
                        index = (rt.pending & -rt.pending).bit_length() - 1
                    data = self._source_chunk(record, self._store.source(record), index)
                    if crc32c(data) != record.manifest.crc(index):
                        raise SourceChanged("source CRC")
                    raw = encode_data(record.manifest, index, data)
                    rt.pending ^= 1 << index
                    rt.cursor = (index + 1) % record.count
                    flag = 0
                else:
                    continue
                rt.controls &= ~flag
                rt.service = (slot + 1) % 3
                return raw
            return None
        if record.phase in RECEIVE_DATA and rt.pending:
            selected = rt.pending & ~record.valid
            rt.pending = 0
            return encode_request(record.manifest, selected) if selected else None
        if rt.controls:
            kind = Kind(rt.controls.bit_length() - 1)
            rt.controls = 0
            if kind in {Kind.COMPLETE, Kind.COMPLETE_ACK}:
                return encode_completion(kind, key[1], record.tag)
            return encode_control(kind, key[1])
        return None

    def _pull_solicit(self):
        key = next(iter(self._solicit))
        del self._solicit[key]
        self._solicit_turn = False
        return key[0], encode_control(Kind.REQUEST_MANIFEST, key[1])

    @_serialized
    def pull(self):
        """Return at most one (context, immutable frame) pair."""
        if self._solicit_turn and self._solicit:
            return self._pull_solicit()
        for _ in range(len(self._outgoing)):
            key = self._outgoing[0]
            self._outgoing.rotate(-1)
            rt = self._states[key]
            try:
                raw = self._pull(key, rt)
            except OSError as error:
                self._on_io(key, rt, error)
                return None
            if raw is not None:
                self._solicit_turn = True
                return key[0], raw
        return self._pull_solicit() if self._solicit else None

    def _sender_work(self, key, rt):
        record = rt.record
        preparing = record.phase is Phase.PREPARING
        source = self._store.source(record)
        if source.length != record.length:
            raise SourceChanged("source length")
        if rt.job is None:
            rt.job = _ChunkJob(digests=bytearray(), whole=sha256())
        job = rt.job
        if job.position < record.count:
            index = job.position
            data = self._source_chunk(record, source, index)
            checksum = crc32c(data)
            if not preparing and checksum != record.manifest.crc(index):
                raise SourceChanged("source CRC")
            job.digests.extend(pack(">I", checksum) if preparing else sha256(data).digest())
            job.whole.update(data)
            job.position += 1
            return
        digest = job.whole.digest()
        if preparing:
            layout = layout_for(record.length, record.size, record.budget)
            raw = encode_manifest(key[1], layout, record.budget, digest, job.digests)
            manifest = parse_manifest(decode(raw))
            self._transition(key, rt, Phase.OFFERED, manifest=manifest, tag=manifest.tag, digest=digest)
            rt.controls |= _flag(Kind.MANIFEST)
        elif digest != record.digest:
            raise SourceChanged("source SHA-256")
        else:
            rt.cache = encode_recovery(record.manifest, job.digests)
            rt.completed_recovery_passes += 1
            rt.recovery_requested = False
            rt.controls |= _flag(Kind.RECOVERY_MANIFEST)
            rt.job = None

    def _scan(self, key, rt, destination):
        record = rt.record
        restoring = rt.revalidating
        if rt.job is None:
            if restoring:
                destination.sync()
            rt.job = _ChunkJob(mask=record.valid)
        job = rt.job
        shifted = job.mask >> job.position
        if shifted:
            index = job.position + (shifted & -shifted).bit_length() - 1
            data = read_exact(destination, *record.manifest.layout.span(index))
            expected_sha = record.recovery.digest(index) if record.phase in RECOVER else None
            result = check_chunk(data, record.manifest.crc(index), expected_sha)
            if result is ChunkCheck.INCONSISTENT:
                self._fail(key, rt, "INTEGRITY_INCONSISTENCY")
                return
            if result is ChunkCheck.MISMATCH:
                job.mask ^= 1 << index
            job.position = index + 1
            return
        holes = job.mask != _all(record.count)
        phase = record.phase
        if restoring:
            if holes and phase is Phase.VERIFY_NORMAL:
                phase = Phase.RECEIVING
            if holes and phase is Phase.VERIFY_REPAIR:
                phase = Phase.REPAIR
            self._save(key, rt, replace(record, phase=phase, valid=job.mask))
            rt.job = None
            rt.revalidating = False
        else:
            self._transition(key, rt, Phase.REPAIR if holes else Phase.VERIFY_REPAIR, valid=job.mask)

    def _receiver_work(self, key, rt):
        record = rt.record
        destination = self._store.destination(record)
        if destination.length != record.length:
            raise OSError("destination length changed")
        if rt.revalidating or record.phase is Phase.SCAN_RECOVERY:
            self._scan(key, rt, destination)
            return
        if rt.job is None:
            rt.job = ObjectHash(destination, record.length)
        digest = rt.job.step(self._limits.hash_step)
        if digest is None:
            return
        if digest == record.digest:
            self._transition(key, rt, Phase.VERIFIED, seal=destination)
            rt.controls |= _flag(Kind.COMPLETE)
        elif record.phase is Phase.VERIFY_NORMAL:
            self._transition(key, rt, Phase.WAIT_RECOVERY)
            rt.controls |= _flag(Kind.REQUEST_RECOVERY)
        else:
            self._fail(key, rt, "INTEGRITY_INCONSISTENCY")

    @_serialized
    def step(self):
        """Run one local work step. Return its key, or None if no work is ready."""
        for _ in range(len(self._work)):
            key = self._work[0]
            self._work.rotate(-1)
            rt = self._states[key]
            if rt.paused:
                continue
            phase = rt.record.phase
            try:
                if phase is Phase.PREPARING or (phase is Phase.OFFERED and rt.recovery_requested):
                    self._sender_work(key, rt)
                elif rt.revalidating or phase in {Phase.VERIFY_NORMAL, Phase.VERIFY_REPAIR,
                                                 Phase.SCAN_RECOVERY}:
                    self._receiver_work(key, rt)
                else:
                    continue
            except OSError as error:
                self._on_io(key, rt, error)
            return key
        return None
