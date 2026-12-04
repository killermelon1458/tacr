# Optional native CRC-32C backend for Python

Status: accepted by the owner's 2026-12-03 assignment ("Python CRC-32C
Acceleration"), implemented in the Python library only. No wire,
specification, fixture or Kotlin change.

- **Problem.** The alpha.2 benchmark baseline (`benchmarks/REPORT.md`)
  attributes about 97 % of Python self-time to the pure-Python CRC-32C
  (6–8 MiB/s on the benchmark hosts), limiting every Python pairing to
  2–4 MiB/s.
- **Decision.** Add `google-crc32c` as an *optional* dependency
  (`tacr[accelerated]`) behind `tacr.integrity.crc32c`, keep the pure-Python
  table implementation as the always-available fallback, select
  automatically, allow explicit selection (`TACR_CRC32C_BACKEND`,
  `set_crc32c_backend`) that fails instead of falling back, and report the
  active backend (`crc32c_backend()`).
- **Why google-crc32c.** Apache-2.0 (same license as TACR); maintained by
  Google with recent releases; wheels for CPython 3.10–3.15 on Linux x86-64
  and aarch64 (manylinux2014), macOS and Windows; hardware CRC instructions
  with a native software fallback; its `extend(crc, data)` has exactly TACR's
  chaining semantics; no transitive dependencies.
- **Alternatives.** `crc32c` (ICRAR) performs the same on x86-64 and has
  broader wheels (musl, riscv64, PyPy, Windows ARM) but is LGPL-2.1-or-later;
  it could be added later as a second backend if those platforms matter. A
  new TACR-owned C extension was rejected: established libraries already
  reach memory bandwidth and a native build would add packaging and
  qualification burden. `zlib.crc32` computes ordinary CRC-32 and is not a
  substitute.
- **Safeguards.** A backend is accepted only after a known-answer self-test
  that distinguishes CRC-32C from CRC-32 and exercises incremental and
  unaligned buffers. google-crc32c's own pure-Python fallback (used when its
  C extension cannot load) is treated as unavailable. Invalid `previous`
  values raise `ValueError` and non-contiguous buffers raise `TypeError` in
  every backend.
- **Evidence.** `implementations/python/tests/test_crc32c_backends.py`,
  the full suite under each backend, interoperability against the published
  Kotlin alpha.2 code, and measurements in `benchmarks/CRC32C_REPORT.md`.
