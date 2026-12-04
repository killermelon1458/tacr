"""Streaming Castagnoli CRC (CRC-32C) and standard-library SHA-256.

CRC-32C has two interchangeable backends with identical results:

``"python"``
    The dependency-free table implementation in this module. Always
    available.
``"google-crc32c"``
    The C extension of the optional ``google-crc32c`` package
    (``pip install tacr[accelerated]``): hardware CRC instructions where the
    CPU has them (SSE4.2 on x86-64) and a native portable fallback
    otherwise. Accepted only when the package's C extension loaded: the
    package's own pure-Python fallback is never used.

By default the accelerated backend is selected automatically when it is
available and passes a known-answer self-test; otherwise ``"python"`` is
used. Set the environment variable ``TACR_CRC32C_BACKEND`` to ``auto``,
``python`` or ``google-crc32c`` before importing :mod:`tacr` to choose
explicitly; an explicitly requested backend that is unavailable makes the
import fail instead of silently falling back. :func:`set_crc32c_backend`
does the same at run time, and :func:`crc32c_backend` reports the active
backend. Choose the backend at startup: switching while checksums are
being computed is safe (every backend gives the same results) but serves
no purpose.
"""

import os
import warnings
from hashlib import sha256 as sha256

__all__ = [
    "BACKEND_ENV", "available_crc32c_backends", "crc32c", "crc32c_backend",
    "set_crc32c_backend", "sha256",
]

BACKEND_ENV = "TACR_CRC32C_BACKEND"
_MASK = 0xFFFFFFFF


def _table():
    for byte in range(256):
        for _ in range(8):
            byte = (byte >> 1) ^ (0x82F63B78 if byte & 1 else 0)
        yield byte


_CRC_TABLE = tuple(_table())


def _crc32c_python(data, previous):
    value = previous ^ _MASK
    for byte in memoryview(data).cast("B"):
        value = _CRC_TABLE[(value ^ byte) & 255] ^ (value >> 8)
    return value ^ _MASK


def _load_google():
    with warnings.catch_warnings():
        # The package warns and degrades to pure Python when its C extension
        # cannot load; that case is reported below as unavailable instead.
        warnings.simplefilter("ignore", RuntimeWarning)
        import google_crc32c
    if getattr(google_crc32c, "implementation", None) != "c":
        raise ImportError("google-crc32c is installed without its C extension")
    from google_crc32c.cext import extend

    def impl(data, previous):
        try:
            return extend(previous, data)
        except BufferError as error:  # non-contiguous buffer: same exception type as "python"
            raise TypeError(str(error)) from error
    return impl


_LOADERS = {"google-crc32c": _load_google}
_ORDER = ("google-crc32c", "python")  # automatic selection preference


def _self_test(impl):
    """Known answers, incremental use and buffer types; never trust a backend blindly."""
    check = bytes(range(256)) * 17 + b"123456789"
    expected = _crc32c_python(check, 0)
    view = memoryview(bytearray(b"\x00" + check))[1:]  # unaligned, writable buffer
    ok = (impl(b"", 0) == 0
          and impl(b"123456789", 0) == 0xE3069283  # CRC-32C check value (CRC-32 is 0xCBF43926)
          and impl(b"abc", 0) == 0x364B3FB7
          and impl(check, 0) == expected
          and impl(view, 0) == expected
          and impl(check[1000:], impl(check[:1000], 0)) == expected
          and impl(b"", 0x12345678) == 0x12345678
          and impl(b"\x00" * 32, 0) == 0x8A9136AA
          and impl(b"\xff" * 32, 0) == 0x62A8AB43)
    if not ok:
        raise ImportError("CRC-32C backend failed its known-answer self-test")


_cache = {"python": _crc32c_python}
_errors = {}


def _backend(name):
    if name in _cache:
        return _cache[name]
    if name in _errors:
        raise _errors[name]
    if name not in _LOADERS:
        raise ValueError(f"unknown CRC-32C backend {name!r}; expected one of auto, {', '.join(_ORDER)}")
    try:
        impl = _LOADERS[name]()
        _self_test(impl)
    except ImportError as error:
        _errors[name] = ImportError(f"CRC-32C backend {name!r} unavailable: {error}")
        _errors[name].__cause__ = error
        raise _errors[name] from error
    _cache[name] = impl
    return impl


def available_crc32c_backends():
    """Names of the backends that load and pass the self-test, preferred first."""
    found = []
    for name in _ORDER:
        try:
            _backend(name)
        except ImportError:
            continue
        found.append(name)
    return tuple(found)


_active_name = "python"
_active = _crc32c_python


def set_crc32c_backend(name="auto"):
    """Select ``"auto"``, ``"python"`` or ``"google-crc32c"``; return the active name.

    Raises ValueError for an unknown name and ImportError when an explicitly
    requested backend is unavailable; the active backend is then unchanged.
    """
    global _active, _active_name
    if name == "auto":
        name = available_crc32c_backends()[0]
    impl = _backend(name)
    _active, _active_name = impl, name
    return name


def crc32c_backend():
    """Name of the active CRC-32C backend."""
    return _active_name


def crc32c(data, previous: int = 0) -> int:
    """CRC-32C of a C-contiguous buffer; pass a returned CRC as previous to extend it."""
    if not 0 <= previous <= _MASK:
        raise ValueError("previous CRC-32C must be an unsigned 32-bit value")
    return _active(data, previous)


set_crc32c_backend(os.environ.get(BACKEND_ENV, "auto").strip() or "auto")
