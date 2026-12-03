"""Exact positional storage and bounded views."""

from typing import Protocol

from .chunks import check_range


class RetryableIO(OSError):
    """The application may explicitly resume after this failure."""


class SourceChanged(OSError):
    """An existing source binding no longer identifies the original bytes."""


class Source(Protocol):
    @property
    def length(self) -> int: ...
    def read(self, offset: int, length: int) -> bytes: ...


class Destination(Source, Protocol):
    def write(self, offset: int, data: bytes) -> None: ...
    def sync(self) -> None: ...
    def seal(self) -> None: ...


def read_exact(source: Source, offset: int, length: int) -> bytes:
    check_range(source.length, offset, length)
    data = source.read(offset, length)
    if len(data) != length:
        raise OSError("short positional read")
    return data


class ReadView:
    def __init__(self, source: Source, offset: int, length: int):
        check_range(source.length, offset, length)
        self._source = source
        self._offset = offset
        self._length = length

    @property
    def length(self) -> int:
        return self._length

    def read(self, offset: int, length: int) -> bytes:
        check_range(self.length, offset, length)
        return read_exact(self._source, self._offset + offset, length)


class WriteView(ReadView):
    """Requires exclusive ownership of the view range from its backing store."""

    def __init__(self, destination: Destination, offset: int, length: int):
        super().__init__(destination, offset, length)
        self._destination = destination
        self._sealed = False

    def write(self, offset: int, data: bytes) -> None:
        if self._sealed:
            raise OSError("sealed destination")
        check_range(self.length, offset, len(data))
        self._destination.write(self._offset + offset, data)

    def sync(self) -> None:
        self._destination.sync()

    def seal(self) -> None:
        self.sync()
        self._sealed = True


class BytesSource:
    def __init__(self, data: bytes):
        self._data = bytes(data)

    @property
    def length(self) -> int:
        return len(self._data)

    def read(self, offset: int, length: int) -> bytes:
        check_range(self.length, offset, length)
        return self._data[offset:offset + length]


class MemoryDestination:
    def __init__(self, length: int):
        self._data = bytearray(length)
        self._sealed = False

    @property
    def length(self) -> int:
        return len(self._data)

    def read(self, offset: int, length: int) -> bytes:
        check_range(self.length, offset, length)
        return bytes(memoryview(self._data)[offset:offset + length])

    def write(self, offset: int, data: bytes) -> None:
        if self._sealed:
            raise OSError("sealed destination")
        check_range(self.length, offset, len(data))
        self._data[offset:offset + len(data)] = data

    def sync(self) -> None:
        pass

    def seal(self) -> None:
        self._sealed = True
