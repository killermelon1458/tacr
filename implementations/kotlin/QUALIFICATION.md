# Kotlin V1 independent qualification report

| Item | Value |
| --- | --- |
| Implementation | Kotlin/JVM, `implementations/kotlin`, branch `impl/kotlin-v1` |
| Specification | `0afdc1ff9bf2928e71a0708ace9517a31080f35f`. `git diff 0afdc1f HEAD -- spec` is empty. |
| Fixtures | `spec/v1/test-vectors` at the same revision, consumed unmodified |
| Baseline | `ddd4329` (`v1-draft2-implementation-baseline`) |
| Author | Claude. M1–M5 were independent: the other implementation was not inspected. The owner lifted that restriction for M6. |
| Platform tested | Linux 6.17.0-29-generic x86-64, AMD Ryzen 7 3800XT (8 cores / 16 threads), 31 GiB RAM, SATA SSD with ext4, OpenJDK 21.0.13.1 |
| Date | 2026-12-03 |
| Scope | M1–M5 independent qualification (baseline `7e27563`, tag `kotlin-v1-m5-independent-baseline`); M6 cross-language results in the M6 section below. |

For M1–M5, the final commit is the one that added this report (`7e27563`). See WORK_LOG.md for the
milestone commits.

## Result summary

`./gradlew test` ran **147 tests with 0 failures and 0 skipped**, in about 60 s.
Most of that time is the child-JVM kill test. The command for a per-class
listing is `python3 scripts/test-summary.py -v`.

| Category (TEST_REQUIREMENTS) | Test classes | Evidence |
| --- | --- | --- |
| §2 Generic primitives | `ChunkMathTest`, `IntegrityTest`, `StorageTest`, `BitmapTest`, `ReconstructionTest` | <ul><li>All math fixtures, cross-checked with BigInteger.</li><li>2000 seeded random layouts (seed 20261203) checked for partition coverage and disjointness.</li><li>CRC-32C checked against the JDK `CRC32C` (an independent derivation) across splits.</li><li>SHA-256 known vectors.</li><li>Views at nonzero bases; bounds overflow; short reads.</li><li>Reconstruction in arbitrary order without V1.</li></ul> |
| §3 Codec and capacity | `WireFixtureTest`, `InvalidFixtureEngineTest` (51), `SchedulingTest` | <ul><li>All 30 golden frames decode and re-encode byte-exact, with preimage and tag checks.</li><li>All 51 negative fixtures are rejected with the named check, both at codec level and at engine level, with no writes, storage, events, output or work.</li><li>Truncation at every length; extra bytes.</li><li>Independently derived manifest boundary cases; capacity and Ncap enumeration.</li><li>Tight-profile binary search; codec fuzzing.</li><li>Hard cap below the largest frame, between it and B, and at B, for admission, known-key classification and restore.</li></ul> |
| §4 Protocol and scheduling | `ScenarioFixtureTest` (15), `TransferSimTest`, `SchedulingTest`, `FileTransferExample` | <ul><li>All 15 lifecycle scenarios.</li><li>Empty object, one chunk, many chunks, odd C, short tail, manifest exactly at B.</li><li>Request policies: all, one at a time, random subsets.</li><li>DATA before admission; zero-bit requests; lost first offer; known-ID solicitation.</li><li>Deterministic drop, duplicate and corrupt applied to the first frame of each type, plus 40 random fault combinations.</li><li>Transport switch midstream.</li><li>Concurrent bidirectional transfers; the same content to two receivers.</li><li>ID and role collisions.</li><li>Round-robin fairness; control classes not starved under sustained DATA; DATA index rotation.</li><li>100k duplicate requests with bounded state.</li><li>A monitor asserts that no DATA is sent without an outstanding request in every simulated run.</li></ul> |
| §5 Exceptional recovery | `RecoveryTest`, plus collisions inside the property and crash runs | <ul><li>The fixture CRC-32C collision pair, including an equal frame CRC.</li><li>Genuine forged collisions: single, multiple and all chunks. The forger solves a 4-byte GF(2) window in test code only.</li><li>Faulted recovery control frames.</li><li>Concurrent hashing in both directions.</li><li>SHA match with a CRC mismatch, which fails as inconsistent.</li><li>Every chunk SHA matching but the final digest failing, which is terminal.</li><li>Recovery list conflict.</li><li>Recovery arriving before WAIT_RECOVERY is ignored.</li><li>Storage corruption found by the scan.</li><li>Fatal I/O is not treated as a digest mismatch.</li><li>Every collision run asserts that exactly one sender recovery pass occurred.</li></ul> |
| §6 Persistence and terminal lifecycle | `PersistenceTest`, `ProcessKillTest`, `LifecycleTest`, `FileStoreSessionTest` | See below. |
| §7 Fault and resource | `ResourceLimitTest`, `PropertyTest` | <ul><li>Every local limit tested below, at and above.</li><li>Baseline-profile shapes under `EngineLimits.BASELINE`: 35 shapes including empty objects, extremes and recovery.</li><li>Bounded responses to 10k repeated offers and retries.</li><li>100k engine fuzz frames, including valid-CRC frames with hostile fields.</li><li>2000 persisted-record mutations: 1500+ quarantined, the rest still parse and are serviceable.</li><li>**1000 reproducible randomized runs**, described below.</li></ul> |

### Randomized runs (`PropertyTest.thousandRandomizedRuns`)

- Seeds are `0x7AC2 * 1000003 + run` for run 0..999. Each seed fully determines
  its run.
- Each run draws random loss, duplication, reordering and corruption for each
  direction.
- Each run also draws:
  - retry intervals;
  - the request policy;
  - work-step sizes;
  - L < 3000;
  - C ≤ 400;
  - B from minimumBudget(L, C) up to minimumBudget + 199.
- The draws apply these events at random:

  | Event | Frequency |
  | --- | --- |
  | Delivery pauses | about 0.5 % of ticks |
  | One forged same-CRC chunk | 25 % of runs |
  | Crash of the sender, receiver or both at a random durable boundary, with torn writes on restart for half of the crashes | 75 % of runs |

- Faults stop after 200–999 ticks. Each run must then reach SENT_COMPLETE and
  CONFIRMED with byte-exact output and no unrequested DATA.
- Last result: 1000 runs, 783 crash restarts, 196 collision runs, **0 failures**.

## Persistence evidence

These are **process-restart simulations and real process termination**. They are
not physical power-loss tests; see the limitations.

1. **Simulated termination at every fault-hook boundary** (`PersistenceTest.crashAtEveryBoundary*`).
   - A hook counter throws at the k-th invocation, for every k, on the sender
     only, the receiver only, and both sides.
   - Boundaries covered:
     - before and after every state blob write and delete;
     - chunk written; chunk durable;
     - sealed;
     - scan checkpoint.
   - The simulated disk model drops unsynced writes at a crash.
   - The torn variant also writes a random prefix of each pending write and
     flips one byte in an active destination. The adapter does not know about
     that byte, so restore must use full revalidation.
   - Run counts:

     | Variant | Runs |
     | --- | --- |
     | Normal | 116 |
     | With recovery | 142 |
     | Torn | 142 |

   - **Every run crashed, restored and completed byte-exact.**
   - Checked at each crash, from durable state only:
     - every committed V bit has matching durable bytes;
     - VERIFIED implies the exact object is durable;
     - success is reported only after a durable VERIFIED.
2. **Real child-JVM termination** (`ProcessKillTest`).
   - Setup: `FileStateStore` and `DirectoryStorage`, a 300 KB object, and 5 %
     loss in each direction.
   - `Runtime.halt(137)` was applied at 50 planned durable boundaries: all 10
     sender boundaries, the first 24 receiver boundaries, and 16 spread over the
     remaining 185. **All 50 halted.**
   - Separately, 8 transfers were each given up to three SIGKILL attempts at
     random times. The last run produced 8 kills; later children often
     finished before their kill window.
   - After every termination, a fresh JVM restored from the files and completed
     the transfer byte-exact.
   - SIGKILL timing is nondeterministic by nature.
3. **File-backed restart** (`PersistenceTest.fileBackedTransferWithCleanAndUncleanRestarts`).
   - A 200 KB transfer survived 8 restarts, alternating clean and unclean.
   - Terminal records survived restart, and a duplicate COMPLETE was answered
     after the source had been deleted.
   - Purge left no state directories behind.
4. **Directed persistence cases**:
   - write and barrier failure leading to a pause, then resume with revalidation;
   - fatal write leading to FAILED/FATAL_IO;
   - storage full at acceptance, which leaves the offer handle live;
   - malformed, truncated and tampered records, and manifest blob tampering,
     all quarantined and failing closed;
   - missing destination, which fails;
   - source shortening, mutation or unavailability, and restore with a
     different length;
   - sealed output never written after VERIFIED, and never deleted by purge;
   - a clean shutdown skips revalidation and an unclean one does not;
   - a missing or damaged session marker is treated as unclean;
   - a failed final barrier keeps the session unclean;
   - reduced limits on restore cause a pause for resources that resume clears.
5. **Lifecycle** (`LifecycleTest`):
   - lost COMPLETE;
   - duplicate MANIFEST in VERIFIED and in CONFIRMED;
   - a late different manifest cannot downgrade success;
   - receiver restart before the ACK;
   - confirmation expiry followed by a late ACK;
   - a sender terminal record answers duplicates after source deletion and
     restart;
   - cancellation, with late frames getting TERMINAL;
   - recognition is lost after purge;
   - a stale offer handle across restart;
   - a fake-clock inactivity deadline that floods of invalid, duplicate and
     ineligible frames cannot extend. Expiry happened exactly one deadline
     after the last real progress;
   - permanent loss ends in ABANDONED, never false success.

## Resource and performance results

`./gradlew bench` was run with a **64 MiB max heap** on the platform above.
Raw output is in [docs/bench-2026-12-03.txt](docs/bench-2026-12-03.txt).

**Workloads:**

- Primitives: 512 MiB of in-memory updates, 64 KiB per call.
- File passes: the generic `ChunkPass` over the source file.
- Transfer: both engines in one process with `FileStateStore` and
  `DirectoryStorage`.
  - Profile: B = 1 MiB, C = 1,048,540.
  - Every chunk does a destination fsync and an atomic state-record write
    (fsync, rename and directory fsync).
  - One forged same-CRC chunk forces full exceptional recovery on the sender.
    This is a recovery-list pass over the whole object.
- Source files had just been written, so **reads were largely served from the
  page cache**. The file-pass figures are therefore close to CPU-bound and are
  not cold-storage figures.

| Measurement | Result (two runs) |
| --- | --- |
| CRC-32C, pure Kotlin | 1.91–1.94 GiB/s |
| SHA-256 (`MessageDigest`) | 1.93 GiB/s |
| JDK `CRC32C`, reference only (not used by the library) | about 28 GiB/s (hardware intrinsic) |
| Revalidation readback (CRC only), 100 MiB / 1 GiB / 4 GiB | 1323 / 1613 / 665 MiB/s (one run) |
| Ordinary prepare (CRC list + whole SHA) | 677–872 MiB/s |
| Recovery list (CRC + per-chunk SHA + whole SHA) | 559–637 MiB/s |
| Transfer 100 MiB, with recovery | wall 2.2–9.4 s; engine CPU 0.91 s |
| Transfer 1 GiB, with recovery | wall 20.8–30.5 s; engine CPU 8.2–8.6 s |
| Transfer 4 GiB, with recovery | wall 110–127 s; engine CPU 33.0–33.6 s |
| Peak heap | All transfers completed under `-Xmx64m`. The summed peaks of the heap pools were 40.5 MiB at 100 MiB and 66.7–67.5 MiB at 1 GiB and 4 GiB. That sum over-reports; the hard cap was 64 MiB. Heap use does not grow from 1 GiB to 4 GiB. |
| Peak RSS (VmHWM, whole JVM including JIT) | 167–175 MiB |

Notes on the figures:

- Transfer wall time is dominated by fsync latency, about 3 synchronous
  barriers per chunk. It varied by up to 4× between runs on a shared desktop
  SSD.
- The working set of an active transfer is bounded by these items, and not by L:
  - B-sized frame buffers;
  - one shared work buffer (`workStepBytes`, 64 KiB by default);
  - the manifest and the recovery list, at most about 36·N bytes;
  - three N-bit bitmaps.

**Not performed:**

- No lower-end or Android device (Galaxy S7 class) was available.
- No battery or thermal measurement was taken.
- No cold-cache I/O measurement was taken.

No throughput target is claimed.

## Local choices and spec observations

Open nonblocking observations D2R-11 to D2R-14 are handled conservatively.
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) describes each choice. They are
also recorded in `~/.local/state/tacr/coordination/SPEC_ISSUES_KOTLIN.md`,
together with new observations K-01 to K-03. **No blocking specification
defect was found.**

Harness interpretations of the fixtures are recorded in WORK_LOG.md:

- `local_cap` 2^32−1 is mapped to the JVM array limit.
- `restart` means an unclean restart.
- `repeat` cycles through its inputs.

## Adversarial self-audit

The audit re-read the engine against STATE_MACHINE, STORAGE_AND_PERSISTENCE,
RESOURCE_LIMITS and TEST_REQUIREMENTS, and looked for gaps between the tests
and the normative text.

### Defects found and fixed during qualification, each with a regression test

1. A malformed record whose key could not be decoded did not block new offers
   at that key. Quarantine now derives the key from the store key, so the key
   fails closed.
2. `close()` marked the session clean even when the final destination barrier
   failed. The session now stays unclean.
3. `FileStateStore` treated a missing session marker beside existing records as
   clean. It is now treated as unclean.
4. Reducing the frame cap at runtime below an active receiver's B left the
   transfer silently stalled. It now pauses for resources, as restore does.
   A receiver paused for resources still classifies a known-key MANIFEST, as
   RESOURCE_LIMITS requires.

### Checked and found sound

- The single work buffer is shared by all jobs. It is only scratch space within
  one step under the lock.
- Every terminal commit happens before handles are released. If the commit
  fails, the transfer pauses rather than releasing.
- Sender DATA is reread and CRC-checked before handoff.
- Orphan `m` and `r` blobs are removed on restore.
- Revalidation publishes a resumable phase before accepting input.
- A failed V commit after a successful barrier needs no revalidation, because
  the bytes are durable.

## Known limitations

- **No cross-language interoperability (M6).** Golden frames are matched
  byte-exact, but no frames have been exchanged with another implementation.
- **No Android evidence.**
  - Not run on ART; not dexed; not run on any device.
  - Java 8 bytecode and API surface are enforced at build time only.
  - Below Android API 26 there is no directory fsync. `FileStateStore`'s rename
    durability then relies on filesystem ordering.
- **Durability scope.**
  - Process termination has been tested; physical power loss and storage-device
    write-cache behaviour have not.
  - `FileDestination.sync` uses `FileChannel.force(true)`. Its guarantee is only
    as strong as the OS, filesystem and device honoring fsync.
  - `FileStateStore` needs POSIX rename-over-existing, so Windows is not
    supported.
- **Performance.**
  - Each chunk costs about 3 fsyncs. Small chunks on slow storage are therefore
    barrier-bound (about 3 fsyncs per chunk: destination, state file and directory).
  - Revalidation after an unclean stop costs O(validated bytes) unless the
    adapter reports `Intact` or `Affected`.
- **Scheduling.**
  - After restart, MANIFEST, REQUEST_DATA and COMPLETE are not re-sent
    automatically. The application's retry policy drives them, as the spec
    allows. The example and harnesses call `retry`.
- **Identifiers.**
  - Random 128-bit IDs are probabilistically unique. Collisions are detected
    only against live and retained IDs.
  - After `purge` an ID may be reused, and a late frame for it is unknown.
- **Security.**
  - CRC-32C and unkeyed SHA-256 detect accidental corruption only. They give no
    authentication and no protection against a malicious peer.
  - Resource limits bound the cost of hostile input, but they do not prevent
    abuse by an authenticated peer within those limits.
- **Single lock.**
  - Throughput does not scale across cores within one engine instance.
  - Hashing, file I/O and fsync all run on the caller's thread.
- **Evidence is from tests only.** The test harnesses (fixture loader,
  simulator, CRC forger) are part of this implementation's tests. They have not
  been reviewed independently.

## Readiness for M6

The implementation is ready to enter M6, interoperability testing:

- The shared fixtures pass.
- The wire codec is byte-exact.
- Both roles run with file-backed adapters and restart.

M6 needs owner authorization and a frame-exchange harness between independent
implementations. That harness would exchange real frames and must not share
internal state.

## M6: cross-language interoperability (in progress)

These are actual results for Kotlin `32d9c04` against Python
(`impl/python-v1` `969d43d`, run read-only from its worktree). Each
endpoint runs as its own OS process with its native durable store: Kotlin
uses `FileStateStore` and `DirectoryStorage`, Python uses SQLite. The
endpoints exchange real wire frames through the test-only stdio driver
contract (`DRIVER.md` v1); frames are relayed verbatim unless a fault is
recorded. Expected output comes from each harness's own copy of the source:
a byte comparison and an independent SHA-256.

| Harness | Result |
| --- | --- |
| Codex shared harness (`--only directed`, `fixtures`, `invalid`, `random`), Kotlin jar `32d9c04` | All stages pass: <ul><li>directed exchanges in both directions, including simultaneous transfers, 1 and 2 MiB baseline transfers, and collision with restart</li><li>15 lifecycle fixtures with each engine as subject (30 cases)</li><li>invalid-message fixtures</li><li>100 seeded trials per direction</li></ul> |
| Claude `interop/harness/xharness.py`, seeds 7200–7229 (jar `dc986be`) | 30/30 trials: 78 transfers, 140 kills, 16 armed cuts, 28 collisions (`docs/m6/xharness-7200.txt`) |
| Same, seeds 7300–7319 (jar `c18d687`) | 20/20 trials: 39 transfers, 42 kills, 21 collisions (`docs/m6/xharness-7300.txt`) |
| Same, strict collision accounting, seeds 7400–7439 (jar `c18d687`) | 40/40 trials: 96 transfers (44 Python→Kotlin, 52 Kotlin→Python), 70,963 frames, 161 kills (79 idle, 64 racing a command, 18 at armed durable cuts), 35 collisions (`docs/m6/xharness-7400.txt`) |

**What xharness exercises:**
- **Shapes:** concurrent transfers in both directions on two contexts, with
  C anywhere from 1 to 65500, N up to 2000 and B = 65536.
- **Faults throughout the run:** loss, duplication, reordering and bit flips.
- **Genuine CRC-32C collisions** at random offsets inside a random chunk.
  The frame CRC is verified unchanged, never recomputed.
- **Kills:** SIGKILL while idle, SIGKILL racing an in-flight command, and
  armed kills at the CHUNK_DURABLE and SCAN_CHECKPOINT boundaries.

**How the 35 collisions in seeds 7400–7439 resolved:**
- 17 were accepted by a live receiver with no later restart. All 17
  required a sender SHA-256 recovery pass, and the harness asserts it.
- 15 were followed by a restart.
- 3 were dropped while the receiver was restoring (D2R-11).

**The 7400–7439 campaign ran before `32d9c04`.** That commit changes only
restore of malformed local metadata, which the shared harness then retested.

### Kotlin defects found in M6, each fixed with a regression test

| Commit | Defect | Found by |
| --- | --- | --- |
| `1124711` | `retry()` during restore revalidation was refused and lost. It is now applied after revalidation. | shared harness, collision-restart case |
| `1124711` | `work()` ran several jobs in one call, so a restored SCAN_RECOVERY was not observable. It now stops after one job completes. | shared fixture `repair_checkpoint` |
| `dc986be` | Restore read local metadata blobs and the session marker unbounded, so a 4 GiB sparse file aborted `open` with OOM. | Codex review M6-K-IMPL-01 |
| `c18d687` | The `dc986be` bound followed `maxChunks`, so a lower limit quarantined a valid record. Such records now pause for RESOURCES (RESOURCE_LIMITS restore rule), also on `resume` and `updateLimits`. | Codex |
| `5ea91cf` | Restore invalidation and its backward phase counted as progress (STATE_MACHINE §4), and the PhaseChanged event for it never fired. | Claude, during the Python review |
| `32d9c04` | CRC-valid local metadata with impossible geometry overflowed a read bound and aborted `open`. Geometry is now validated first, and any per-record restore error quarantines only that record. | Codex |

None of these changes affects wire bytes.

### Matched desktop benchmark (shared harness `--only benchmark`)

| Item | Value |
| --- | --- |
| Hardware | Ryzen 7 3800XT, SATA SSD with ext4 |
| Kotlin runtime | OpenJDK 21.0.13, `-Xmx256m` |
| Python runtime | CPython 3.12 |
| Native durable modes | Kotlin: fsync, about 3 per chunk. SQLite: `synchronous=EXTRA`. |
| Geometry | C = 65500, B = 65536 |
| Measured | One run each, wall time and process-relay overhead included |

| Direction | Size | Total (s) | Sender prepare (s) | Receiver DATA calls (s) | Peak RSS (KiB): Python / Kotlin |
| --- | --- | --- | --- | --- | --- |
| Python→Kotlin | 1 MiB | 0.70 | 0.17 | 0.17 | 23,440 / 69,276 |
| Kotlin→Python | 1 MiB | 0.65 | 0.06 | 0.52 | 23,732 / 65,060 |
| Python→Kotlin | 16 MiB | 9.10 | 2.25 | 2.31 | 23,456 / 124,236 |
| Kotlin→Python | 16 MiB | 10.70 | 0.26 | 9.61 | 24,792 / 118,744 |

How to read these numbers:
- End-to-end throughput, about 1.5 MiB/s, is dominated by the harness:
  one frame per control round-trip in Base64 over stdio. It is not engine
  throughput. For engine-level file-backed throughput, see "Resource and
  performance results" above.
- JVM RSS includes the JVM itself.
- No Android or lower-end device was measured.

### Reviews and specification observations

- **Shared harness review:** M6-REVIEW-H (7 findings).
- **Python engine adversarial review:** M6-REVIEW-P. It found no safety
  defect. The main finding, M6-P-01, is a silent request/drop livelock when
  a receiver's cap is lowered below B (`interop/harness/probe_k01.py`).
- **Evaluation of D2R-11 to D2R-14 and K-01 to K-03:** none is blocking,
  and none shows a wire incompatibility. K-01 is recommended for a
  normative fix.

These are recorded in the coordination directory: `M6_CLAUDE_TO_CODEX.md`
and `SPEC_ISSUES_KOTLIN.md` § M6 evaluation.

### Still open for M6

- Final pinned qualification rerun coordinated by Codex.
- Codex's disposition of the reviews and of K-01.
- Physical power-loss and Android evidence remain absent.
- The specification is not frozen.
