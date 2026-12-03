"""Streaming Castagnoli CRC and standard-library SHA-256."""

from hashlib import sha256 as sha256


def _table():
    for byte in range(256):
        for _ in range(8):
            byte = (byte >> 1) ^ (0x82F63B78 if byte & 1 else 0)
        yield byte


_CRC_TABLE = tuple(_table())


def crc32c(data, previous: int = 0) -> int:
    """Use the returned CRC as previous to extend a checksum."""
    value = previous ^ 0xFFFFFFFF
    for byte in memoryview(data).cast("B"):
        value = _CRC_TABLE[(value ^ byte) & 255] ^ (value >> 8)
    return value ^ 0xFFFFFFFF
