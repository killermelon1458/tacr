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


class FileSource:
    """Application-owned immutable regular file with a persistent identity."""

    def __init__(self, path):
        import os
        import stat

        self._path = os.path.abspath(os.fsdecode(path))
        if len(os.fsencode(self._path)) > 4096:
            raise ValueError("source path exceeds 4096 bytes")
        metadata = os.stat(self._path)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("source must be a regular file")
        self._signature = self._identity(metadata)

    @staticmethod
    def _identity(metadata):
        return (metadata.st_dev, metadata.st_ino, metadata.st_size,
                metadata.st_mtime_ns, metadata.st_ctime_ns)

    @property
    def binding(self):
        return self._path, self._signature

    @classmethod
    def reopen(cls, path, signature):
        source = object.__new__(cls)
        source._path = path
        source._signature = tuple(signature)
        return source

    def _check(self, metadata):
        if self._identity(metadata) != self._signature:
            raise SourceChanged("file source identity changed")

    @property
    def length(self):
        import os

        try:
            self._check(os.stat(self._path))
        except FileNotFoundError as error:
            raise RetryableIO("file source is unavailable") from error
        return self._signature[2]

    def read(self, offset, length):
        import os

        check_range(self._signature[2], offset, length)
        try:
            with open(self._path, "rb", buffering=0) as source:
                self._check(os.fstat(source.fileno()))
                source.seek(offset)
                data = source.read(length)
                self._check(os.fstat(source.fileno()))
                if len(data) != length:
                    raise SourceChanged("file source shortened")
                return data
        except FileNotFoundError as error:
            raise RetryableIO("file source is unavailable") from error
