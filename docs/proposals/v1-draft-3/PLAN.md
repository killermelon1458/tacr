# Draft 3 plan: stages, tests and migration

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** No stage starts without owner approval of the proposal.

## 1. Stages

Each stage is reviewed separately and ends with its own evidence.

| Stage | Work | Done when |
|---|---|---|
| 1. Specification and fixtures | Move the approved text into `spec/v1`; write new vectors; have the verifier derive results independently of the generator | Vectors pass, and an independent review finds no open defect |
| 2. Wire and lifecycle | Python and Kotlin codecs, page assembler, windows, incremental recovery, `estimate` | Both suites and two-way interoperability pass. Limits stay modest |
| 3. Progress records | Immutable part written once, segmented V, journal, strict mode | Cost per chunk is flat from 4 K to 1 M chunks; crash tests pass |
| 4. File-backed payloads | Python file destination, capability checks, safe publishing in both libraries | Crash tests pass at each publishing step; no second copy, shown by disk use |
| 5. Large-file qualification | Real and simulated large runs, resource measurements, validated limits | The matrix below is reported with its environments |

Stage 2 may first download all pages before requesting data. The wire rules are the same, but such a build MUST NOT be
reported as supporting incremental transfer. Kotlin's chunk counts are `Int` today and become `Long` in stage 2, which changes
its API. The persistence proposal's batched and volatile policies are not part of these stages.

## 2. Tests

### 2.1 Codec and arithmetic

- Every message at its smallest and largest size; truncation at each field boundary; extra octets.
- Every boundary in PROTOCOL.md section 7, and one below, at and above each: last inline N, first paged N, last
  single page, first two-page list, first increase in d.
- u64 values with the top bit set; L = 2^61 − 1 and one more; request starts near 2^64; products that would overflow.
- REQUEST: misaligned start, zero first or last octet, item at and past the end, wrong target for an inline list.
- Trees of 1 to 70 pages plus values around powers of two. Reject a wrong index, a changed sibling, a proof of the
  wrong length, swapped kinds and reordered entries.
- Draft 2 offers are rejected by Draft 3 and the reverse.

### 2.2 Lifecycle, with deterministic faults

| Area | Cases |
|---|---|
| Paging | One page; many pages; receiver holding one page only; payload moving while later pages are missing; page dropped and requested again |
| Messages | Loss, duplication, reordering, delay and corruption of each type, separately and combined |
| Bad pages | Invalid proof; valid page at the wrong index; page from another transfer; sender whose list disagrees with its root |
| Windows | Overlapping, disjoint and out-of-order windows; two simulated transports; sender at its pending limit; fairness when low indexes are requested repeatedly |
| Recovery | Every combination of inline and paged lists; repair while pages are missing; the subtree shortcut; stale colliding DATA; conflicting root; second failure |
| Restart | Each row of PROTOCOL.md section 6.4; crash between clearing V and adding to K; **held but unchecked page after a restart**; sender restart before serving recovery pages |
| Events | Every failure and pause reaches the application, including those raised while pulling output. Kotlin alpha.2 drops the ones raised inside `poll()`; status is correct but no event is delivered |
| Resources | Each limit just below, at and above; huge offers without matching allocation; concurrent transfers sharing a budget; disk full and resumed |
| Storage | Source changed mid-transfer; missing capability; crash at each publishing step; existing final file; cancel leaves application files alone |

CRC-32C collision fixtures drive the recovery cases. Random corruption alone will not reach them.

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

- Both ends of a transfer must run matching builds. Nothing translates between drafts.
- Finish or cancel transfers before upgrading. New stores refuse unfinished Draft 2 records with a clear reason and do
  not delete them or the application's files.
- Applications must review calls that use 32-bit chunk counts, any hard-coded `B − 36` (the largest chunk becomes
  B − 40), and any assumption that an offer contains every checksum. At B = 183,929 the largest chunk becomes 183,889.
- The libraries should provide the largest chunk for a budget, so applications stop computing it themselves.
- At least one development application already uses the Kotlin alpha.2 library for large files. It is not a production
  consumer, so this does not call for wire compatibility, but both of its ends must be updated together. If an
  application advertises TACR support to its peers, it needs a new capability name for Draft 3. An old name would let
  mismatched builds offer transfers that can never start.
- Published alpha.2 artifacts remain Draft 2 and stay as they are.

## 4. Checks already run on this proposal

| Tool | What it covers | Result |
|---|---|---|
| `tools/check_layout.py` | Page geometry over about 254,000 random layouts, form boundaries, tree and proof verification, size tables | Pass |
| `tools/check_lifecycle.py` | Abstract state model: up to 39 chunks, loss, duplication, reordering, corruption, crashes, one-page caches | 30,000 seeds pass; about 12,000 entered recovery and about 19,500 moved data while pages were missing |

The lifecycle model first stalled in recovery: after a restart, a held page that had not been checked was never looked
at again. That produced the rule in PROTOCOL.md section 6.3, step 3, and a required test above.

These are design checks. They are not implementations and prove nothing about the libraries, real bytes, storage or
speed. In the model every page fault is detected by definition, and it does not cover sender pending limits, the subtree
shortcut or conflicting roots. No Draft 3 code, fixture or interoperability run exists.
