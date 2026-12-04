# TACR 0.1.0-alpha.2 — performance characterization

**Scope.** Measured performance of the *published* 0.1.0-alpha.2 artifacts, which were built from release tag
[`v0.1.0-alpha.2`](https://github.com/killermelon1458/tacr/releases/tag/v0.1.0-alpha.2) (commit `2212f44`) and downloaded
as its release assets:

| Artifact | SHA-256 |
| --- | --- |
| `tacr-0.1.0a2-py3-none-any.whl` | `8dc81df58f87668b66e77cd1be51808c8e1115f48d4a0dfd3a6c2f9474504c54` |
| `tacr-kotlin-0.1.0-alpha.2.jar` (from `tacr-kotlin-0.1.0-alpha.2-maven-repo.tar.gz`) | `88d6bc2d36958df667860e198ed2e2d84833a9c68b73dfa3f0fefd7a40546e73` |

Every Python record carries the hash of the imported `tacr` source tree, and every Kotlin record the SHA-256 of the
jar on the classpath. The benchmark tooling itself was developed after the release, on `main`. No production code, protocol
behaviour, validation or durability setting was changed; every configuration that a published capability or the
V1 capacity rules do not admit was skipped and recorded, never forced. These are measurements of particular builds
on particular machines, not qualification evidence and not a specification change.

All throughput figures are **goodput**: object bytes `L` divided by the receiver's time from offer arrival to
`VERIFIED` (whole-object SHA-256 checked), in MiB/s (2^20 B). Every recorded transfer ended with receiver
`CONFIRMED`, sender `SENT_COMPLETE` and an output SHA-256 equal to the generator's digest. Medians of the measured
repetitions are reported with min..max; Kotlin runs exclude JIT warm-up repetitions (reported separately in the raw
records as `warmup: true`). Raw records: `results/**/*.jsonl`; derived tables: `report/tables.md`,
`report/summary.json`; figures: `report/figures/`.

## 1. Summary

| Question | Answer (measured) |
| --- | --- |
| Python ceiling | **~2.0 MiB/s** in one process, **~3.7–4.2 MiB/s** across two processes, flat across C ≥ 1 KiB. 97 % of CPU in the pure-Python CRC-32C (`tacr/integrity.py`). |
| Kotlin ceiling (memory) | **~280–345 MiB/s** in one process, **~313–408 MiB/s** across two processes (sender and receiver on separate cores). Plateau from **C ≈ 8–16 KiB** upward. |
| Durable storage | Bound by **sync latency**, not bandwidth. A simple model — per chunk ≈ (receiver syncs per chunk) × (device sync latency) — matches the measurements (§2.2). Kotlin ≈ 3 fsync/chunk, Python ≈ 10 fdatasync/chunk. On the obtuse SATA SSD: Kotlin 0.6 MiB/s @ 4 KiB → 8 @ 64 KiB → 18–20 @ ARQS → 60–70 @ 1 MiB; Python 0.2 → 1.2–1.7 MiB/s. |
| Small chunks | Below ~2 KiB Kotlin collapses with object size: per-chunk receiver cost is **O(N)** (whole state record re-encoded and CRC'd per accepted chunk), so a transfer is **O(N²)**. At C = 256 B: 54 MiB/s @ 1 MiB object → 8.3 MiB/s @ 30 MiB. |
| Protocol overhead | ≈ 36/C of payload for large objects (DATA framing); fixed control frames dominate below ~1 MiB objects. 0.024 % at the ARQS chunk with L = 16 MiB; 15.7 % at C = 256 B. |
| Memory | Durable Kotlin transfers of 1 GiB: live heap ≤ 52 MiB per side; complete unchanged with `-Xmx256m`. Memory-mode tooling holds the object itself (by design of the benchmark). |
| Physical LAN (1 GbE) | iperf3 905–941 Mbit/s; null adapter 111–112 MiB/s (wire-bound) for every pairing and direction. TACR Kotlin↔Kotlin memory: **100 MiB/s** gateway→obtuse, **58.6 MiB/s** obtuse→gateway — data moves at line rate (9.15 s/GiB) in both directions, then the receiver verifies the whole object serially: 0.58 s/GiB on obtuse, **7.85 s/GiB on gateway** (no SHA extensions). Durable is storage-bound as locally. Python pairings 2–4 MiB/s (CPU). Tailscale (direct, over the same Ethernet): 5–8 % below LAN, ≈ 0.9 extra cores per host. |
| ARQS | One default ARQS packet (262,144 B measured over the JSON body) carries a TACR frame of **B ≤ 196,043** (C ≤ 196,007). The Pumping Tracker carrier (180 KiB `wire_bytes`) allows **B ≤ 183,929, C ≤ 183,893** — selected. At that budget the V1 capacity limit is **L ≤ 1,056,465,285 B** (≈ 0.98 GiB): a 1 GiB object does **not** fit. |
| Recommended C | Memory or network-bound: **64 KiB – 256 KiB** (plateau reached, small N, modest frame). Durable: **as large as the transport allows** (≥ 256 KiB; 1 MiB where B permits). ARQS: **C = 183,893** at B = 183,929. Avoid C < 4 KiB for objects beyond a few MiB in Kotlin 0.1.0-alpha.2. |

## 2. Environment

| | obtuse (primary) | gateway (second machine) |
| --- | --- | --- |
| CPU | AMD Ryzen 7 3800XT, 8C/16T | Intel Core i5-2500S, 4C/4T |
| RAM | 31.3 GiB (8 GiB swap fully used by other workloads) | 11.6 GiB |
| OS / kernel | Linux 6.17.0-29-generic | Linux Mint 22.3, 7.0.0-38-generic |
| Storage under test | "SATA SSD" `/dev/sdb2`, ext4 `relatime` (boot drive; ≤ 8 GiB used) | ADATA SU630 (QLC) `/dev/sda2`, ext4 |
| NIC | `enp4s0f0` 1000 Mb/s, 192.168.1.189 | `enp3s0` RTL8111 1000 Mb/s, 192.168.1.52; Wi-Fi `wlp6s0` 192.168.1.35 |
| Python | 3.12, venv with the published wheel only | same wheel (identical source-tree hash) |
| JVM | OpenJDK 21.0.13.1, `-Xmx3g` unless stated | same JDK build; identical jars (SHA-256 checked) |
| CPU governor | `powersave` (`amd-pstate-epp`) | `schedutil` |

obtuse was not otherwise idle (Docker services, swap full); this shows up as occasional low outliers, which are kept
in the min..max ranges, not discarded. Each host's record also carries `host_info` (CPU governor, load, kernel).

### 2.1 Storage baselines (`tools/storage_baseline.py`, `results/*/storage_baseline.json`)

| | obtuse SATA SSD | gateway ADATA SU630 |
| --- | --- | --- |
| 1 GiB sequential write incl. final fsync | 303 MiB/s, then 86 MiB/s on repeat | 230 → 58 MiB/s (SLC cache exhausting; 25 MiB/s seen in later passes) |
| cold sequential read (per-file `DONTNEED`, no global drop) | 413–444 MiB/s | 169–274 MiB/s |
| 4 KiB pwrite + fdatasync, median / p99 | 1.9 ms / 81 ms | 1.25 ms / 2.2 ms (idle) — 76 ms median right after a 1 GiB write (flush backlog) |
| 64 KiB pwrite + fdatasync, median | 2.4 ms | 1.6 ms |
| 1 MiB pwrite + fdatasync, median | 5.8 ms | 6.2 ms |
| atomic publish (tmp, fsync, rename, dir fsync) | 4.8 ms | 2.7 ms |
| SQLite commit, `synchronous=EXTRA` | 6.6 ms | 3.9 ms |

Gateway latency is from `results/gateway/storage_baseline_idle.json` (64 MiB sequential phase, measured when
idle); the first gateway baseline (`storage_baseline.json`) ran its latency phase directly after 1 GiB of
sequential writes and records the QLC drive's flush backlog instead.

### 2.2 Syncs per chunk (`run/suite_syncs.py`, strace `-c`, outside timed runs)

| Implementation | Receiver | Sender |
| --- | --- | --- |
| Python `SQLiteStore` (`journal_mode=DELETE`, `synchronous=EXTRA`) | **10.0–11.2 fdatasync per chunk** | O(1) per transfer (≈ 25) |
| Kotlin `FileStateStore` + `DirectoryStorage` | **3.0–4.1 fsync per chunk** | O(1) per transfer (15) |

Model check at C = 4 KiB on obtuse (sync latency from §2.1, median 1.9 ms): Python 10 × 1.9 ms per chunk predicts
0.21 MiB/s, measured 0.22–0.27 MiB/s; Kotlin ≈ 3 syncs per chunk predicts ≈ 0.5–0.7 MiB/s, measured 0.54–0.67 MiB/s.
The model is a consistency check, not a fitted performance model.

## 3. Network-independent results (obtuse)

### 3.1 Chunk size at a fixed frame budget (Fig. 1)

![fig1](report/figures/fig1_throughput_vs_chunk_fixed_budget.png)

`B = 1 MiB, L = 4 MiB` (memory) isolates C. Kotlin: 41 MiB/s at 256 B, 155 at 1 KiB, 231 at 4 KiB, 250–318 from
16 KiB to 1 MiB. Python: 1.5 at 256 B, 1.9–2.0 MiB/s from 1 KiB up. At `B = 4 MiB, L = 16 MiB` Kotlin reaches
288–315 MiB/s from 8 KiB upward but only 13.8 MiB/s at 256 B (N = 65,536; see §3.4).

### 3.2 Memory vs durable (Fig. 2, Fig. 8)

![fig2](report/figures/fig2_memory_vs_durable.png)

Smallest valid B for each (L, C) — the "transport-representative" series, where B = C + 36 unless a manifest
needs more. Durable goodput rises almost linearly with C because each chunk costs a fixed number of syncs:

| C (L = 16 MiB, Kotlin) | 4 KiB | 64 KiB | 183,893 | 1 MiB |
| --- | --- | --- | --- | --- |
| memory, MiB/s (n=7) | 283 (214–298) | 325 (298–330) | 314 (281–343) | 314 (299–318) |
| durable, MiB/s (n=7) | 0.6 (0.5–0.6) | 8.1 (7.6–8.3) | 18.3 (17.9–18.4) | 62.6 (52.3–66.4) |
| durable CPU, s/GiB | 51 | 10.9 | 8.3 | 6.4 |

Python durable (`SQLiteStore`): 0.27 MiB/s at 4 KiB, 1.2–1.3 at 64 KiB – ARQS, L = 1 MiB; refuses B > 1 MiB
(published `max_frame`) and L > 64 MiB (`max_object`) — recorded as skips.

![fig8](report/figures/fig8_large_objects_storage.png)

Sustained 100 MiB and 1 GiB Kotlin transfers: memory 236–344 MiB/s; durable 5.3–9.0 MiB/s at 64 KiB,
9.4–20.6 at the ARQS chunk, 17.7–25 at 256 KiB, 45–70 at 1 MiB. Cold source cache (per-file eviction before the
run) makes no consistent difference at C ≥ 183,893 (the source is read at ≥ 170 MiB/s, far above durable goodput);
at 64 KiB cold is 10–40 % slower (more, smaller reads during preparation and DATA). The prepare phase (SHA-256 +
CRC pass over the source) costs 1.1 s/GiB warm and 2.4–2.9 s/GiB cold.

### 3.3 Language pairings, two processes (Fig. 4, Fig. 5)

![fig4](report/figures/fig4_cross_language_local.png)

Any pairing that includes Python runs at the Python side's speed (3.7–4.2 MiB/s, both directions); Kotlin↔Kotlin
323–381 MiB/s at 16 MiB and 392–408 MiB/s at 1 GiB (C = 1 MiB). Unix socket and localhost TCP are within run-to-run
variation of each other for every pairing. Two processes beat one process because the sender's DATA preparation
(read, CRC, framing) and the receiver's verification overlap on different cores.

![fig5](report/figures/fig5_cpu_and_memory.png)

CPU per GiB (16 MiB, C = 64 KiB, memory): Kotlin 3.8 s sender / 4.5 s receiver; Python 388 s / 259 s — Python is
58× (receiver) to 102× (sender) more CPU per byte, essentially all in CRC-32C. The Python sender costs more than the receiver because it
runs three CRC passes over each chunk (preparation, send-time source check, frame CRC) against the receiver's two.

### 3.4 Chunk count: Kotlin O(N²) at small C

`run/suites.py focused`, C = 256 B, B = 4 MiB fixed, L varied:

| L | 1 MiB | 2 MiB | 4 MiB | 8 MiB | 16 MiB | 30 MiB |
| --- | --- | --- | --- | --- | --- | --- |
| N | 4,096 | 8,192 | 16,384 | 32,768 | 65,536 | 122,880 |
| Kotlin MiB/s (n=5) | 53.8 | 56.0 | 41.0 | 27.0 | 14.2 | 8.3 |
| Python MiB/s (n=2) | 1.5 | 1.5 | 1.5 | 1.5 | — | — |

From N ≈ 16 K, Kotlin throughput halves each time N doubles, i.e. total time ∝ N². A JFR profile
(`results/obtuse/profiles/kotlin_C256_L16MiB_jfr.txt`) attributes **41 %** of samples to `ChunkBitmap.toBytes()`
and **37 %** to `Crc32c`, both under `StateRecord.encode()` called from the receiver's per-chunk progress commit
(`TacrEngine…onData…publisher.commit`). Each accepted DATA chunk serialises the whole state record — including the
N-bit validity bitmap — and checksums it, even with `MemoryStateStore`. Python does not show this (its per-chunk
cost is dominated by CRC over the payload, linear in L).

### 3.5 Adapter ceiling (`adapter_null`)

The benchmark adapter carrying synthetic records of the same sizes: Python ≥ 450 MiB/s at 292-byte records,
2.2–3.6 GiB/s at ≥ 4 KiB; Kotlin 1.4 GiB/s at 292 B, 2.9–3.8 GiB/s at ≥ 4 KiB (Unix socket and localhost TCP).
Ratio of adapter ceiling to TACR goodput, both measured over the same transport at the same chunk size
(two processes, memory storage; `report/summary.json`):

| Pairing | Adapter / TACR |
| --- | --- |
| Python→Python, Python→Kotlin, Kotlin→Python (C = 4 KiB – 1 MiB) | 544–1,410× |
| Kotlin→Kotlin, Unix socket (C = 4 KiB – 1 MiB) | 9.0–10.8× |
| Kotlin→Kotlin, localhost TCP (C = 4 KiB – 1 MiB) | 8.0–9.0× |
| Any pairing, C = 256 B | not determined (no two-process TACR run at 256 B) |

So the adapter is far from limiting any pairing that includes Python. For Kotlin→Kotlin it is only about an
order of magnitude faster than TACR: it is not the bottleneck, but its cost is not negligible. If the adapter's work
did not overlap TACR's at all, it would account for roughly 1/9 to 1/12 of two-process Kotlin wall time
(**estimate**, not measured; reading and parsing happen on a separate thread, so the real share is lower).

### 3.6 Memory

* **Durable, 1 GiB, C = 1 MiB, Kotlin** (`memory_bound`): post-GC heap peak 12–14 MiB in one process, 19–20 MiB
  sender / 49–52 MiB receiver across two processes; with `-Xmx256m` goodput is unchanged (45–56 MiB/s) and RSS
  is 132 MiB (one process) / 141 + 309–317 MiB (two processes). Peak RSS at the default `-Xmx3g` is larger
  only because the JVM lets garbage accumulate before collecting.
* **Memory mode** keeps the source and the reconstructed object in RAM by construction (`MemorySource`,
  `MemoryDestination`, `BytesSource`), so RSS ≈ 2–3 × L. This is the benchmark's choice of storage, not a TACR
  requirement.
* **Python** processes stay at 25–47 MiB RSS for ≤ 16 MiB objects in either mode.

### 3.7 Protocol overhead (Fig. 3)

![fig3](report/figures/fig3_protocol_overhead.png)

Measured encoded bytes in both directions beyond L follow 36/C (DATA framing) for large objects; MANIFEST
(112 + 4N), the REQUEST_DATA bitmap and COMPLETE/COMPLETE_ACK add a fixed cost that dominates for small objects
(0.48 % at L = 64 KiB, C ≥ 64 KiB). The receiver issued exactly **one REQUEST_DATA** per transfer in every
loss-free run (it requests all missing chunks at once), so control traffic from receiver to sender is two frames.

## 4. Network results (obtuse ↔ gateway)

### 4.1 Paths and baselines (`results/network/paths.json`, `iperf3.jsonl`)

* **LAN**: obtuse `enp4s0f0` ↔ gateway `enp3s0`, both 1000 Mb/s full duplex, same subnet, RTT 0.13–0.16 ms. The
  benchmark binds listeners to the LAN addresses only (one connection, then exit).
* **Tailscale**: `tailscale ping` reports a **direct** path (no DERP relay). gateway advertises its Wi-Fi address
  (192.168.1.35) as the endpoint, but with the kernel's default `arp_ignore=0` gateway answers ARP for that address
  on its Ethernet NIC (obtuse's neighbour table maps .35 to gateway's Ethernet MAC). Interface counters during the
  Tailscale suites confirm it: **8.6–9.6 GB on `enp3s0`, 0.00 GB on `wlp6s0`**. Tailscale results therefore
  measure WireGuard encapsulation over the wired link, not Wi-Fi. Tailscale configuration was not changed.
* **iperf3** (10 s, 3 repetitions, server bound to the path address): LAN 905–941 Mbit/s obtuse→gateway and
  938–939 Mbit/s gateway→obtuse (−P 1 and −P 4 alike; retransmits mostly in the gateway→obtuse direction, 199–1,464 per test, versus 0–111 the other way); Tailscale 881–887 Mbit/s
  obtuse→gateway, 856–862 Mbit/s gateway→obtuse.
* **Adapter ceiling across the wire** (`network_null_*`): 111–112 MiB/s on the LAN for all four pairings in both
  directions — the 1 GbE TCP payload limit; 101–107 MiB/s over Tailscale. CPU per GiB moved: 0.2–1.9 s. On the
  network the wire, not the adapter, sets this ceiling.

### 4.2 TACR over the LAN (`network_lan`, Fig. 6, Fig. 7)

![fig6](report/figures/fig6_local_vs_network.png)

![fig7](report/figures/fig7_lan_by_chunk.png)

| Kotlin→Kotlin, L = 1 GiB | C = 64 KiB | 183,893* | 256 KiB | 1 MiB |
| --- | --- | --- | --- | --- |
| memory, obtuse→gateway | 58.6 | 58.5 | 58.6 | 58.6 |
| memory, gateway→obtuse | 100.1 | 100.1 | 99.8 | 100.2 |
| durable, obtuse→gateway (receiver: SU630 QLC) | 7.0 | 13.0 | 14.4 | 23.5 |
| durable, gateway→obtuse (receiver: obtuse SSD) | 8.1 | 14.9 | 23.7 | 59.9 (50–72) |

MiB/s, medians of 3; \* at L = 1 GiB the smallest valid budget for C = 183,893 is B = 186,912 (above the ARQS limit).
256 MiB at C = 16 KiB: memory 57.9 / 99.7, durable 2.2 / 2.3 MiB/s.

**Where the time goes (receiver phases).** Memory runs move the data at line rate in both directions
(`data_movement` 9.14–9.19 s per GiB; gateway's NIC counters show a steady 123 MB/s), so the network is the limit
during the data phase. VERIFIED then waits for a whole-object SHA-256 that starts only after the last chunk: 7.85 s
per GiB on gateway's i5-2500S versus 0.58 s on obtuse. That serial step is the entire difference between the two
directions. Durable runs are bound by the receiving disk: on gateway the drive sustains ≈ 48 MB/s of writes during
the run (QLC after its SLC cache), on obtuse the sync-latency model of §2.2 applies.

**Language pairings over the LAN** (L = 16 MiB, C ∈ {64 KiB, 183,893}): every pairing with Python runs at 2.6–4.1
MiB/s in memory and 1.2–3.7 MiB/s durable, with the Python side at ≈ 1.0 core and the Kotlin side at ≤ 0.17 cores.
gateway's older CPU makes a Python sender on gateway ≈ 20 % slower than on obtuse (e.g. Py→Kt 2.9 MiB/s from gateway versus
3.6 MiB/s from obtuse).

### 4.3 Tailscale (`network_tailscale`)

| Kotlin→Kotlin, L = 256 MiB | obtuse→gateway | gateway→obtuse |
| --- | --- | --- |
| memory, C = 1 MiB | 56.4 (LAN 58.6) | 91.7 (LAN 100.2) |
| memory, C = 183,893 | 56.6 | 92.2 |
| durable, C = 183,893 | 13.1 | 18.7 |

The null adapter loses 5–8 % over Tailscale (encapsulation adds ≈ 11 % to the bytes on the Ethernet NIC), and
TACR loses the same fraction of its data phase. CPU (`results/network/sysmon-*.jsonl.gz`, null-adapter runs at ≈ 120 MB/s on the NIC): 1.34–1.36
busy cores per host over Tailscale versus 0.44 (gateway) / 0.69 (obtuse) on the plain LAN. Python pairings over
Tailscale (2.8–4.2 MiB/s) are indistinguishable from the LAN.

## 5. ARQS compatibility (`tools/arqs_capacity.py`, `results/arqs_capacity.json`)

* **What the ARQS limit measures.** `max_packet_bytes = 262144` (server `config.py`) is compared against the
  UTF-8 length of `json.dumps({"headers", "body", "data", "meta"}, separators=(",", ":"), ensure_ascii=False)`
  (`services.payload_size_bytes`). Packet id, endpoints, version and TTL are not counted.
* **What a TACR frame becomes.** ARQS E2EE carries the frame as `wire_bytes` (HPKE base-mode ciphertext of a
  COSE_Sign1 over deterministic CBOR, + 32-byte `enc` + 16-byte tag), Base64-encoded into `body` with six fixed
  headers. Envelope overhead is 391 bytes with the Pumping Tracker's 45-byte context; the JSON wrapper adds 231
  bytes. The closed form reproduces all 8 E2EE test-vector envelopes exactly and was cross-checked against the
  E2EE library's own CBOR/COSE encoders at every CBOR head-width boundary (0 failures); no encryption was executed.
* **Limits.** Server default → B ≤ 196,043 (C ≤ 196,007; packet 262,143 B, one more byte → 262,147).
  Pumping Tracker `ArqsCarrier` caps `wire_bytes` at 180 KiB → **B ≤ 183,929, C ≤ 183,893** (packet 245,991 B).
* **Implications.** At B = 183,929 the V1 recovery manifest (64 + 32N) caps N at 5,745, so **L ≤ 1,056,465,285 B**
  (≈ 1007.5 MiB); larger objects need a different carrier or splitting by the application. The ARQS chunk sits on
  the memory plateau (Kotlin 314 MiB/s at L = 16 MiB) and costs 0.024 % framing overhead; durable Kotlin reaches
  18–21 MiB/s at that C on the obtuse SSD. ARQS relay throughput, encryption cost and Base64 expansion (+33 %) are
  **not** included — they belong to the carrier, and this assignment did not exercise ARQS itself.

## 6. Bottlenecks

| Configuration | Limiting resource (evidence) |
| --- | --- |
| Python, any storage, local | Receiver and sender CPU in pure-Python CRC-32C (cProfile 97 %; 1 core at ≈ 100 % in two-process runs) |
| Kotlin memory, local | CPU: receiver ≈ 1.0–1.4 cores, sender ≈ 0.6–0.8 cores; JVM GC/allocation visible at C ≤ 2 KiB |
| Kotlin, C < 4 KiB, N ≥ 16 K | O(N) per-chunk state-record encoding (§3.4) |
| Durable, either implementation | Device sync latency × syncs per chunk (§2.2); CPU < 0.3 cores |
| Kotlin memory over 1 GbE | Wire during the data phase (line rate), then the receiver's serial whole-object SHA-256 (CPU; 7.85 s/GiB on gateway) |
| Kotlin durable over the LAN | Receiver storage: gateway QLC write bandwidth (~48 MB/s), obtuse sync latency |
| Any Python pairing over the LAN | Python-side CPU (≈ 1 core) |
| Tailscale | As LAN, −5–8 % for encapsulation; ≈ 0.9 extra cores per host, not limiting on these machines |

## 7. Optimization opportunities (not implemented; for the maintainers to evaluate)

Ranked by expected benefit. The stated effects are **estimates** derived from the profiles and measurements
cited, not measured results of a change.

1. **Kotlin receiver progress commit (largest effect at small C).** Avoid re-encoding and checksumming the full
   state record, including the N-bit bitmap, on every accepted chunk — e.g. incremental or batched validity
   persistence, or skipping the encode for `MemoryStateStore`. Would remove the O(N²) term (≈ 80 % of CPU at
   N = 65,536).
2. **Python CRC-32C.** A native CRC-32C (optional C extension, or `google-crc32c`/`crc32c` when installed) would
   lift Python from ≈ 2 MiB/s toward its I/O limits; this is a dependency decision for the owner (§3 of AGENTS.md).
   The Python sender passes each chunk's bytes through CRC-32C three times (preparation; the send-time
   source-change check against the manifest, which is a deliberate guard and should stay; the frame CRC), the
   receiver twice (frame CRC, chunk CRC). The frame CRC could be derived from the already-computed chunk CRC with a
   CRC-combine of the 32-byte header, saving one payload pass on each side without changing any check.
3. **Durable receivers: syncs per chunk.** 10 (Python) and 3 (Kotlin) syncs per chunk set the durable ceiling.
   Group commit — persisting validity for several stored chunks behind one barrier — would raise durable goodput
   roughly in proportion, without violating "never record validated before durably stored". Any such change must
   keep the specification's persistence ordering.
4. **Overlap whole-object verification with reception.** The receiver hashes the whole object only after the
   last chunk. Hashing the contiguous in-order prefix as chunks are stored (and finishing the remainder at the end)
   would hide most of the 7.85 s/GiB on gateway-class CPUs; VERIFIED semantics are unchanged because the digest is
   still computed over the stored bytes before VERIFIED is declared. Needs a careful check against the storage
   contract (stored bytes must be the ones hashed).
5. **Application guidance.** Larger chunks are the cheapest lever for durable transfers; receiver-side
   backpressure is the application's job (see §8 note on adapters).

## 8. Method notes, anomalies and limitations

* **Adapter design.** One process per endpoint; frames are carried as `u32 BE length || frame` over a Unix socket
  or TCP. Writes are coalesced (256 KiB Python, 1 MiB Kotlin); a reader thread parses into a queue bounded at
  max(8 MiB, 4 frames). An early version had no bound: because V1 requests all missing chunks in one
  REQUEST_DATA, a fast sender then buffered its entire output in a slow durable receiver's adapter (1 GiB receiver
  RSS ≈ 1.16 GiB). Those records remain in `results/obtuse/cross_local.jsonl` (1 GiB Kt↔Kt durable rows); the
  bounded re-runs are in `cross_local_bounded.jsonl`. Applications should likewise read lazily so that transport
  flow control applies.
* **Harness defects found and fixed during the run** (no effect on recorded successful transfers): null-adapter
  runs applied the V1 layout check; transfer loops could consume the peer's barrier record; Python limits under-
  sized metadata for B = 4 MiB. Failed attempts are kept in `*_errors.jsonl`.
* **JIT warm-up.** Kotlin runs use 1–3 warm-up repetitions; the first measured repetition is still sometimes slow
  (visible as low minima); medians are robust to this. Python has no warm-up effect.
* **Interference.** obtuse ran other workloads (Docker, full swap). Ranges are reported as measured; nothing was
  discarded. Sync-latency tails (p99 81 ms on obtuse) dominate durable variance.
* **Not measured.** Process-restart recovery performance, loss/corruption recovery throughput (all runs were
  loss-free; the fault-injection suites of the interoperability qualification cover correctness), Android
  devices, ARQS relay, encryption.
* **Post-GC heap on gateway.** Durable Kotlin receivers on gateway report `heap_after_gc_peak_mib` of 210–250 MiB
  (obtuse: ≈ 50 MiB). The metric is heap occupancy after *any* collection, so after a young collection it still
  includes old-generation garbage; it is an upper bound on the live set, not the live set itself. The `-Xmx256m`
  runs (§3.6) are the direct evidence that 1 GiB durable transfers need little heap.
* Python records n = 2–3 (each repetition is slow and has < 3 % spread); Kotlin n = 3–7.

## 9. Reproduction

See [README.md](README.md). Every JSON record carries the orchestrator's git revision, host information, artifact
hashes, the exact command lines (`results/obtuse/logs/*.log`) and its suite key.
