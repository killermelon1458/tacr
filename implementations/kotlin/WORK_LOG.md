# TACR Kotlin V1 — implementation work log

Agent: Claude. Branch: `impl/kotlin-v1`. Worktree: `~/git-worktrees/tacr-kotlin/`.
Specification: `0afdc1ff9bf2928e71a0708ace9517a31080f35f` (spec tree in this
branch is byte-identical; verified with `git diff 0afdc1f HEAD -- spec`).
Baseline: `ddd4329` (tag `v1-draft2-implementation-baseline`).
Independence: the Python worktree/branch has not been and must not be inspected.

## Objective

Complete independent Kotlin V1 library (M1–M5), then stop before M6.

## Current milestone

M1–M5 complete (independent qualification). Stopped before M6 as assigned.
Evidence: QUALIFICATION.md. Spec observations: ~/.local/state/tacr/coordination/SPEC_ISSUES_KOTLIN.md.

## Plan

| Milestone | Package | Content |
| --- | --- | --- |
| M1 | `tacr.core` | `ChunkLayout` (ULong checked math), `Crc32c` (pure Kotlin, slicing tables), `Sha256`, `ByteSource`/`ByteDestination` + checked views, memory and file adapters, `ChunkBitmap`, `ChunkPass` bounded-step hashing, `Reconstructor` |
| M2 | `tacr.v1` | envelope codec, eight message types, tags, capacity math, rejection reasons named after fixture checks |
| M3 | `tacr.v1` | `TacrEngine`: sender/receiver lifecycle, pending offers, fair pull scheduler, retry/expire/cancel/purge |
| M4 | `tacr.store` + engine | `StateStore` (memory, file: temp+fsync+rename+dir fsync), record codec, crash hooks, restore + revalidation, recovery |
| M5 | tests + docs | fixture-driven conformance, lifecycle scenarios, simulator with fault injection, process-kill tests, qualification report |

## Decisions (local, non-normative)

- Toolchain: Kotlin 2.2.10, Gradle 9.4.0 wrapper, Java 8 bytecode (`-Xjdk-release=1.8`)
  so the core uses only APIs available on old Android. No runtime deps beyond kotlin-stdlib.
- CRC-32C implemented in pure Kotlin (java.util.zip.CRC32C is Java 9+ / recent Android only);
  tests cross-check against the JDK class as an independent derivation.
- All storage is application-owned via a `StorageResolver` keyed by stable reference strings;
  engine never deletes app objects and reports release eligibility.
- Unclean-restart detection: state store session marker; unclean session ⇒ adapter report,
  default "unknown" ⇒ revalidate every V-set chunk (D2R-12 cost accepted, documented).
- D2R-11: frames for a transfer under restore revalidation or paused are dropped without
  mutation/reply. D2R-13: SecureRandom 128-bit IDs + engine-wide check against live and
  retained originated IDs across contexts. D2R-14: at a pending key, identity/conflict
  classification precedes the admission budget check (local reporting only).

## Completed work

| Commit | Content |
| --- | --- |
| 447f965 | M1 generic foundations (tacr.core) |
| a2e6b24 | M2 wire codec, tags, capacity (tacr.v1 Wire/Manifest/Capacity) |
| ebb56b9 | M3 checkpoint: TacrEngine, StateStore (memory/file), record codec |
| 871b67c | DirectoryStorage resolver; simulator end-to-end tests |
| 3b2812c | M4: recovery qualification (fixture + forged collisions), crash at every boundary, torn writes, file-backed restarts |
| ebe4daa | M5 tests: child-JVM halt/SIGKILL, lifecycle with fake clock, resource limits, 1000 property runs, fuzzing |
| 2b00944 | Self-audit fix (unclean session on failed close barrier), scheduling tests, bench task, integration example |
| (final) | Missing-marker fix, runtime cap reduction pauses receivers (K-01/K-02), docs, qualification report |

## Validation

- `./gradlew test` then `python3 scripts/test-summary.py`.
- ebb56b9: 83 tests passed (JDK 21, Linux x86-64): math/integrity fixtures, 30 golden frames
  byte-exact, all 51 negative fixtures at codec+engine level, all 15 lifecycle scenarios.
- Final: 147 tests, 0 failures (see QUALIFICATION.md for categories and evidence).
- Bench (`./gradlew bench`, -Xmx64m): 100 MiB / 1 GiB / 4 GiB file-backed transfers with forced
  recovery completed byte-exact; raw output docs/bench-2026-12-03.txt.

## Harness interpretation notes (fixtures)

- Fixture `local_cap` 4294967295 is represented by the JVM array ceiling Int.MAX_VALUE-8 (all fixture frames are tiny).
- `destination: false` = no accepted receiver record at the key and no storage reserved during the step
  (verified output from a purged record is application-owned and is not deleted).
- `restart` = process restart without `close()` (unclean session); harness then finishes restore revalidation only.
- `repeat` with `inputs`: one input per iteration cycling through the list, then `pulls_per_input` pulls.

## Abandoned approaches

- Fixed-interval restarts in the file-backed restart test (every 37 ticks) never fired mid-transfer;
  replaced by restarts every 4 ticks with an assertion on the restart count.
- Expecting new offers to be admitted when the cap lies between the largest frame and B contradicted
  RESOURCE_LIMITS (cap must be >= declared B); test corrected, engine was right.

## Next step

None within the assignment. M6 (cross-language interoperability) requires owner authorization.
