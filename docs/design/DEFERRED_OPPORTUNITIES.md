# Deferred performance opportunities

Recorded during the CRC-32C acceleration and persistence design work (2026-12-03), as the assignment required.
**None are implemented or approved.** Evidence: `benchmarks/REPORT.md` §7 (alpha.2 baseline),
`benchmarks/CRC32C_REPORT.md` §5 and [CONFIGURABLE_PERSISTENCE.md](CONFIGURABLE_PERSISTENCE.md).

| Opportunity | Evidence | Expected effect (estimate) | Notes |
| --- | --- | --- | --- |
| **Configurable persistence (P2 batching, P3, P4 gating)** | Durable Python 10–11 and Kotlin 3–4 syncs per chunk; SQLite `commit` 65 % of durable Python profile | Durable goodput up to storage bandwidth | Proposal awaiting owner review |
| **Kotlin: incremental progress persistence** | O(N²) full state re-encode per chunk; 80 % of CPU at N = 65,536 | Removes the small-chunk collapse | Part of the persistence proposal (progress journal) |
| **Kotlin: hardware CRC-32C** | Kotlin is now the CPU bottleneck in mixed pairings (receiver 1.5–1.6 cores in Py→Kt) | Large CPU reduction on JVM 9+ | `java.util.zip.CRC32C` behind a runtime check; the library targets Java 8 bytecode |
| **Overlap whole-object SHA-256 with reception** | Receiver SHA-256 is the remaining LAN cost: 3.6 s/GiB (Python) and 8.0 s/GiB (Kotlin) on gateway | LAN memory obtuse→gateway toward line rate (≈ 110 MiB/s) | Hash the contiguous in-order prefix; storage-contract review needed |
| **Python SQLite verification read path** | Durable whole-object read ≈ 25 MiB/s against 0.01 s in memory | Several-fold faster durable verification | Larger or fewer `blobopen` reads within bounded steps |
| **Python per-frame engine overhead** | ≈ 55 µs per chunk per side at C = 4 KiB (`python_accel_C4K_L16MiB_cprofile.txt`) | Better small-chunk throughput | `dataclasses.replace`, span and codec work per frame |
| **Frame CRC by CRC-combine** | One payload CRC pass per side is redundant | Small now that CRC is native | Low priority after acceleration |
| **Second Python CRC backend (`crc32c`, LGPL)** | Broader wheels (musl, riscv64, PyPy, Windows ARM) | Platform coverage, not speed | License review needed |
| **Adaptive batching** | — | Automatic tuning | Out of scope by owner direction; application-driven limits proposed instead |
| **Self-describing completion durability on the wire** | — | Sender-side detection of volatile completion | Wire change; V2 candidate only |
