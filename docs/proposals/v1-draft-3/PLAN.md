# Draft 3 plan: stages, tests and migration

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** No stage starts without owner approval of the proposal, which
> itself waits for a focused independent review of this revision.

## 1. Stages

Each stage is reviewed separately and ends with its own evidence.

| Stage | Work | Done when |
|---|---|---|
| 1. Specification and fixtures | Move the approved text into `spec/v1`; write new vectors; have the verifier derive results independently of the generator | Vectors pass, and an independent review finds no open defect |
| 2. Wire and lifecycle | Python and Kotlin codecs, page assembler, windows, pending sets, incremental recovery, restore with uncertain chunks, PUBLISHING with application hand-over, selection rules, `estimate` and `reservation`. Default limits are proposed with measurements | Both suites and two-way interoperability pass. Limits stay modest |
| 3. Progress records | Records that meet STORAGE_AND_RESOURCES.md section 6.1, strict mode, new versioned store format, setting a transfer aside | Cost per chunk is flat from 4 K to 1 M chunks; crash tests pass; each store shows that an interrupted commit leaves exactly one readable current state |
| 4. File-backed payloads | Python file destination, capability checks, engine-guaranteed publishing in both libraries, publish-without-replacing and repeatable name flushes qualified on each platform including Android, then retiring Python's BLOB payloads | Crash tests pass at each publishing step; power-loss evidence for each adapter that claims it; no second copy, shown by disk use; old BLOB stores can be exported |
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
| Known keys | Every role against the same and a different manifest, with the declared B above and below the local limit |
| Admission and service | Several transfers served by one engine; Every chunk and page pending while everything is requested again before each pull, one pull at a time, with controls repeated; the N = 7,865, B = 1,024 trace; restart with work pending; COMPLETE, cancel or a new incarnation between marking and handoff |
| Windows | Overlapping, disjoint and out-of-order windows; two simulated transports |
| Page residency | One place with an application that switches pages after every request (B = 1,024, N = 246); early request with one place; late or unrequested pages arriving; a page of the wrong list left over after a crash |
| Selection | A jump before and after a request was handed off, with the request lost, with 1, 2 and 4 places; only chunk 245 selected while a stale page 0 arrives; "finish" and "supersede", with the old DATA arriving before and after its page is gone; an unselected page followed by its delayed DATA; an empty selection; the limit on outstanding octets with a shorter last chunk, and a limit below one chunk; giving a page up before it was useful |
| Recovery | Every possible combination of inline and paged lists; repair while pages are missing; stale DATA with the right CRC-32C; **all chunks present and one SHA-256 page repeatedly lost**; correct chunks with a wrong whole digest; no second recovery; correct repair DATA before its page is checked, with the write count and V examined **before** the check; a chunk whose offered CRC-32C is wrong, with a stop at every step |
| Recovery list | Every phase, and paused, against the same list, a different valid list and a bad tag; the sequence A, restart, A, bad B, valid B; a wrong length with a valid tag |
| Recovery job | Page request before REQUEST_RECOVERY after a cold restart; both at once; many repeats; pause, then repeats; COMPLETE and cancel during the job; source changed with the length kept; one flipped bit in the stored list or tree, before and after a restart; a pass longer than the inactivity deadline |
| Restore | Each phase, for a restart and for a failed write in a live process, with and without damage evidence, stable reads and retained pages; **the CRC-32C collision fixture in PUBLISHING**, on the normal and the repaired path: rechecked in the verification phases, never written in PUBLISHING; one chunk in memory at a time; readers seeing different bytes between read, rewrite and final check; evidence that misses a neighbouring chunk; stops while uncertain chunks are being rechecked; bytes that readers see but the disk does not have; status checked **before** the first retry; stopped again during the recheck and on each side of the checkpoint; page check resumes with no message |
| Events | Every failure and pause reaches the application, including those raised while pulling output. Kotlin alpha.2 drops the ones raised inside `poll()`; status is correct but no event is delivered |
| Resources | Each limit just below, at and above; huge offers without matching allocation; two acceptances against the last of a budget; **further needs of an existing transfer while another context is not counted yet, in the same budget**; an unreadable record during the inventory; 1.5 GiB free for a 1 GiB transfer that needs a copy; commit with unknown outcome; disk full during cleanup; limits lowered before a restart; restoring in every order, with new offers in between and two contexts; the application taking over leftovers |
| Publishing | Process death on both sides of every step, then a second stop with unflushed names lost; **a failed payload flush that drops the change and succeeds when repeated**; failed name flushes on an adapter that declares them repeatable, and refusal of one that does not; every combination of the two names, and unreadable storage; the final name taken by another file, also with identical bytes, a reused file number, and **between a check and the next action**; every surviving copy after the output is lost, also across volumes; in-place output in a range at a nonzero offset, with the file replaced, moved, shortened or removed; cancel and expiry at each step |
| Durability policy | Engine-guaranteed refused for each missing capability; refused when only process death is covered; no COMPLETE from a memory store before hand-over is confirmed |
| Hand-over | Restart before and after the application made its copy, before and after its confirmation; by copy and by rename; COMPLETE lost, then a restart; repeated offer and repeated confirmation; **a stop after the rename and before the application's record; a failed commit at the application; cancel against an arriving confirmation**; cancel and expiry, then a late confirmation; a volatile engine |
| Progress records | Stop at every append, flush, fold and header switch; damage to each record; old-generation records left behind; an append that fails but reaches the disk, followed by an interrupted rewrite; a damaged progress segment with intact lifecycle state; **a damaged lifecycle state after a recovery list, conflict, cancellation, hand-over and cleanup, which must stay closed**; an unclear commit of each kind, with a second stop while it is being settled; setting a transfer aside, then the same offer again; cost per chunk flat as N grows |

CRC-32C collision fixtures drive the recovery cases. Random corruption alone will not reach them.

**Draft 2 fixtures whose expected result changes:** a repair chunk that matches SHA-256 but not CRC-32C (was failure, now
accepted); traces that name SCAN_RECOVERY; restore traces that recheck a chunk without its CRC-32C entry, which now use the uncertain set; every trace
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
- An application that takes the object itself must record the hand-over reference before taking the object, and answer *yes*, *no* or *pending*
  for it after a restart.
- An application must handle three new situations: a transfer whose lifecycle state is unreadable, private copies kept after a failure, and an
  outcome of "output may exist". Each ends with one explicit call.
- Every custom adapter must declare the capabilities in STORAGE_AND_RESOURCES.md section 5.1. One that does not is treated as having none.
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

**Effect of the fail-closed rules.** ARQS Chat receives each file directly into its own private directory (`noBackupFilesDir`), under a
random name that only it uses, and keeps it there. That is in-place output in exclusive use. So:

| Situation | Effect on attachments |
|---|---|
| App killed, phone restarted, network lost, transport changed | Unchanged: resumes from what it has. Kotlin's file adapter keeps no damage evidence, so a stop while receiving costs a local recheck and rewrite of the received part. Nothing is downloaded again, because at its frame size the checksum list fits in the offer up to about 9.6 GB |
| Stop while verifying or finishing | Continues, if the adapter declares *no damage without a write*. Its documented failure model already speaks only of interrupted writes; the declaration still has to be qualified |
| Published names, private copies, taking a name back | Not used by ARQS Chat, so none of the removed steps matter |
| Failed or cancelled download | Unchanged: ARQS Chat owns the file and deletes the partial download itself, as it does today |
| Damaged engine record | The attachment fails and must be sent again under a new ID. Kotlin alpha.2 already refuses such records and their keys. **Needed change:** `resumeActive` treats a transfer without status as lost and accepts the same ID again, which the engine refuses until the transfer expires. It should report a failure and ask for a new transfer |
| Exporting to a public folder | A copy that the application makes after completion. TACR is not involved |

No attachment workflow becomes impractical, so no owner decision is requested. This comes from reading the source.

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

Run from the repository root with Python 3 and no other packages. The commands are independent, so they can run side by side;
the whole set takes about two minutes on sixteen threads. Use fewer batches at a time on a smaller machine.

```
T=docs/proposals/v1-draft-3/tools
python3 -B $T/check_layout.py
python3 -B $T/check_rules.py
python3 -B $T/check_storage.py
for k in 0 1 2 3 4 5 6 7 8 9 10 11; do python3 -B $T/check_lifecycle.py 2500 $((k*2500+1)) & done; wait
python3 -B $T/check_mutations.py
```

| Tool | What it covers | Result |
|---|---|---|
| `check_layout.py` | 253,665 paged layouts, form boundaries, first feasible budgets, rejected layouts, tree and proof verification, identical pages, exact wire totals equal to the first audit's | Pass |
| `check_rules.py` | Eleven groups of directed traces, below | Pass |
| `check_storage.py` | Nine groups on files, hand-over, records, lifecycle decisions and budgets, below | Pass |
| `check_lifecycle.py` | Random runs with up to 39 chunks: loss, duplication, reordering, corruption, process death, power loss, failed flushes that drop writes but leave them visible, writes that damage other chunks with or without the right CRC-32C, interrupted restores, damaged sender lists, applications that jump around, limits in octets with a shorter last chunk | 30,000 seeds: 29,873 confirmed; 26 ended in a storage failure and 101 were abandoned after a pause, all with sealed bytes damaged or in doubt. 15,807 entered recovery, 10,790 had uncertain chunks, 186 returned from a verification phase. No run wrote to a sealed object, and no adapter that declares *no damage without a write* needed the application |
| `check_mutations.py` | Breaks 75 rules one at a time | 75 noticed, none survive |

| Group | Earlier rule | Corrected rule |
|---|---|---|
| `b1` restore | Reports damaged chunks as valid (first version). Sends 64 chunks again where 17 are needed (second version) | 7,056 combinations of phase, damage, adapter, retained pages, power loss and repeated stops. The restore itself writes nothing; rechecking holds one chunk at a time |
| `r1` whole digest | Verifies the CRC-32C collision fixture from `spec/v1/test-vectors/integrity.json` | 192 cases with real CRC-32C and SHA-256 never do, and never write a sealed object. SHA-only repair with a wrong offered CRC-32C finishes through 34 stops |
| `h1` admission | Refuses chunk 7,864 on all 15,728 tries | Served at pull 7,865. Longest wait with all classes saturated: 299 pulls, limit 300. Several transfers are served in turn |
| `h2` residency | Discards 100 of 100 chunks | 246 of 246 accepted with one place; recovery with nothing missing completes |
| `r4` selection | Page 7 delivered 2,000 times, 0 chunks requested. Promises to discard late DATA, then accepts it | 24 kinds of jump finish within 5 rounds with at most 4 unselected chunks. Late DATA, unselected pages, early release, unequal last chunk and too small limits tested one by one |
| `r3` known keys | Drops a conflicting 112-octet offer | 8 roles, same answer whatever B is declared |
| `h3` recovery | A tree rebuilt from a list with one flipped bit gives a second root | The damaged page is held back, and a new pass gives the same list. One pass however often requested; 80 list cases |
| `older` | An older checkpoint accepts list B after list A was accepted | Not allowed any more; see `authority` |
| `h4` reservations | Would admit a 2 GiB need into 1.5 GiB | Refused; the last of a budget is given once |
| `m4` journal | A journalled clear can be lost | 84,035 commit points |
| `kreq` | | 141 states with the K rule, 234 without; both safe. Correct DATA before the check writes nothing |
| `publish` | One failed name flush loses a completed file if the flush is not repeatable | Such adapters are refused; 135,700 traces with stops, power loss, failed flushes and cancellation lose nothing |
| `foreign` | Renames another program's file with equal bytes | 23,433 traces with files placed before, during and between a check and the next action: none moved, replaced or deleted. In 584 the output was replaced after the last check, which no engine can prevent |
| `names` | Deletes the surviving copy on another volume | 12 name combinations, unreadable storage, cancellation, every surviving copy kept |
| `in_place` | Completes with different contents | 9,302 traces on a range inside a longer file: replaced, moved, short or missing files are never completed |
| `ranges` | | 20,034 writes compared octet by octet |
| `handover` | Fails although the application holds the object | 130 states: COMPLETE only for a durable copy, a path to an end from every state, and separately no endless fault-free schedule |
| `records` | An ignored unclear append and a silent step back both revive bad chunks | 43,923 traces, including a damaged progress segment |
| `authority` | An older checkpoint changes the recovery list and continues finished transfers | All 368 states of decisions, unclear commits, damage and second stops: nothing decided is undone |
| `budgets` | Commits 190 of 100, and 110 of 100 while a context is not counted | Nothing is reserved before the inventory is complete; 720 restore orders over two contexts |

**Counterexamples.** All five findings of the third review were first reproduced on `e50c85c`, then turned into the cases above. Its two
mutations that survived, an unselected page and repair DATA before its page is checked, are now noticed.

**What this does not show.** These are small abstract models written by the proposal's author. The file system, journal,
budgets and application are simulations. They include a flush that fails and then lies, because systems are reported to do that;
it was not reproduced on a real system. `records` models two
chunks; `authority` models decisions without payload. They are not combined. The adapter declarations (exclusive use, repeatable name
flush, no damage without a write) are assumed, not shown for any platform. `r3` states
the classification table and checks its order, not a parser. Nothing here is evidence about a real disk, Android, a database,
an operating system or a library, and nothing measures speed or memory. No Draft 3 code, fixture, interoperability run or
power-loss test exists.
