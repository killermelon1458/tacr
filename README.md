# TACR — Transport-Agnostic Chunking and Reconstruction

TACR reliably reconstructs an arbitrary binary object on a peer, byte for byte,
over **whatever messages your application already moves**: a socket, a message
queue, a file drop, a radio link or a store-and-forward relay. TACR splits the
object into chunks, lets the receiver ask for exactly the chunks it is missing,
verifies every chunk and the whole object, and survives loss, duplication,
reordering, delay, accidental corruption and process restarts on either side.

> **Status: development prerelease `0.1.0-alpha.2`.** The TACR V1 wire
> specification (Draft 2) is **not frozen**; a later draft may change frame
> bytes. The libraries are intended for experimental and development
> integration, not production use. See [Limitations](#current-limitations).

## What TACR does

- Reconstructs objects exactly, or reports an explicit failure; it never
  reports success for wrong bytes. CRC-32C checks every chunk and frame;
  SHA-256 checks the whole object, and per-chunk SHA-256 recovery repairs the
  rare case where corrupted data still passes CRC-32C.
- Uses **receiver-driven** transfer: the sender offers a manifest, the receiver
  explicitly accepts it and requests chunks with bitmaps, the sender answers
  only what was requested.
- Tolerates loss, duplicates, reordering, delay, transport changes mid-transfer
  and restarts, as long as the application keeps retrying and messages
  eventually get through.
- Keeps memory bounded independently of object size and enforces finite,
  configurable resource limits on untrusted input.
- Reports explicit terminal outcomes (verified, confirmed, failed, cancelled,
  expired) and leaves retention and cleanup under application control.

## What TACR does not do

- It does not open sockets, discover peers, start threads or read clocks.
  The application delivers outgoing frames, supplies incoming frames, and
  decides when to retry and when to give up.
- It provides **integrity against accidental corruption, not security**.
  There is no authentication, encryption, peer identity or authorization;
  CRC-32C and SHA-256 are unkeyed. Wrap frames in your own authenticated
  encryption if peers or channels are untrusted.
- No compression, deduplication, congestion control, automatic pacing,
  multi-source download or file synchronization.
- No completion guarantee under permanent communication failure.

## Architecture

```
  your application                             your application
 ┌───────────────────┐   opaque TACR frames   ┌───────────────────┐
 │ TACR engine       │ ── any transport ───▶  │ TACR engine       │
 │ (sender)          │ ◀── any transport ───  │ (receiver)        │
 └───────────────────┘                        └───────────────────┘
   source storage                               destination storage
```

Each frame is a self-contained byte string no larger than a budget *B* that you
choose to fit your transport. Generic chunk mathematics, integrity, byte-range
storage and reconstruction are kept separate from the V1 wire protocol and
transfer lifecycle, which are separate again from the application-owned
transport, scheduling and security.

## Libraries

Two independently written, interoperable native implementations, with no shared
native code:

| Language | Version | Requirements | Guide |
| --- | --- | --- | --- |
| Python | `0.1.0a2` | CPython 3.11+, no third-party dependencies; SQLite store needs POSIX | [implementations/python](implementations/python/README.md) |
| Kotlin/JVM | `0.1.0-alpha.2` (`tacr:tacr-kotlin`) | Java 8 bytecode; runtime dependency kotlin-stdlib only | [implementations/kotlin](implementations/kotlin/README.md) |

Neither library is published to PyPI or Maven Central yet. Build from source:

```sh
# Python: install from a checkout (or from a built wheel)
python3 -m pip install ./implementations/python

# Kotlin/JVM: build and write a local Maven repository to implementations/kotlin/build/repo
cd implementations/kotlin && ./gradlew publish
#   then in your build: repositories { maven { url = uri(".../implementations/kotlin/build/repo") } }
#                       dependencies { implementation("tacr:tacr-kotlin:0.1.0-alpha.2") }
```

Running the test suites: `PYTHONPATH=implementations/python python3 -m unittest
discover -s implementations/python/tests` and `./gradlew test` in
`implementations/kotlin` (run Gradle with JDK 21; the tests target JVM 21).

## Integrating TACR into an application

Start with the **[application integration guide](docs/INTEGRATION.md)**. It
covers sizing frames and chunks, the pump loop, retries, completion and
release, persistence and restart, and security layering, with the equivalent
Python and Kotlin calls side by side. Runnable examples:
[Python](implementations/python/examples/) and
[Kotlin](implementations/kotlin/examples/integration/).

## Specification, fixtures and evidence

| What | Where |
| --- | --- |
| Authoritative V1 specification (Draft 2, not frozen) | [spec/v1](spec/v1/README.md) — the normative documents govern over any implementation |
| Normative test vectors and fixtures | [spec/v1/test-vectors](spec/v1/test-vectors/) |
| Cross-language interoperability harness and M6 qualification | [implementations/interop](implementations/interop/README.md), [QUALIFICATION](implementations/interop/QUALIFICATION.md), raw logs and traces in [evidence](implementations/interop/evidence/) |
| Per-implementation qualification | [Python](implementations/python/QUALIFICATION.md), [Kotlin](implementations/kotlin/QUALIFICATION.md) |
| Release reports | [0.1.0-alpha.2 publication readiness](docs/RELEASE_0.1.0-alpha.2.md), [0.1.0-alpha.1 release readiness](docs/RELEASE_0.1.0-alpha.1.md) |
| Proposed V1 Draft 3 for large files (under review, **not implemented**) | [docs/proposals/v1-draft-3](docs/proposals/v1-draft-3/README.md) |
| Design decisions and the audit finding register | [decisions](decisions/) |
| Historical reviews (AI-assisted independent technical reviews, not third-party certification) | [audits](audits/README.md) |
| Implementation history | [implementations/README.md](implementations/README.md), [docs/history](docs/history/) |

Draft 1 is preserved at commit `798a369fd203060de32c22303a936020a930b6ca`.

## Current limitations

- The wire specification is an unfrozen draft; peers must run compatible builds.
- Tested only on x86-64 Linux (CPython 3.12, OpenJDK 21, ext4).
- Process kill and restart are qualified; **physical power loss is not**.
- **Android is not verified** on any device or emulator; macOS and Windows are
  not tested (the Kotlin file store needs POSIX rename semantics).
- No real application or network transport integration has been qualified yet.
- Published Python `0.1.0a2` throughput is about 2–4 MiB/s (pure-Python
  CRC-32C). The development tree adds an optional native CRC-32C backend
  (`pip install "tacr[accelerated]"`); see [Performance](#performance).

## Performance

[`benchmarks/REPORT.md`](benchmarks/REPORT.md) is the performance baseline for
the published `v0.1.0-alpha.2` artifacts (wheel `tacr-0.1.0a2`, SHA-256
`8dc81df5…`; jar `tacr-kotlin-0.1.0-alpha.2`, SHA-256 `88d6bc2d…`), measured
on two x86-64 Linux machines in December 2026: chunk-size sweeps, memory and
durable storage, all four language pairings, a physical 1 GbE LAN and
Tailscale, and ARQS packet-size limits. Headline medians:

| Configuration | Goodput |
| --- | --- |
| Kotlin↔Kotlin, memory, one host | 280–408 MiB/s |
| Kotlin↔Kotlin, memory, 1 GbE LAN | 58.6–100 MiB/s (line-rate data phase plus whole-object SHA-256 on the receiver) |
| Kotlin, durable SATA SSD, C = 64 KiB / 1 MiB | 8 / 60–70 MiB/s (bound by sync latency) |
| Any pairing with Python | 2–4 MiB/s (CPU-bound in CRC-32C) |

Figures are in [`benchmarks/report/figures/`](benchmarks/report/figures/), raw
measurements in [`benchmarks/results/`](benchmarks/results/) and the tooling
and reproduction steps in [`benchmarks/README.md`](benchmarks/README.md).
These are measurements of particular builds on particular machines, not
qualification evidence.

**Development tree (unreleased `0.1.0a3.dev0`).** With the optional native
CRC-32C backend, Python reaches 500–620 MiB/s in memory on one host, 98.5 MiB/s
over the 1 GbE LAN, and 2.5–8× its previous durable rate; the published Kotlin
alpha.2 jar is unchanged. See
[`benchmarks/CRC32C_REPORT.md`](benchmarks/CRC32C_REPORT.md).

## How this project was developed

The project owner supplied the Draft 1 specification. Its later revisions,
both implementations, the reviews and the qualification were produced by AI
coding agents (OpenAI Codex and Anthropic Claude) working under the owner's
direction. Independent implementations and cross-reviews were used to check one
another. The [audits](audits/README.md) and
qualification reports record that process and its evidence.

## License

TACR is licensed under the [Apache License, Version 2.0](LICENSE)
(SPDX: `Apache-2.0`). This covers the specification, both implementations, the
interoperability tooling, the test vectors and fixtures, and the documentation.
The bundled Gradle wrapper (`implementations/kotlin/gradlew*`,
`gradle/wrapper/`) is third-party Gradle code, also under Apache-2.0.

External AI Agent Invocation

Do not launch additional AI coding agents, model subprocesses, external inference sessions, or other potentially billable AI services without explicit owner authorization.

When another agent has already been assigned to a project, coordinate through the established communication mechanism rather than launching a replacement or additional instance.

If an additional independent reviewer would materially improve confidence, document the proposed assignment and request authorization.

Ordinary non-AI subprocesses, test runners, compilers, static analyzers, and deterministic validation tools remain authorized within the assigned scope.
