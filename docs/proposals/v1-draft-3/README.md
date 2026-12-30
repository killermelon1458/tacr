# TACR V1 Draft 3 (proposed): large files

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Revised a fourth time on 2026-12-30 to make storage and restart
> simpler, and waiting for a focused independent review. The active specification is [V1 Draft 2](../../../spec/v1/README.md), and both libraries
> implement Draft 2 only.

Draft 2 caps a file at 134 MB with 64 KiB messages, because every per-chunk list must fit in one message. Draft 3
splits those lists into pages and lets the receiver ask for chunks in windows. From about 2 KiB messages upward, message
size no longer limits the file.

| Read | For |
|---|---|
| [PROTOCOL.md](PROTOCOL.md) | Proposed normative wire format and lifecycle |
| [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md) | Limits, budgets, what storage must promise, records |
| [DESIGN.md](DESIGN.md) | Trust analysis, alternatives, costs |
| [PLAN.md](PLAN.md) | Stages, tests, migration, checks already run |
| [AUDIT_RESOLUTION.md](AUDIT_RESOLUTION.md) | Every finding of the four reviews and its correction, and what happens to each Draft 2 rule |
| [Decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) | Approved scope and proposed decisions |
| [Decision 0004](../../../decisions/0004-bounded-recovery-fail-closed.md) | Approved policy: bounded recovery, fail closed |
| [Decision 0005](../../../decisions/0005-simpler-storage-and-restart.md) | Approved simplifications, and what they supersede |

## How a large transfer works

1. The sender offers 144 octets: sizes, the whole-file SHA-256, and a root hash that commits to the CRC-32C list.
2. The receiver estimates the cost. The application accepts and supplies a file.
3. The receiver requests a page of checksums. The page proves that it belongs to the offer, and stays on disk.
4. The receiver requests the chunks that page covers, while fetching later pages. Every few megabytes it saves its progress.
5. The whole-file SHA-256 decides success, as before. If it fails, SHA-256 pages locate the damaged chunks, in order.
6. The receiver tells the sender that the file is complete: at once, or when the application confirms that it has put it away safely.

After a crash the transfer goes on from the saved chunks. It receives again what was not saved yet, and the chunks next to gaps, which the interrupted write may have damaged.

Files whose checksums fit in the offer skip step 3 and need no extra round trip.

## Changes from Draft 2

| Area | Change |
|---|---|
| MANIFEST, RECOVERY_MANIFEST | Carry the list if it fits, otherwise a 32-octet root |
| PAGE (type 9) | New. Part of either list, with its proof |
| REQUEST (type 4) | Replaces REQUEST_DATA. Target, u64 start and bitmap |
| DATA | u64 index, so the largest chunk is B − 40 instead of B − 36 |
| SHA-256 prefix | `TACR-V1-D3`, so Draft 2 and Draft 3 builds reject each other |
| Recovery | SCAN_RECOVERY merges into REPAIR; SHA-256 alone decides there. The sender calculates the list only when asked and stores nothing |
| Restart, failed write | Saved chunks near a missing one are received again. How near is a number that the storage adapter declares and tests. Nothing is reread |
| Saving progress | One adjustable interval. Status shows saved and unsaved chunks apart |
| Damaged records | Damaged progress only forgets chunks. A damaged lifecycle record closes the transfer; no older record is used |
| Files | The application supplies the file and owns it. The engine writes chunks into it and never renames, moves or deletes it |
| Sender | One pending bit for every chunk and page, so a valid request is never refused |
| Completion | New optional state HELD: COMPLETE waits for the application's confirmation. Required for memory stores, which no longer send COMPLETE by themselves |

Unchanged: envelope, version octet, CRC-32C and SHA-256, receiver-driven transfer, explicit acceptance, completion
handshake, terminal states and the application's control of transport, timing and security.

## Decisions

| # | Decision | Status |
|---|---|---|
| 1 | Adopt this design as V1 Draft 3 and start stage 1 (specification and fixtures) | **Open.** Focused independent review of this revision first, then the owner |
| 2 | The seven simplifications of [decision 0005](../../../decisions/0005-simpler-storage-and-restart.md) | Approved by the owner and applied here |
| 3 | Shared default limits and the default checkpoint interval | Deferred to stage 2 and 3 measurements |
| 4 | Retire Python's SQLite payload storage | Favored by the owner; decided in stage 4 after [its conditions](STORAGE_AND_RESOURCES.md#55-pythons-sqlite-payload-storage) |
| 5 | Fix the Kotlin event defect ([details](PLAN.md#4-separate-fix-kotlin-poll-loses-events)) | Separate change, not started |
