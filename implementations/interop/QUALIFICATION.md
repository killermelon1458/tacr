# TACR V1 Draft 2 cross-language qualification

The normative and fixture revision is
`0afdc1ff9bf2928e71a0708ace9517a31080f35f`. Compare the specification trees
at the named implementation commits for equality. The independent
qualification baselines remain Python `c317bd2c9d9c7a2cdc1e95028e71efc5311feef9`
and Kotlin `7e27563`. The canonical decision register update at
`fce224b` records M6 issue classification without changing the wire
format or normative fixtures.

## Architecture and evidence

The harness launches a CPython process and a direct JVM process. Each
keeps a private native persistent store. Python uses SQLite rollback
journaling with EXTRA synchronization and immutable file sources.
Kotlin uses its POSIX file state store and file destinations with native
synchronization. The control channel sends one exact TACR frame per
delivery as Base64. The harness can copy, drop, delay, reorder or corrupt
those bytes and records each action. It checks sender request gating,
both terminal phases, and exports verified bytes for its own byte and
SHA-256 comparison. It injects hard process kills from the supervisor
and at native commit hooks. Source inputs, raw frames, responses and
native store directories permit deterministic replay.

[Driver contract](DRIVER.md) · [Reproduction commands](README.md)

## Coverage

| Test area | Assertions |
| --- | --- |
| Ordinary transfer | Both directions, empty and single-chunk objects, partial final chunks, non-power-of-two geometry, 1 MiB with 2,045 chunks at the baseline cap, 2 MiB larger transfers, two transfers in one direction and one in the other simultaneously. |
| Admission and scope | No output before verification, immutable exact pending handles, missing and conflicting manifests, accepted known-key conflict handling, incompatible declared budget, selective bitmap requests and repeated requests. |
| Fault delivery | All eight message types with loss and corruption, delayed duplicated delivery across two simulated paths, outages, restart and continued logical routing. Seeded randomized coverage separately drives each direction. |
| Exceptional recovery | Checked-in same-length Castagnoli collision substituted in real DATA without altering its frame CRC. Ordinary chunk validation succeeds and whole-object SHA fails. Corrupted recovery metadata is rejected. Receive repair resumes after a process death during SCAN_RECOVERY, and the repaired object reaches CONFIRMED. |
| Native persistence | Sender, receiver and both-active-endpoint kills, interrupted chunk and scan checkpoints, delayed COMPLETE and ACK after sender release and receiver expiry, retained terminal recognition and explicit purge. |
| Normative scenarios | Each of the 15 lifecycle traces and each of the 51 invalid-message fixtures is exercised against each real endpoint. Directed golden inputs supplement traffic originating from the peer engine. |

## Remaining qualification boundaries

Process death and journal/file checkpoint recovery were exercised on
x86-64 Linux and ext4. Physical storage power-loss behavior, device
write-back behavior, Android compatibility and Android performance
remain unverified. The simulated paths provide protocol fault evidence.
Actual external transport suitability still requires adapter-specific
testing. D2R-11 through D2R-14 and K-01 through K-03 remain documented
observations. No freeze designation is made. A freeze still requires
independent review of the final normative revision and fixtures,
qualification evidence for the intended storage and transport profiles,
and explicit owner approval.

## First complete cross-language run

The full runner passed against Python production baseline `c317bd2`,
shared harness `493643f7873ebbcabf4be019c500946c2c5d9f6b` and Kotlin
`dc986bebcad80c4d527d909dc777c227717fdc55`. The pinned jar SHA-256 was
`97be1892e343f6a12a428335af658326797e8f29b4b5b57edf0ea4c280663a17`.
The Python regression suite also passed all 37 methods. The Kotlin
maintainer reported 149 tests passing at this commit.

| Stage | Successful cases | Hard process exits |
| --- | ---: | ---: |
| Directed exchanges | 14 | 18 |
| Normative lifecycle | 30 | 22 |
| Invalid-message fixtures | 102 | 0 |
| Seeded mixed delivery | 400 | 200 |

Each direction used seeds 631000–631199. Ten of the lifecycle exits came
from explicit durable cut hooks. Both directions repaired a deliberate
CRC-32C-preserving alteration. Replaying a saved directed collision
trace on fresh native stores reproduced the recorded responses and exits.
Local exact evidence is under `.work/m6-dc986be`.

## Matched desktop benchmark

Measured on an AMD Ryzen 7 3800XT, Linux 6.17.0-29-generic x86-64,
ext4 on /dev/sdb2, CPython 3.12.3 with SQLite 3.45.1 and OpenJDK 21.0.13.1
with `-Xmx256m`. Each row uses new endpoint processes and native durable
file-backed storage, C=65,500 bytes, B=65,536 bytes, identical source bytes
by size, no injected faults, and the same stdio relay and recorder.
The endpoints keep their respective native sync mechanisms. Values
include framing and pipe overhead. The receiver-call total includes
decode, chunk validation, writes and barriers. Preparation covers the
source CRC and whole-object SHA computation with native I/O and metadata
commit. Finalization includes verification and completion confirmation.
These are the measured phase totals, without separate primitive or
single-fsync microbenchmarks.

| Direction | Size | Total wall | MiB/s | Preparation | DATA receive calls | Verify + confirm | Peak RSS Python / JVM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python → Kotlin | 1 MiB | 0.800 s | 1.249 | 0.154 s | 0.263 s | 0.071 s | 22,088 / 69,344 KiB |
| Kotlin → Python | 1 MiB | 0.827 s | 1.209 | 0.075 s | 0.664 s | 0.038 s | 23,352 / 65,284 KiB |
| Python → Kotlin | 16 MiB | 9.956 s | 1.607 | 2.164 s | 3.288 s | 0.097 s | 22,140 / 122,584 KiB |
| Kotlin → Python | 16 MiB | 17.116 s | 0.935 | 0.112 s | 16.093 s | 0.585 s | 24,520 / 113,632 KiB |

Peak RSS is Linux VmHWM and includes each entire driver process. The
orchestrator is outside those endpoint peaks. The records, frame sizes,
driver process logs and exact outputs are retained with the local run.

The matched primitive workload processed 100 MiB in 64 KiB buffers
after a 1 MiB warm-up per runtime. Both engines returned the same
CRC-32C, whole-object SHA-256, and final independent chunk SHA-256.
Python took 12.548 s for CRC-32C, 0.048 s for whole SHA and 0.049 s
for independent chunk SHA. Kotlin took 0.056 s, 0.055 s and 0.063 s
respectively. These are elapsed in-memory timings with no disk I/O.
