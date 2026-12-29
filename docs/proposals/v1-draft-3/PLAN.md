# Draft 3 plan: stages, tests and migration

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** No stage starts without owner approval of the proposal, which
> itself waits for an independent re-review of this revision.

## 1. Stages

Each stage is reviewed separately and ends with its own evidence.

| Stage | Work | Done when |
|---|---|---|
| 1. Specification and fixtures | Move the approved text into `spec/v1`; write new vectors; have the verifier derive results independently of the generator | Vectors pass, and an independent review finds no open defect |
| 2. Wire and lifecycle | Python and Kotlin codecs, page assembler, windows, pending sets, incremental recovery, restore, PUBLISHING with application hand-over, `estimate` and `reservation`. Default limits are proposed with measurements | Both suites and two-way interoperability pass. Limits stay modest |
| 3. Progress records | Immutable part written once, segmented V and K, add-only journal, strict mode, new versioned store format | Cost per chunk is flat from 4 K to 1 M chunks; crash tests pass |
| 4. File-backed payloads | Python file destination, capability checks, engine-guaranteed publishing in both libraries, then retiring Python's BLOB payloads | Crash tests pass at each publishing step; power-loss evidence for each adapter that claims it; no second copy, shown by disk use; old BLOB stores can be exported |
| 5. Large-file qualification | Real and simulated large runs, resource measurements, validated limits | The matrix below is reported with its environments |

Stage 2 may first download all pages before requesting data. The wire rules are the same, but such a build must limit or
spool the pages, work with incremental peers, and MUST NOT be reported as supporting incremental transfer. Kotlin's chunk counts are `Int` today and become `Long` in stage 2, which changes
its API. The persistence proposal's batched and volatile policies are not part of these stages.

## 2. Tests

### 2.1 Codec and arithmetic

- Every message at its smallest and largest size; truncation at each field boundary; extra octets.
- Every boundary in PROTOCOL.md section 7, and one below, at and above each: last inline N, first paged N, last
  single page, first two-page list, first increase in d.
- Layouts that must be rejected: B = 144 with N ≥ 9 and B = 232 with N = 17 (no recovery form), and accepted at B = 233, N = 31.
- u64 values with the top bit set; L = 2^61 − 1 and one more; request starts near 2^64; products that would overflow.
- REQUEST: misaligned start, zero first or last octet, item at and past the end, wrong target for an inline list.
- Trees of 1 to 70 pages plus values around powers of two. Reject a changed sibling, a proof of the wrong length, swapped
  kinds and reordered entries.
- A page presented at the wrong index or from another transfer must be rejected **when the expected content or root
  differs**. Two full pages with identical entries (B = 1,024, N = 474) are a positive case: both positions accept both.
- Exact wire totals for paged lists, compared with an independent calculation.
- Draft 2 offers are rejected by Draft 3 and the reverse.

### 2.2 Lifecycle, with deterministic faults

| Area | Cases |
|---|---|
| Paging | One page; many pages; receiver holding one page only; payload moving while later pages are missing; page dropped and requested again |
| Messages | Loss, duplication, reordering, delay and corruption of each type, separately and combined |
| Bad pages | Invalid proof; page at the wrong index or from another transfer with different content; sender whose stored list no longer matches its root |
| Admission and service | Every chunk and page pending while everything is requested again before each pull, one pull at a time, with controls repeated; the N = 7,865, B = 1,024 trace; restart with work pending; COMPLETE, cancel or a new incarnation between marking and handoff |
| Windows | Overlapping, disjoint and out-of-order windows; two simulated transports |
| Page residency | One slot with an application that switches pages after every request (B = 1,024, N = 246); early request with one slot; late or unrequested pages arriving; a page of the wrong list left over after a crash |
| Recovery | Every possible combination of inline and paged lists; repair while pages are missing; stale DATA with the right CRC-32C; **all chunks present and one SHA-256 page repeatedly lost**; correct chunks with a wrong whole digest; no second recovery |
| Recovery list | Every phase, and paused, against the same list, a different valid list and a bad tag; the sequence A, restart, A, bad B, valid B |
| Recovery job | Page request before REQUEST_RECOVERY after a cold restart; both at once; many repeats; pause, then repeats; COMPLETE and cancel during the job; source changed with the length kept |
| Restore | Each phase, for a restart and for a failed write in a live process, with and without bounded damage and retained pages; status checked **before** the first retry; stopped again during the recheck and on each side of the checkpoint; page check resumes with no message |
| Events | Every failure and pause reaches the application, including those raised while pulling output. Kotlin alpha.2 drops the ones raised inside `poll()`; status is correct but no event is delivered |
| Resources | Each limit just below, at and above; huge offers without matching allocation; two acceptances against the last of a budget; 1.5 GiB free for a 1 GiB transfer that needs a copy; commit with unknown outcome; disk full during cleanup; limits lowered before a restart |
| Publishing | Process death on both sides of every step, then a second stop with unflushed names lost; directory flush failure and retry; final name taken before or during publishing; both names present, neither present, identity changed; cancel and expiry at each step |
| Durability policy | Engine-guaranteed refused for each missing capability; no COMPLETE from a memory store before hand-over is confirmed; hand-over repeated after a restart |
| Progress records | Stop at every append, flush, fold and header switch; damage to each record; old-generation records left behind; cost per chunk flat as N grows |

CRC-32C collision fixtures drive the recovery cases. Random corruption alone will not reach them.

**Draft 2 fixtures whose expected result changes:** a repair chunk that matches SHA-256 but not CRC-32C (was failure, now
accepted); traces that name SCAN_RECOVERY; restore traces that recheck a chunk without its CRC-32C entry; every trace
that goes from a matching whole-object check straight to VERIFIED; and all wire bytes with a tag, a DATA index or a
request.

### 2.3 Size matrix

| B | Real transfer | Simulated or arithmetic only |
|---:|---|---|
| 1 KiB | 100 MiB | 100 GiB layout and sampled pages |
| 4 KiB | 1 GiB | 100 GiB metadata paths |
| 64 KiB | **100 GiB** once per direction; 1 GiB routinely | 10 TiB |
| 183,929 | 10 GiB; first paged CRC-32C list occurs above 8.45 GB | 10 TiB |
| 1 MiB | 100 GiB if disk space allows | 10 TiB |

"Simulated" uses a generated source whose bytes are computed from their offset, and a destination that checks instead of
storing. It exercises indexes and metadata at scale without the disk space. It does not prove storage behavior.

The routine test run covers small sizes only. Large runs are separate and record host, storage, memory peak, disk
passes, flush count and messages sent. Each language acts as sender and receiver against the other.

## 3. Migration

### 3.1 Every application

- Both ends of a transfer must run matching builds. Nothing translates between drafts, and nothing is negotiated.
- Finish or cancel transfers before upgrading, and let delayed messages drain. Keep Draft 2 state in its own store.
  New stores refuse unfinished Draft 2 records with a clear reason. They do not delete those records or the application's files.
- Terminal records and cleanup duties of finished Draft 2 transfers stay under the Draft 2 library until they expire.
- Review calls that use 32-bit chunk counts or indexes, any hard-coded `B − 36`, any assumption that an offer contains
  every checksum, and any state that maps SCAN_RECOVERY. PUBLISHING is a new state.
- An application that uses a memory store must confirm that it has taken the object, or its sender never sees completion.
- Published alpha.2 artifacts remain Draft 2 and stay as they are.

### 3.2 ARQS Chat

ARQS Chat uses Kotlin alpha.2. This list comes from reading its source at `a6d5d7dcaa7466c8d5b265570d572ff80f71d849`. No
change was made there, and which build is deployed was not checked.

| Where | Needed change |
|---|---|
| `TacrTransferEngine.kt`, `poll` | It reads a 32-bit chunk index at octet 28. With a u64 index that reads the upper half, which is 0 for every chunk below 2^32. Use a typed 64-bit index supplied by the library, not an offset into the frame |
| `TransferCoordinator.kt`, `allowed` | Counts sends per chunk with a limit of 8. With the misread index, the ninth *different* chunk would fail the transfer. Widen the counters and check the products |
| `TransferCoordinator.kt`, `requestChunks` and `poll` | Any request marks the chunk window as sent. A page request must not. Windows and cursors become 64-bit |
| `TransferCoordinator.kt`, retry | Must repeat lost page and recovery requests, and keep going when no chunk is missing but recovery pages are unchecked |
| `TacrTransferEngine.kt`, frame kinds and `status` | Map REQUEST and PAGE, give PAGE its own pacing, remove SCAN_RECOVERY, add PUBLISHING |
| `TransferLimits.kt` and `TransferCoordinator.kt` | `B − 36` appears in both. Use the library's `max_chunk_size`. Re-measure the 400-octet state estimate |
| `ChatWire.kt` and `EngineViews.kt` | The feature name `tacr1` needs a new name in both places, and stored peer capabilities must be refreshed. The old name would let mismatched builds offer transfers that never start |

Its own tests should include a transfer of nine or more chunks, a cold recovery, a lost recovery request, and counts
above the signed 32-bit range.

Its budget there is 196,061 in the reviewed tests, so C becomes 196,021. The 183,929 figure used elsewhere in these
documents belongs to a different carrier, where C becomes 183,889.

## 4. Separate fix: Kotlin `poll()` loses events

This is an existing alpha.2 defect, not part of Draft 3. In `TacrEngine.kt`, `nextData` collects events in a local list
that `poll()` never returns. If the source is short or changed, or a read fails, the transfer fails or pauses and its
status is correct, but no event is delivered. It was confirmed by reading the source only.

- **Fix, as its own change:** queue events raised while pulling output and deliver them through the engine's normal event
  path, without changing what `poll()` returns.
- **Test:** a source that is truncated, one that changes, and one that fails with a retryable error between the offer
  and `poll()`. Each must deliver exactly one matching event, and status must agree with it.

It needs the owner's approval and does not depend on Draft 3.

## 5. Checks run on this proposal

Run from the repository root with Python 3 and no other packages:

```
python3 -B docs/proposals/v1-draft-3/tools/check_layout.py
python3 -B docs/proposals/v1-draft-3/tools/check_rules.py
for k in 0 1 2 3 4 5; do python3 -B docs/proposals/v1-draft-3/tools/check_lifecycle.py 5000 $((k*5000+1)) & done; wait
```

| Tool | What it covers | Result |
|---|---|---|
| `check_layout.py` | 253,665 paged layouts, form boundaries, first feasible budgets, rejected layouts, tree and proof verification, identical pages, exact wire totals equal to the audit's | Pass |
| `check_rules.py` | One group per audit finding. For four of them it first runs the earlier rule and requires the reported fault | Pass, all 7 groups |
| `check_lifecycle.py` | Random runs with up to 39 chunks: loss, duplication, reordering, corruption, crashes at each step, failed writes that damage other chunks, interrupted restores, one-page receivers that switch pages | 30,000 seeds: 29,878 confirmed, 122 ended in the expected storage failure (bytes destroyed after verification); 11,719 entered recovery |

| `check_rules.py` group | Earlier rule | Corrected rule |
|---|---|---|
| `b1` restore | Reports 3 valid chunks when 2 are good | 600 combinations of phase, damage, retained pages and repeated stops |
| `b2` publishing | Loses a file after COMPLETE | 72,400 traces with up to three stops, with unflushed names lost or kept; none lost |
| `h1` admission | Refuses chunk 7,864 on all 15,728 tries | Served at pull 7,865. With all classes saturated the longest wait is 299 pulls, limit 300 |
| `h2` residency | Discards 100 of 100 chunks | 246 of 246 accepted with one slot; full-V recovery with a lost page completes |
| `h3` recovery | Not rerun | One pass however often requested; 80 list cases; A, restart, A, bad B, valid B |
| `h4` budgets | Would admit a 2 GiB need into 1.5 GiB | Refused; the last of a budget is given once and held until cleanup is known |
| `m4` journal | Not the earlier text, but a journalled clear is shown to be unsafe | 84,035 commit points with stops and damaged records |

To see whether these checks can fail, 14 rules were broken one at a time in scratch copies. All 14 were detected.

Two gaps were found by the random model and not by the audit, and are now rules with tests: a page of the wrong list left
over after a crash could hold the only slot, and a transfer stopped between its last chunk and VERIFY_NORMAL had
nothing to wake it.

**What this does not show.** These are small abstract models. The file system, journal and budgets are simulations, and
every barrier in them works. A failed flush is represented only as a stop just before it. They say nothing about a real
disk, database, operating system or library, and they do not measure speed or memory. `h4` checks bookkeeping, not real allocation. No Draft 3 code, fixture, interoperability
run or power-loss test exists.
