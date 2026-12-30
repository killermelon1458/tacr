# Draft 3 plan: stages, tests and migration

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** No stage starts without owner approval of the proposal, which
> itself waits for a focused independent review of this revision.

## 1. Stages

Each stage is reviewed separately and ends with its own evidence.

| Stage | Work | Done when |
|---|---|---|
| 1. Specification and fixtures | Move the approved text into `spec/v1`; write new vectors; have the verifier derive results independently of the generator | Vectors pass, and an independent review finds no open defect |
| 2. Wire and lifecycle | Python and Kotlin codecs, windows, pending sets, stored pages, recovery in order with calculated pages, the crash rule, HELD, `estimate` and `reservation`, one engine counting itself. Default limits are proposed with measurements | Both suites and two-way interoperability pass. Limits stay modest |
| 3. Records | Lifecycle record and saved progress that meet STORAGE_AND_RESOURCES.md section 6, checkpoint interval, new versioned store format, disposing of unreadable transfers | Cost per chunk is flat from 4 K to 1 M chunks; crash tests pass; the default interval is chosen from measurements |
| 4. File destinations | Python file destination; **a tested value of R, or *no bound*, for each platform and storage type** including Android; then retiring Python's BLOB payloads | Crash and power-loss evidence for each value that is published; no second copy, shown by disk use; old BLOB stores can be exported |
| 5. Large-file qualification | Real and simulated large runs, resource measurements, validated limits | The matrix below is reported with its environments |

Until stage 4 has evidence, adapters declare *no bound* or are marked as unqualified. Stage 2 may first download all pages before requesting data. The
wire rules are the same, but such a build MUST NOT be reported as supporting incremental transfer. Kotlin's chunk counts are
`Int` today and become `Long` in stage 2, which changes its API.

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

### 2.2 Lifecycle and storage, with deterministic faults

| Area | Cases |
|---|---|
| Paging | One page; many pages; payload moving while later pages are missing; a stored page damaged, absent, in the wrong slot or lost in a power loss; an unrequested genuine page |
| Messages | Loss, duplication, reordering, delay and corruption of each type, separately and combined |
| Bad pages | Invalid proof; page at the wrong index or from another transfer with different content; a sender whose stored list no longer matches its root |
| Known keys | Every role against the same and a different manifest, with the declared B above and below the local limit |
| Starvation | The N = 7,865, B = 1,024 trace; everything pending and requested again before each pull; several transfers in one engine; restart with work pending; COMPLETE, cancel or a new incarnation between marking and handoff |
| Windows and selection | Overlapping, disjoint and out-of-order windows; two simulated transports; jumps before and after a request was handed off, with late DATA before and after its page arrives; no unselected chunk is ever requested; an empty selection |
| Crash rule | Chunks that share one unit, two units or none; a nonzero range offset; chunks smaller than the unit; a short last chunk; one chunk; **a stop at every step, then again at every step of what follows**; restarts without a write in between; scattered selections; intervals of one chunk, several and the whole file; *no bound* |
| Unclear steps | A failed write, a partial write, **a failed flush that drops the data, still shows it to readers and succeeds when repeated**, a write error noticed in the background; a failed or unclear addition, replacement and lifecycle commit, each then seen or not seen, durable or not, followed by a power loss |
| Real crash tests | Process kill and power loss on each platform and storage type that publishes a value of R, with the payload compared against what was recorded. A virtual disk that tears writes is evidence for the library, not for a device |
| Recovery | Every possible combination of inline and paged lists; stale DATA with the right CRC-32C; **all chunks present and one SHA-256 page repeatedly lost**; correct chunks with a wrong whole digest; no second recovery; a chunk whose offered CRC-32C is wrong, with a stop at every step; a restart in the middle; pages requested early |
| Recovery list | Every phase, and closed, against the same list, a different valid list and a bad tag; the sequence A, restart, bad B, valid B; a wrong length with a valid tag |
| Calculated pages | Every split of the tree gives the proofs of the full tree; the source changed before, during and after the pass and after a restart, with the length and the CRC-32C kept; repeated and out-of-order requests; memory at 1 KiB messages; a pass longer than the inactivity deadline |
| Completion | A stop on each side of VERIFIED, HELD and the confirmation; COMPLETE lost, then a restart; confirming twice, late, and for another incarnation; giving up while held; an application stopped between its rename, its flush, its record and the confirmation; memory destination refused without *hold*; records in memory only |
| Lifecycle record | Unreadable after a recovery list, a conflict, a cancellation and a completion: always stays closed; disposed of, then the same offer again; an unclear commit of each decision; nothing sent on a record that is not known to be durable |
| Resources | Each limit just below, at and above; huge offers without matching allocation; two acceptances against the last of a budget; `open()` interrupted, with an unreadable record, and over a lowered limit; disk full while a transfer ends; leftover engine files; a second engine on the same store |
| Events | Every failure and pause reaches the application, including those raised while pulling output. Kotlin alpha.2 drops the ones raised inside `poll()` |

CRC-32C collision fixtures drive the recovery cases. Random corruption alone will not reach them.

**Draft 2 fixtures whose expected result changes:** a repair chunk that matches SHA-256 but not CRC-32C (was failure, now
accepted); traces that name SCAN_RECOVERY; restore traces that recheck chunks, which now drop the ones near gaps; and all wire bytes with a tag, a DATA index or a request.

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
  every checksum, and any state that maps SCAN_RECOVERY.
- Every custom adapter declares what STORAGE_AND_RESOURCES.md section 5.2 asks. One that does not is treated as having *no bound*.
- The application creates the destination file, and moves it afterwards if it wants to. If it moves it, or uses a memory store, it must hold COMPLETE and confirm;
  otherwise its sender never sees completion.
- An application must handle one new situation: a transfer whose lifecycle record is unreadable, which ends with one explicit call.
- Published alpha.2 artifacts remain Draft 2 and stay as they are.

### 3.2 ARQS Chat

ARQS Chat uses Kotlin alpha.2. This list comes from reading its source at `a6d5d7dcaa7466c8d5b265570d572ff80f71d849`. No
change was made there, and which build is deployed was not checked.

| Where | Needed change |
|---|---|
| `TacrTransferEngine.kt`, `poll` | It reads a 32-bit chunk index at octet 28. With a u64 index that reads the upper half, which is 0 for every chunk below 2^32. Use a typed 64-bit index supplied by the library, not an offset into the frame |
| `TransferCoordinator.kt`, `allowed` | Counts sends per chunk with a limit of 8. With the misread index, the ninth *different* chunk would fail the transfer. Widen the counters and check the products |
| `TransferCoordinator.kt`, `requestChunks` and `poll` | Any request marks the chunk window as sent. A page request must not. Windows and cursors become 64-bit |
| `TransferCoordinator.kt`, retry | Must repeat lost page and recovery requests, also when no chunk is missing |
| `TacrTransferEngine.kt`, frame kinds and `status` | Map REQUEST and PAGE, give PAGE its own pacing, remove SCAN_RECOVERY, add HELD if it is used |
| `TransferLimits.kt` and `TransferCoordinator.kt` | `B − 36` appears in both. Use the library's `max_chunk_size`. Re-measure the 400-octet state estimate |
| `ChatWire.kt` and `EngineViews.kt` | The feature name `tacr1` needs a new name in both places, and stored peer capabilities must be refreshed. The old name would let mismatched builds offer transfers that never start |

**Effect on attachments.** ARQS Chat receives each file directly into its own private directory (`noBackupFilesDir`), under a
random name that only it uses, and keeps it there. That is exactly what the simplified design expects.

| Situation | Effect |
|---|---|
| App killed, phone restarted | Resumes **without reading the received part again**. It loses up to one checkpoint interval and the chunks next to gaps: with 8 MiB on average 5.4 MB, at most about 12 MB, by calculation |
| If its storage adapter has no tested value of R | Starts the file again after each interrupted download. For the largest tested file, 1.47 GB, that is 0.7 GB on average. **So a tested value for Android storage is needed before ARQS Chat migrates** |
| Network lost, transport changed | Unchanged |
| Finished file | Stays where it is; no rename. ARQS Chat can complete at once if it makes the file's name durable when it creates it. Whether its way of creating files does that on Android was not checked. If in doubt, hold COMPLETE and confirm after its own database commit |
| Failed or cancelled download | Unchanged: ARQS Chat owns the file and deletes the partial download itself |
| Damaged engine record | The attachment fails and must be sent again under a new ID. Kotlin alpha.2 already refuses such records and their keys. **Needed change:** `resumeActive` treats a transfer without status as lost and accepts the same ID again, which the engine refuses. It should report a failure and ask for a new transfer |
| Limits | It already checks free space itself and uses one engine, so nothing is lost with the shared budgets |

No attachment workflow becomes impractical, provided that a value of R is qualified. This comes from reading the source.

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

Run from the repository root with Python 3 and no other packages. The commands are independent, so they can run side by side.
Each takes less than a minute on sixteen threads. Use fewer at a time on a smaller machine.

```
T=docs/proposals/v1-draft-3/tools
python3 -B $T/check_layout.py
python3 -B $T/check_crash.py
python3 -B $T/check_rules.py
for k in 0 1 2 3 4 5 6 7 8 9 10 11; do python3 -B $T/check_lifecycle.py 2500 $((k*2500+1)) & done; wait
python3 -B $T/check_mutations.py
```

| Tool | What it covers | Result |
|---|---|---|
| `check_layout.py` | 253,665 paged layouts, form boundaries, first feasible budgets, rejected layouts, tree and proof verification, identical pages, exact wire totals equal to the first audit's, page store and recovery memory | Pass |
| `check_crash.py` | **The crash rule, searched completely.** Every order of writes, checkpoints, stops, power losses, failed and lying flushes and unclear progress records, without a limit on their number, for up to 5 chunks in 12 layouts with shared units, offsets and short tails, with and without CRC-32C collisions, in RECEIVING and in REPAIR | 2,899,785 states; no damaged chunk is kept, no write hits a chunk that is recorded as saved, no false VERIFIED, and every state can still finish. R = U − 1 is enough in 35,640 layouts. All five deliberately broken rules are noticed |
| `check_rules.py` | Nine groups of directed cases, below | Pass |
| `check_lifecycle.py` | Random runs with up to 39 chunks and everything at once: message faults, stops, failed flushes, unclear records, damaged neighbours and stored pages, jumping applications, all intervals, changed sources | 30,000 seeds: 28,992 confirmed and 1,008 stopped by a changed source. 11,650 entered recovery, 8,771 were restored after a stop or failure |
| `check_mutations.py` | Breaks 52 rules one at a time | 52 noticed |

| Group of `check_rules.py` | Result |
|---|---|
| `collision` | The CRC-32C collision fixture from `spec/v1/test-vectors/integrity.json`, and a wrong offered CRC-32C: 6,480 runs through 7,088 stops with real hashes. Always repaired, never accepted |
| `starvation` | An earlier rule refused chunk 7,864 on all 15,728 tries. Now it is served, and so is every item while all are requested again without end |
| `pages` | 2,120 flipped bits in stored pages all noticed. 246 of 246 answers are kept while the application jumps after every request; the first rule kept none of 100 |
| `known_keys` | 9 roles give the same answer whatever B is declared |
| `recovery_list` | 80 cases of phase, list and tag; one pass however often it is requested |
| `source` | 147 combinations of size and kept tree give the proofs of the full tree. 72 of 72 changes of the source are stopped, also with the same length and CRC-32C |
| `confirmation` | Every order of rename, flush, record, confirmation, stop and lost message: no COMPLETE before the application holds the file durably, and a path to an end from every state unless the engine's records are only in memory |
| `decisions` | 96 states: no decision that had an effect is undone. Acting on a record before it is known to be durable can undo one |
| `budgets` | Nothing is accepted before everything is counted. Unreadable transfers stay charged and known |

**Retired with their mechanisms:** the groups `publish`, `foreign`, `names`, `in_place`, `handover`, `records`, `ranges`, `older`, `authority`, `m4`, `kreq` and the parts of
`b1`, `r1`, `h2`, `r4`, `h3`, `h4` and `budgets` about uncertain chunks, sealed objects, page places, stored recovery lists and shared budgets.
What still applies from them is in the groups above.

**What this does not show.** These are small abstract models written by the proposal's author. `check_crash.py` is complete only for its few chunks and its picture of storage:
units that are damaged as a whole, and flushes that fail and then lie. **That a real device keeps damage within R is assumed, not shown, for every platform.** `check_rules.py` states
the classification table and checks its order, not a parser. Nothing here is evidence about a real disk, Android, a database,
an operating system or a library, and nothing measures speed or memory. No Draft 3 code, fixture, interoperability run or
power-loss test exists.
