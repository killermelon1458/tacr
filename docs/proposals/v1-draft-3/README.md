# TACR V1 Draft 3 (proposed): large files

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Revised a third time on 2026-12-29, after a third
> independent review, and waiting for a focused independent review. The active specification is [V1 Draft 2](../../../spec/v1/README.md), and both libraries
> implement Draft 2 only.

Draft 2 caps a file at 134 MB with 64 KiB messages, because every per-chunk list must fit in one message. Draft 3
splits those lists into pages and lets the receiver ask for chunks in windows. From about 2 KiB messages upward, message
size no longer limits the file.

| Read | For |
|---|---|
| [PROTOCOL.md](PROTOCOL.md) | Proposed normative wire format and lifecycle |
| [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md) | Limits, reservations, publishing the result, progress records |
| [DESIGN.md](DESIGN.md) | Trust analysis, alternatives, costs |
| [PLAN.md](PLAN.md) | Stages, tests, migration, checks already run |
| [AUDIT_RESOLUTION.md](AUDIT_RESOLUTION.md) | Every finding of the four reviews and its correction, and what happens to each Draft 2 rule |
| [Decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) | Approved scope and proposed decisions |
| [Decision 0004](../../../decisions/0004-bounded-recovery-fail-closed.md) | Approved policy: bounded recovery, fail closed |

## How a large transfer works

1. The sender offers 144 octets: sizes, the whole-file SHA-256, and a root hash that commits to the CRC-32C list.
2. The receiver estimates the cost, and the application accepts.
3. The receiver requests a page of checksums. The page proves that it belongs to the offer.
4. The receiver requests the chunks that page covers, while fetching later pages.
5. The whole-file SHA-256 decides success, as before. If it fails, SHA-256 pages locate the damaged chunks.
6. The receiver makes the result durable, and only then tells the sender that it is complete.

Files whose checksums fit in the offer skip step 3 and need no extra round trip.

## Changes from Draft 2

| Area | Change |
|---|---|
| MANIFEST, RECOVERY_MANIFEST | Carry the list if it fits, otherwise a 32-octet root |
| PAGE (type 9) | New. Part of either list, with its proof |
| REQUEST (type 4) | Replaces REQUEST_DATA. Target, u64 start and bitmap |
| DATA | u64 index, so the largest chunk is B − 40 instead of B − 36 |
| SHA-256 prefix | `TACR-V1-D3`, so Draft 2 and Draft 3 builds reject each other |
| Recovery | SCAN_RECOVERY merges into REPAIR; SHA-256 alone decides there |
| Restart | Chunks in doubt are shown apart from validated ones and rechecked locally. Only missing or bad bytes are sent again |
| Failed flush | Payload is written again, then flushed. Names are flushed again, which the adapter must declare to be enough |
| Sealed object | Never written again once it has passed the whole-object check. Doubt means a pause or a failure |
| Damaged records | Damaged progress is rechecked. A damaged lifecycle state closes the transfer; no older record is used |
| Files | The engine changes only what it holds in exclusive use, and deletes nothing after a failure or an unclear outcome |
| Selection | A page needs selected work, or an unanswered request, to keep its place |
| Sender | One pending bit for every chunk and page, so a valid request is never refused |
| Completion | New PUBLISHING state. COMPLETE needs durable storage or the application's confirmation, so memory stores no longer send it by themselves |

Unchanged: envelope, version octet, CRC-32C and SHA-256, receiver-driven transfer, explicit acceptance, completion
handshake, terminal states and the application's control of transport, timing and security.

## Decisions

| # | Decision | Status |
|---|---|---|
| 1 | Adopt this design as V1 Draft 3 and start stage 1 (specification and fixtures) | **Open.** Focused independent review of this revision first, then the owner |
| 2 | Compute the recovery list only when needed ([comparison](DESIGN.md#35-when-the-recovery-list-is-committed)) | Accepted by the owner, with the audit's conditions |
| 3 | Shared default limits | Deferred to stage 2 |
| 4 | Retire Python's SQLite payload storage | Favored by the owner; decided in stage 4 after [its conditions](STORAGE_AND_RESOURCES.md#58-pythons-sqlite-payload-storage) |
| 5 | Recheck stored chunks that are in doubt instead of clearing them ([comparison](DESIGN.md#37-bytes-in-doubt-after-a-crash)) | Accepted by the owner |
| 6 | Fix the Kotlin event defect ([details](PLAN.md#4-separate-fix-kotlin-poll-loses-events)) | Separate change, not started |
