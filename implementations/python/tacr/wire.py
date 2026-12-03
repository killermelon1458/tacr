"""TACR V1 Draft 2 encoding, capacity and contextual message validation."""

import struct
from dataclasses import dataclass
from enum import IntEnum

from .chunks import Layout
from .integrity import crc32c, sha256

MAX_FRAME = (1 << 32) - 1
MAX_SHA_LENGTH = (1 << 61) - 1
EMPTY_SHA = sha256(b"").digest()
_PREFIX = b"TACR-V1-SHA256\0"
_HEADER = struct.Struct(">4sBBH16sI")
_GEOMETRY = struct.Struct(">QII32s")
_U32 = struct.Struct(">I")


class Kind(IntEnum):
    MANIFEST = 1
    REQUEST_MANIFEST = 2
    DATA = 3
    REQUEST_DATA = 4
    REQUEST_RECOVERY = 5
    RECOVERY_MANIFEST = 6
    COMPLETE = 7
    COMPLETE_ACK = 8


class InvalidFrame(ValueError):
    """A local validation outcome. No protocol reply is implied."""


def bitmap_bytes(count: int) -> int:
    return (count + 7) // 8


def indexes(mask: int):
    """Yield set positions in increasing order."""
    if type(mask) is not int or mask < 0:
        raise ValueError("bitmap must be a nonnegative integer")
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def _budget(budget):
    if type(budget) is not int or not 112 <= budget <= MAX_FRAME:
        raise InvalidFrame("message_budget")


def capacity(budget: int, chunk_size: int) -> tuple[int, int]:
    _budget(budget)
    if type(chunk_size) is not int or not 1 <= chunk_size <= budget - 36:
        raise InvalidFrame("chunk_size")
    count = min((budget - 112) // 4, (budget - 64) // 32)
    return count, chunk_size * count


def layout_for(length: int, chunk_size: int, budget: int) -> Layout:
    count, _ = capacity(budget, chunk_size)
    if type(length) is not int or not 0 <= length <= MAX_SHA_LENGTH:
        raise InvalidFrame("object_length")
    layout = Layout(length, chunk_size)
    if layout.count > count:
        raise InvalidFrame("layout_capacity")
    return layout


def minimum_budget(layout: Layout) -> int:
    return max(112 + 4 * layout.count, 64 + 32 * layout.count, 36 + layout.chunk_size)


def minimum_tight_chunk(length: int, cap: int = MAX_FRAME) -> int:
    """Smallest C that fits an object with B = C + 36 and B <= cap."""
    _budget(cap)
    if type(length) is not int or not 0 <= length <= MAX_SHA_LENGTH:
        raise InvalidFrame("object_length")
    lo, hi = 76, cap - 36
    if minimum_budget(Layout(length, hi)) > cap:
        raise InvalidFrame("layout_capacity")
    while lo < hi:
        mid = (lo + hi) // 2
        if minimum_budget(Layout(length, mid)) <= mid + 36:
            hi = mid
        else:
            lo = mid + 1
    return lo


@dataclass(frozen=True, slots=True)
class Envelope:
    kind: Kind
    transfer_id: bytes
    raw: bytes

    @property
    def header(self) -> memoryview:
        return memoryview(self.raw)[:28]

    @property
    def payload(self) -> memoryview:
        return memoryview(self.raw)[28:-4]


@dataclass(frozen=True, slots=True)
class Manifest:
    transfer_id: bytes
    layout: Layout
    budget: int
    digest: bytes
    tag: bytes
    frame: bytes

    @property
    def crc_list(self) -> memoryview:
        return memoryview(self.frame)[76:-36]

    def crc(self, index: int) -> int:
        self.layout.span(index)
        return _U32.unpack_from(self.frame, 76 + 4 * index)[0]


@dataclass(frozen=True, slots=True)
class Recovery:
    frame: bytes

    def digest(self, index: int) -> bytes:
        return self.frame[28 + 32 * index:60 + 32 * index]


def decode(raw: bytes, cap: int = MAX_FRAME) -> Envelope:
    if type(raw) is not bytes:
        raise TypeError("frames must be immutable bytes")
    if not 32 <= len(raw) <= min(cap, MAX_FRAME):
        raise InvalidFrame("frame_size")
    magic, version, kind, reserved, transfer_id, length = _HEADER.unpack_from(raw)
    if magic != b"TACR":
        raise InvalidFrame("magic")
    if version != 1:
        raise InvalidFrame("version")
    try:
        kind = Kind(kind)
    except ValueError:
        raise InvalidFrame("type") from None
    if reserved:
        raise InvalidFrame("reserved")
    if length != len(raw) - 32:
        raise InvalidFrame("payload_length")
    if crc32c(memoryview(raw)[:-4]) != _U32.unpack_from(raw, len(raw) - 4)[0]:
        raise InvalidFrame("crc")
    return Envelope(kind, transfer_id, raw)


def _tag(header, binding=b"", body=b""):
    digest = sha256(_PREFIX)
    digest.update(header)
    digest.update(binding)
    digest.update(body)
    return digest.digest()


def _encode(kind, transfer_id, *parts, binding=None):
    if type(transfer_id) is not bytes or len(transfer_id) != 16:
        raise ValueError("transfer ID must be 16 immutable bytes")
    payload_length = sum(map(len, parts)) + (32 if binding is not None else 0)
    if payload_length > MAX_FRAME - 32:
        raise InvalidFrame("frame_size")
    header = _HEADER.pack(b"TACR", 1, kind, 0, transfer_id, payload_length)
    if binding is not None:
        if len(parts) > 1:
            raise ValueError("tagged message accepts one body")
        parts += (_tag(header, binding, parts[0] if parts else b""),)
    checksum = crc32c(header)
    for part in parts:
        checksum = crc32c(part, checksum)
    return b"".join((header, *parts, _U32.pack(checksum)))


def encode_manifest(transfer_id, layout, budget, digest, crc_list) -> bytes:
    layout_for(layout.length, layout.chunk_size, budget)
    if len(crc_list) != layout.count * 4 or len(digest) != 32:
        raise InvalidFrame("manifest_length")
    if not layout.length and digest != EMPTY_SHA:
        raise InvalidFrame("empty_digest")
    body = _GEOMETRY.pack(layout.length, layout.chunk_size, budget, digest) + bytes(crc_list)
    return _encode(Kind.MANIFEST, transfer_id, body, binding=b"")


def parse_manifest(frame: Envelope) -> Manifest:
    payload = frame.payload
    if frame.kind is not Kind.MANIFEST or len(payload) < 80 or (len(payload) - 80) % 4:
        raise InvalidFrame("manifest_length")
    count = (len(payload) - 80) // 4
    length, chunk_size, budget, digest = _GEOMETRY.unpack_from(payload)
    capacity(budget, chunk_size)
    if length > MAX_SHA_LENGTH:
        raise InvalidFrame("object_length")
    layout = Layout(length, chunk_size)
    if layout.count != count:
        raise InvalidFrame("manifest_length")
    if len(frame.raw) > budget:
        raise InvalidFrame("ordinary_budget")
    if count > (budget - 64) // 32:
        raise InvalidFrame("recovery_budget")
    if length == 0 and digest != EMPTY_SHA:
        raise InvalidFrame("empty_digest")
    tag = bytes(payload[-32:])
    if _tag(frame.header, body=payload[:-32]) != tag:
        raise InvalidFrame("manifest_tag")
    return Manifest(frame.transfer_id, layout, budget, digest, tag, frame.raw)


def encode_control(kind: Kind, transfer_id: bytes) -> bytes:
    if kind not in (Kind.REQUEST_MANIFEST, Kind.REQUEST_RECOVERY):
        raise ValueError("not an empty control message")
    return _encode(kind, transfer_id)


def encode_data(manifest: Manifest, index: int, data) -> bytes:
    if len(data) != manifest.layout.span(index)[1]:
        raise InvalidFrame("data_length")
    return _encode(Kind.DATA, manifest.transfer_id, _U32.pack(index), data)


def encode_request(manifest: Manifest, mask: int) -> bytes:
    if not 0 < mask or mask.bit_length() > manifest.layout.count:
        raise InvalidFrame("invalid bitmap")
    return _encode(Kind.REQUEST_DATA, manifest.transfer_id,
                   mask.to_bytes(bitmap_bytes(manifest.layout.count), "little"))


def encode_recovery(manifest: Manifest, hashes) -> bytes:
    if len(hashes) != 32 * manifest.layout.count:
        raise InvalidFrame("recovery_length")
    return _encode(Kind.RECOVERY_MANIFEST, manifest.transfer_id, hashes, binding=manifest.tag)


def encode_completion(kind: Kind, transfer_id: bytes, manifest_tag: bytes) -> bytes:
    if kind not in (Kind.COMPLETE, Kind.COMPLETE_ACK) or len(manifest_tag) != 32:
        raise ValueError("invalid completion binding")
    return _encode(kind, transfer_id, binding=manifest_tag)


def check_binding(frame, budget, transfer_id):
    if len(frame.raw) > budget:
        raise InvalidFrame("transfer_budget")
    if frame.transfer_id != transfer_id:
        raise InvalidFrame("transfer_id")


def parse_message(frame: Envelope, manifest: Manifest):
    """Decode a known transfer's payload. The caller resolves phase first."""
    check_binding(frame, manifest.budget, manifest.transfer_id)
    kind, payload = frame.kind, frame.payload
    count = manifest.layout.count
    if kind in (Kind.REQUEST_MANIFEST, Kind.REQUEST_RECOVERY):
        if payload:
            raise InvalidFrame("control_length")
        return None
    if kind is Kind.REQUEST_DATA:
        if len(payload) != bitmap_bytes(count):
            raise InvalidFrame("bitmap_length")
        if count % 8 and payload[-1] >> (count % 8):
            raise InvalidFrame("bitmap_padding")
        mask = int.from_bytes(payload, "little")
        if not mask:
            raise InvalidFrame("bitmap_empty")
        return mask
    if kind is Kind.DATA:
        if len(payload) < 4:
            raise InvalidFrame("data_index_length")
        index = _U32.unpack_from(payload)[0]
        if index >= count:
            raise InvalidFrame("data_index")
        if len(payload) - 4 != manifest.layout.span(index)[1]:
            raise InvalidFrame("data_length")
        return index, payload[4:]
    if kind is Kind.RECOVERY_MANIFEST:
        if len(payload) != 32 * count + 32:
            raise InvalidFrame("recovery_length")
        if _tag(frame.header, manifest.tag, payload[:-32]) != payload[-32:]:
            raise InvalidFrame("recovery_tag")
        return Recovery(frame.raw)
    check_completion(frame, manifest.tag)


def check_completion(frame: Envelope, manifest_tag: bytes) -> None:
    if frame.kind not in (Kind.COMPLETE, Kind.COMPLETE_ACK) or len(frame.payload) != 32:
        raise InvalidFrame("completion_length")
    if _tag(frame.header, manifest_tag) != frame.payload:
        raise InvalidFrame("completion_tag")
