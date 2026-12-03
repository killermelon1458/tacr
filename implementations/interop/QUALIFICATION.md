# TACR V1 Draft 2 cross-language qualification

**M6 verdict (2026-12-03): complete.** The final pinned campaign below passed
with no implementation-blocking defect. The sections after it are the
historical first run on earlier pins. M6 is interoperability qualification on
the tested desktop platform only; it is not a specification freeze.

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

## Final pinned M6 qualification

Coordinator: Claude (Python maintainer, successor to Codex). Kotlin
maintainer: Claude (separate session). Run 2026-12-03 on the host described
under the matched benchmark.

| Pin | Revision or identity |
| --- | --- |
| Normative spec and fixtures | `0afdc1ff9bf2928e71a0708ace9517a31080f35f` (spec/v1 tree `4cfeda44b334fec10ee0931ec96dae2a22e3ecf4`) |
| Python engine, driver and shared harness | `969d43d6db0094f1a6ed245dd41f29ec694c3543` (traces record clean checkout `cc49a3f`, which adds only HANDOFF.md) |
| Kotlin engine and driver | `32d9c04273158acd72dec51cbdcaacb552c31ab1` (branch head `781ad1b` differs only in documentation) |
| Kotlin driver jar | SHA-256 `ac39b82cecb19e6bf620bc8a80c970ad91f0ec403afcb1ac5d869925c75a1902`. Rebuilt byte-identically by both maintainers from a clean `git archive 32d9c04` with `./gradlew --offline interopJar`. |
| Independent baselines (pre-M6) | Python `c317bd2`, Kotlin `7e27563` |

Launch command: `java -XX:-UsePerfData -Xmx256m -jar <jar>`; Python runs with
assertions enabled. Every one of the 546 traces records the same provenance
(clean Python checkout, the jar digest above).

| Check | Result |
| --- | --- |
| Python unit and qualification suite | 39/39 passed (10.8 s) |
| Kotlin suite, run by the coordinator from a clean `32d9c04` export | 152/152 passed, including 1,000 property runs (783 crashes, 196 collision runs), 50/50 halts at durable boundaries and 8 SIGKILLs |
| Shared harness: directed | 14/14 |
| Shared harness: lifecycle fixtures (15 × 2 subjects) | 30/30 |
| Shared harness: invalid-message fixtures (51 × 2) | 102/102 |
| Shared harness: seeded, seeds 631000–631199 per direction | 400/400 |
| Endpoint launches / hard exits | 1,332 / 240 (230 supervisor SIGKILL, 10 armed native durable cuts) |
| Exact replay on fresh native stores | 10/10: both directed collision traces, seed 631000 in each direction, 6 repair fixtures with cuts |
| Kotlin maintainer's independent xharness, rerun on final pins, seeds 7400–7439 | 40/40; totals identical to the maintainer's run on `c18d687` (96 transfers, 70,963 frames, 161 kills: 79 idle, 64 racing a command, 18 armed cuts; 35 collisions: 17 recovered, 15 restarted, 3 dropped during restore) |
| xharness, new seeds 7500–7539 | 40/40; 101 transfers, 82,464 frames, C from 1 to 65,500, objects to 1,011,708 bytes; 129 kills (63 idle, 54 racing, 12 armed cuts); 27 collisions (21 recovered with a sender recovery pass, 6 restarted) |
| Restore reproducers on final jar at `-Xmx64m` | 32,000→1 chunk quota: preserved, RESOURCES pause, resumes original geometry. CRC-valid malformed geometry: quarantined as `persisted geometry invalid`. |

The directed collision frames were checked with a separately written bitwise
CRC-32C: the substituted and original 45-byte DATA frames have the same frame
CRC (`dfe7abd1`) and payload CRC, so the alteration is a genuine collision and
no CRC was recomputed. Both directions entered REPAIR and finished with
SENT_COMPLETE (release eligible) and CONFIRMED.

Evidence committed under [evidence/m6-final](evidence/m6-final/): stage logs,
both xharness logs, `cases.jsonl` (stage, case, trace SHA-256, launches,
kills, armed-cut exits, faults for all 546 cases), replay results, the two
collision traces with inputs, three benchmark repetitions and the primitive
benchmark. Full traces and native stores remain local under `.work/m6-final`.
To replay from the repository, pass `--python-command` and
`--kotlin-command` to `replay.py` because the traces record absolute paths.

### Review findings closed in M6

| Finding | Source | Resolution |
| --- | --- | --- |
| M6-P-01 / K-01 live frame-cap livelock | Kotlin maintainer review of Python | Python fixed in `ba3b4dd` with regression; Kotlin already paused. Normative clarification proposed for both engines' behaviour. |
| M6-P-03 invalidation counted as progress | same | Python `ba3b4dd`, Kotlin `5ea91cf`, regressions in both. |
| M6-H-01…07, M6-P-02 | harness review | See [REVIEW_CLAUDE.md](REVIEW_CLAUDE.md); fixes in `ba3b4dd`, `969d43d`. Coverage gaps H-01…03 closed by the xharness runs above. |
| F1–F10 | supplemental read-only review | See REVIEW_CLAUDE.md. |
| M6-K-IMPL-01 unbounded restore reads | Codex review of Kotlin | Kotlin `dc986be`, `c18d687` (quota separation), `32d9c04` (geometry validated before size arithmetic). |
| K-M6-01/02 retry during restore; one job per work call | Python harness against Kotlin | Kotlin `1124711`. |

No confirmed defect remains open in either implementation.

### Final matched desktop benchmark

Same host, tools and settings as the matched benchmark below (C=65,500,
B=65,536, native durable file storage, no faults, same relay), on the final
pins, three consecutive repetitions with no other TACR workload running
(host load average 2–3 from unrelated processes). Values are min–max of the
three runs; all rows in the committed JSONL.

| Direction | Size | Wall s | MiB/s | Preparation s | DATA receive calls s | Verify + confirm s | Peak RSS Python / JVM KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Python → Kotlin | 1 MiB | 0.72–0.96 | 1.04–1.39 | 0.19–0.30 | 0.17–0.31 | 0.05–0.21 | 23,388–23,448 / 67,624–68,592 |
| Kotlin → Python | 1 MiB | 0.63–0.66 | 1.52–1.59 | 0.06 | 0.50–0.53 | 0.02 | 23,708–23,900 / 65,192–66,312 |
| Python → Kotlin | 16 MiB | 8.78–9.04 | 1.77–1.82 | 2.14–2.51 | 2.01–2.45 | 0.09–0.17 | 23,524–23,628 / 120,408–123,860 |
| Kotlin → Python | 16 MiB | 9.84–10.24 | 1.56–1.63 | 0.11–0.14 | 8.84–9.25 | 0.54–0.55 | 24,812–25,180 / 114,364–114,548 |

The Kotlin maintainer's single run on the same jar
(`implementations/kotlin/docs/m6/benchmark-32d9c04.jsonl`) is
comparable (16 MiB: 1.76 MiB/s Python → Kotlin, 1.49 MiB/s Kotlin → Python,
slightly below this range). The first run's 0.935 MiB/s
Kotlin → Python figure was not reproduced; no Python receive-path change
explains it, so it is treated as environmental variance (SSD sync latency)
rather than an improvement. Python's receive cost is dominated by per-chunk
SQLite durable commits and Python's pure CRC-32C (12.7 s per 100 MiB versus
0.058 s in Kotlin; identical digests). These are desktop numbers only.

### Limitations that remain after M6

- Durability evidence is process death on x86-64 Linux ext4 (supervisor
  SIGKILL, in-flight kills, native armed cuts). Physical power loss and
  device write-back behaviour are unverified.
- Android compatibility and performance are unverified; the Kotlin library
  targets Java 8 bytecode but has run only on desktop OpenJDK 21.
- Transports were simulated by the harness relay; real transport adapters
  need their own testing.
- D2R-12, D2R-13, D2R-14 and K-03 remain open nonblocking observations
  (see the canonical finding register).
- The specification is not frozen.
