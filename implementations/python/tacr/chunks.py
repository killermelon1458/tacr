"""Wire-independent integer layout and range validation."""

from dataclasses import dataclass


def check_range(total: int, offset: int, length: int) -> None:
    if (type(offset) is not int or type(length) is not int
            or not 0 <= offset <= total or not 0 <= length <= total - offset):
        raise ValueError("range outside storage")


@dataclass(frozen=True, slots=True)
class Layout:
    length: int
    chunk_size: int

    def __post_init__(self):
        if type(self.length) is not int or self.length < 0:
            raise ValueError("length must be a nonnegative integer")
        if type(self.chunk_size) is not int or self.chunk_size < 1:
            raise ValueError("chunk size must be a positive integer")

    @property
    def count(self) -> int:
        return (self.length + self.chunk_size - 1) // self.chunk_size

    def span(self, index: int) -> tuple[int, int]:
        if type(index) is not int or not 0 <= index < self.count:
            raise IndexError(index)
        offset = index * self.chunk_size
        return offset, min(self.chunk_size, self.length - offset)
