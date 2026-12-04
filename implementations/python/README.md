# TACR V1 for Python

This library implements TACR V1 Draft 2 as reviewed at
`0afdc1ff9bf2928e71a0708ace9517a31080f35f`, and conforms to the text-only
M6 clarifications in `cbd975a`. The application supplies message
delivery, routing, admission, scheduling, deadlines and any security it
requires. The package has no required third-party runtime dependencies;
an optional native [CRC-32C backend](#crc-32c-backends) is used when installed.

The supported Python range is CPython 3.11 and later in the 3.x series.
Independent qualification ran on CPython 3.12.3. The SQLite adapter
requires POSIX file locking, SQLite with `blobopen` support, and a local
filesystem that honors SQLite's locking and sync operations. The core and
memory adapter do not depend on POSIX facilities. Qualification ran on
x86-64 Linux only.

## Installation and packaging

Library version `0.1.0a2` (PEP 440 form of `0.1.0-alpha.2`) implements the
TACR V1 Draft 2 wire protocol. The library version is independent of the
wire version, and the wire specification is not frozen. There are no
required third-party runtime dependencies.

```sh
python3 -m pip install tacr-0.1.0a2-py3-none-any.whl   # from a local wheel
python3 -m pip install ./implementations/python         # or from a checkout
```

Build from a clean export with setuptools 77 or later (PEP 639 license
metadata). The wheel is byte-reproducible for a fixed `SOURCE_DATE_EPOCH`
and setuptools version; the 0.1.0a2 release artifacts use `1796342400`
and setuptools 84.2.1. The sdist archive is not byte-reproducible
(the archive records build-time metadata); its extracted contents are.

```sh
mkdir tacr-src && git archive HEAD implementations/python | tar -x -C tacr-src
cd tacr-src/implementations/python
SOURCE_DATE_EPOCH=1796342400 python3 -c \
  "from setuptools import build_meta as b; b.build_wheel('dist'); b.build_sdist('dist')"
```

The test suite reads the normative fixtures from `spec/v1` in the repository
and is not runnable from the sdist alone:
`PYTHONPATH=implementations/python python3 -m unittest discover -s implementations/python/tests`.

The development tree is version `0.1.0a3.dev0`. It is unreleased and differs
from `0.1.0a2` only by the optional CRC-32C backend described below.

## CRC-32C backends

The pure-Python CRC-32C (6–8 MiB/s on the benchmark hosts) is the dominant cost of Python
transfers. An optional native backend is used automatically when it is
installed; TACR itself still has no required third-party dependency.

```sh
python3 -m pip install "./implementations/python[accelerated]"   # adds google-crc32c (Apache-2.0)
```

| Backend | Source | Measured `crc32c()` throughput (64 KiB buffers) |
| --- | --- | --- |
| `python` | Built in; always available | 8.2 MiB/s (Ryzen 7 3800XT), 5.9 MiB/s (i5-2500S) |
| `google-crc32c` | C extension of [google-crc32c](https://pypi.org/project/google-crc32c/): SSE4.2 on x86-64 (runtime-detected, with a native portable fallback); upstream also uses ARMv8 CRC instructions on aarch64 (not tested here) | 28 GiB/s (Ryzen 7 3800XT), 22 GiB/s (i5-2500S) |

Selection rules:

- **Automatic (default).** `google-crc32c` is used when its C extension
  loads and passes a known-answer self-test, otherwise `python`. If
  google-crc32c is installed but degraded to its own pure-Python code, TACR
  treats it as unavailable.
- **Explicit.** Set `TACR_CRC32C_BACKEND=python`, `google-crc32c` or `auto`
  before importing `tacr`, or call
  `tacr.integrity.set_crc32c_backend(name)`. An explicitly requested backend
  that is unavailable raises `ImportError` instead of falling back.
- **Observable.** `tacr.integrity.crc32c_backend()` returns the active
  backend and `available_crc32c_backends()` lists the usable ones.

Both backends compute CRC-32C (Castagnoli), never ordinary CRC-32, and give
identical results, including incremental use, empty input, every 32-bit
starting value and the deliberate collision fixture. The choice affects only
speed: wire bytes, manifests, validation and durability are unchanged, and
peers need not use the same backend. To qualify both, run the suite once per
backend with the extra installed:

```sh
for b in python google-crc32c; do
  TACR_CRC32C_BACKEND=$b TACR_REQUIRE_CRC32C_BACKENDS=google-crc32c \
    PYTHONPATH=implementations/python python3 -m unittest discover -s implementations/python/tests
done
```

## Application API

| Operation | Behavior |
| --- | --- |
| `Engine(store=None, limits=None, id_factory=...)` | Use a private memory store by default. Pass an open `SQLiteStore` for persistent transfers. One engine owns a store at a time. |
| `create_send(context, source, chunk_size, budget)` | Reserve resources and return the new 16-byte ID. Preparation runs in `step()`. Keep the source immutable until release is eligible. |
| `receive(context, frame)` | Supply one immutable `bytes` frame. Returns an `InputResult` containing a new offer handle, a local diagnostic, or neither. |
| `offers()`, `accept(offer, destination=None)`, `reject(offer)` | Inspect pending offers and admit or retire the exact live handle. Use `reject` for pending-offer expiration. The memory backend accepts a private application-owned destination. SQLite allocates its own destination during admission. |
| `request_manifest(context, id)` | Queue one bounded solicitation for an application-known ID that has no local offer or transfer. |
| `step()` | Service one preparation, recovery, revalidation or whole-object verification step. Returns the serviced key, or `None` when no work is ready. |
| `pull()` | Return at most one `(context, frame)` pair. Handoff clears that item of pending work. |
| `missing(context, id)`, `retry(context, id, selection=None)` | Enumerate current holes in a receiving phase. Retry selects all holes by default, or the subset given by the application. It reoffers, requests recovery, resumes paused work, or reasserts completion as appropriate. |
| `status(context, id)`, `verified_output(context, id)` | Query committed phase, progress, verification, confirmation and local reason. Get a read-only checked range view of an available verified object. Handle output I/O errors separately from historical transfer status. |
| `resume(context, id)`, `set_limits(limits)` | Explicitly resume paused work under compatible resources. A smaller frame cap pauses active receivers whose declared budget exceeds it. Restored active transfers also recheck limits before service. |
| `cancel(context, id)`, `expire(context, id)` | Commit local abandonment or end the verification-confirmation wait. |
| `release_output(context, id)`, `purge(context, id, release_output=False)` | Explicitly release verified storage or purge a retained terminal record. Purge may release its output when requested. An unconfirmed record in the active confirmation window can be expired before purge. |

Contexts are stable nonempty UTF-8 strings of at most 128 Unicode
characters. Use the same context on every delivery path. New offers are
reported once per pending incarnation. `TransferError` gives local refusal
reasons such as `STALE_OFFER` and `RESOURCES`. I/O errors from explicit
storage operations propagate as exceptions. Incoming malformed frames
return diagnostics and have no wire reply. The `progress` field changes
for a newly validated chunk or a forward durable phase transition. The application
can use it with its own clock and policy; restore hides validation progress
until revalidation has committed. `completed_recovery_passes` counts
successful recovery list generations in the current engine incarnation. Output views may become unavailable
after release or store closure.

For a complete in-memory integration, run the example from the repository
root.

```sh
PYTHONPATH=implementations/python python3 implementations/python/examples/in_memory.py
```

For a persistent integration with SQLite stores, a lossy in-memory
transport, explicit admission, application retries, a receiver restart,
verified-output handoff, acknowledgment and purge, run
`python3 implementations/python/examples/persistent_exchange.py` (it works
against an installed wheel without `PYTHONPATH`). The repository's
`docs/INTEGRATION.md` explains the application responsibilities in more
detail.

Use these same calls with durable storage. On restart, reopen the same
database and construct a new engine. Reapply application deadlines, service
`step()`, and explicitly retry live obligations. Pending offers need fresh
admission. Stop using the engine before closing its store.

```python
from tacr import Engine, FileSource
from tacr.sqlite_store import SQLiteStore

with SQLiteStore("outbound.db") as store:
    engine = Engine(store)
    transfer_id = engine.create_send(
        "stable-routing-context", FileSource("snapshot.bin"), 65500, 65536
    )
    while engine.step() is not None:
        pass
    context, offer_frame = engine.pull()
    # The application delivers offer_frame in context.
```

For a resumable integration, reuse the database on restart and query the
saved transfer rather than calling `create_send` again. An application
should copy a verified output to its own durable storage and complete any
idempotent handoff before calling `release_output`.

## Architecture and resource profile

`chunks`, `integrity`, `storage` and `reconstruction` are wire-independent.
Python integers allow mathematical ranges wider than V1. Storage range
views translate offsets without copying the backing object. `wire` owns
the canonical codec, bitmap encoding and V1 capacity. `engine` owns
admission, lifecycle, repair, scheduling and output handoff. `records` and
`sqlite_store` manage application-local checkpoint and storage semantics.

Default limits cover the general-purpose V1 operating profile for every
valid shape through 65,536 bytes of message budget and 1 MiB of object data.
They allow objects through 16 MiB where the selected geometry fits. The
following defaults are configurable through `Limits`.

| Policy | Default |
| --- | --- |
| Message budget, chunk size, count | 65,536 bytes, 65,500 bytes, 2,046 chunks |
| Active transfers | 16 total, 8 per context |
| Pending offers and solicitations | 16 of each total, 8 of each per context |
| Record slots | 64, shared by active and retained records. Each admitted transfer reserves its future terminal slot. |
| Aggregate logical storage | 128 MiB, charged for retained destinations and active source bindings, including pending cleanup |
| Aggregate metadata | 16 MiB reservation, including both manifest forms and their scratch space and bitmaps |
| Whole-object hash step | 65,536 bytes |

Sender preparation, recovery generation and receiver scanning read at most
one logical chunk per step. Finalization of a manifest processes one
bounded message. Whole-object hashing reads at most the configured hash
quantum per step. SQLite admission reserves the object in a single database
transaction, which can block in proportion to its size. Database commits
and file I/O are synchronous. Pulls retain a round-robin cursor across
transfers. Each continuously ready transfer receives a turn within the
number of registered keys in pulls with available I/O, doubled when
explicit solicitations are also continuously queued. Within an offered
transfer each control class and DATA gets one turn in at most three such
visits. Each continuously pending DATA index gets a turn in at most N DATA
visits. These bounds concern eligible handoff under continued pulls.
Application delivery and retry policies determine end-to-end latency.

SQLite further caps configured objects at 64 MiB, frames at 1 MiB, total
records at 256, logical storage at 1 GiB and metadata at 64 MiB. The default
limits above still apply unless overridden. Its maximum database size is
1,280 MiB. Rollback journal space, SQLite page-cache overhead, source files
and filesystem overhead are additional. Deleted space may be reused in
the database rather than returned to the filesystem. The memory backend's
default destination uses an object-sized memory allocation and is
appropriate for small in-process transfers. Supply a custom range
destination or use SQLite for file-backed receiving.

## Persistence and ownership

SQLite runs in rollback-journal mode with `synchronous=EXTRA` and an
exclusive adapter lock. Use a private database directory and let SQLite
retain its journal through recovery. Keep the source path stable. The
adapter persists the source's file identity, length and modification
metadata and checks them on reopen and reads. Source files remain
application-owned and are released by dropping the binding. The application
must keep them immutable.

Admission reserves the destination and publishes metadata atomically.
Each incremental BLOB write commits before the validated bitmap commits.
The verified phase and storage seal are the same transaction. A destination
write is only allowed while its record is in a receiving phase. Terminal
success commits before source binding removal or acknowledgment handoff.
SQLite cleanup atomically clears the durable binding and deletes the exact
owned destination or source binding. A terminal record preserves a pending
obligation when cleanup cannot finish. Expiration and acknowledgment
preserve an existing verified output. The adapter validates local metadata
on reopen and adds a checksum to detect damaged checkpoint records.
Database format version 3 is specific to this unfrozen implementation.

The adapter performs conservative readback of every validated active
receiver chunk on restart, even though rolled-back SQLite writes are
isolated in its transaction failure model. While revalidating, the engine
discards wire input for that transfer without progress or replies.
Application retries recover discarded traffic. Database truncation,
external writes and storage that violates SQLite's synchronization contract
are outside the transactional failure model. Availability of retained
output is distinct from historical verified status. The test evidence
covers process termination on the tested system.

See the [qualification report](QUALIFICATION.md) for measured evidence and
the [specification issue notes](SPEC_ISSUES.md) for local decisions.

## License

Licensed under the [Apache License 2.0](LICENSE) (SPDX `Apache-2.0`). The wheel and
sdist include the license file and declare `License-Expression: Apache-2.0`.
