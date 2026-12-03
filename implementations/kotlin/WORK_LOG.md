# TACR Kotlin V1 — implementation work log

Agent: Claude. Branch: `impl/kotlin-v1`. Worktree: `~/git-worktrees/tacr-kotlin/`.
Specification: `0afdc1ff9bf2928e71a0708ace9517a31080f35f` (spec tree in this
branch is byte-identical; verified with `git diff 0afdc1f HEAD -- spec`).
Baseline: `ddd4329` (tag `v1-draft2-implementation-baseline`).
Independence: the Python worktree/branch has not been and must not be inspected.

## Objective

Complete independent Kotlin V1 library (M1–M5), then stop before M6.

## Current milestone

M1 — generic foundations (in progress).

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

(none yet)

## Validation

(none yet)

## Next step

Implement `tacr.core` (M1) and its tests.
