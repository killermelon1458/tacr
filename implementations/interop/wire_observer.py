"""Independent assertions over native output, with no message construction."""

from hashlib import sha256
from struct import unpack_from

POLYNOMIAL = 0x82F63B78
TAG_PREFIX = b"TACR-V1-SHA256\0"

# Nibble lookup derived from four reflected single-bit steps.
_NIBBLES = []
for nibble in range(16):
    remainder = nibble
    for _ in range(4):
        remainder = (remainder >> 1) ^ (POLYNOMIAL if remainder & 1 else 0)
    _NIBBLES.append(remainder)


def checksum(data):
    remainder = 0xFFFFFFFF
    for octet in data:
        remainder ^= octet
        remainder = (remainder >> 4) ^ _NIBBLES[remainder & 15]
        remainder = (remainder >> 4) ^ _NIBBLES[remainder & 15]
    return remainder ^ 0xFFFFFFFF


class WireObserver:
    def __init__(self, transfers):
        self.transfers = {t.identifier: t for t in transfers}
        self.manifests = {}

    def inspect(self, raw, side):
        assert len(raw) >= 32 and raw[:5] == b"TACR\x01" and raw[6:8] == b"\0\0"
        kind = raw[5]
        assert 1 <= kind <= 8
        key = raw[8:24].hex()
        transfer = self.transfers.get(key)
        assert transfer is not None, ("unexpected wire transfer", side, key)
        assert len(raw) <= transfer.budget
        assert side == (transfer.sender if kind in (1, 3, 6, 8) else transfer.receiver)
        payload_length, = unpack_from(">I", raw, 24)
        assert payload_length == len(raw) - 32
        crc, = unpack_from(">I", raw, len(raw) - 4)
        assert checksum(memoryview(raw)[:-4]) == crc, ("outgoing CRC", side, key, kind)
        payload = memoryview(raw)[28:-4]
        n = (len(transfer.data) + transfer.chunk - 1) // transfer.chunk
        m = self.manifests.get(key)
        if kind == 1:
            assert len(payload) == 80 + 4 * n
            length, chunk, budget = unpack_from(">QII", payload)
            assert (length, chunk, budget) == (len(transfer.data), transfer.chunk, transfer.budget)
            expected_tag = sha256(TAG_PREFIX + raw[:28] + payload[:-32]).digest()
            assert payload[-32:] == expected_tag
            if m is None:
                assert payload[16:48] == sha256(transfer.data).digest()
                for i in range(n):
                    expected_chunk = transfer.data[i * chunk:(i + 1) * chunk]
                    assert unpack_from(">I", payload, 48 + i * 4)[0] == checksum(expected_chunk)
                self.manifests[key] = expected_tag
            else:
                assert expected_tag == m, "manifest changed while offering"
        elif kind in (2, 5):
            assert len(payload) == 0
        elif kind == 3:
            assert len(payload) >= 4
            index, = unpack_from(">I", payload)
            assert index < n
            expected_chunk = transfer.data[index * transfer.chunk:(index + 1) * transfer.chunk]
            assert payload[4:] == expected_chunk
        elif kind == 4:
            assert len(payload) == (n + 7) // 8
            bitmap = int.from_bytes(payload, "little")
            assert bitmap and bitmap.bit_length() <= n
        else:
            assert m is not None, "tag without observed ordinary manifest"
            if kind == 6:
                assert len(payload) == 32 * n + 32
                for i in range(n):
                    expected = sha256(transfer.data[i * transfer.chunk:(i + 1) * transfer.chunk]).digest()
                    assert payload[32 * i:32 * (i + 1)] == expected
            else:
                assert len(payload) == 32
            assert payload[-32:] == sha256(TAG_PREFIX + raw[:28] + m + payload[:-32]).digest()
