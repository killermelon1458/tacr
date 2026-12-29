# TACR V1 Draft 3 (proposed): large files

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** Prepared 2026-12-29 for owner review. The active
> specification is [V1 Draft 2](../../../spec/v1/README.md), and both libraries implement Draft 2 only.

Draft 2 caps a file at 134 MB with 64 KiB messages, because every per-chunk list must fit in one message. Draft 3
splits those lists into pages and lets the receiver ask for chunks in windows. From about 2 KiB messages upward, message
size no longer limits the file.

| Read | For |
|---|---|
| [PROTOCOL.md](PROTOCOL.md) | Proposed normative wire format and lifecycle |
| [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md) | Limits, estimates, file-backed storage, progress records |
| [DESIGN.md](DESIGN.md) | Trust analysis, alternatives, costs |
| [PLAN.md](PLAN.md) | Stages, tests, migration, checks already run |
| [Decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) | Approved scope and proposed decisions |

## How a large transfer works

1. The sender offers 144 octets: sizes, the whole-file SHA-256, and a root hash that commits to the CRC-32C list.
2. The receiver estimates the cost, and the application accepts.
3. The receiver requests a page of checksums. The page proves that it belongs to the offer.
4. The receiver requests the chunks that page covers, while fetching later pages.
5. The whole-file SHA-256 decides success, as before. If it fails, SHA-256 pages locate the damaged chunks.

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
| Restart | New rules for when checksums are not at hand |

Unchanged: envelope, version octet, CRC-32C and SHA-256, receiver-driven transfer, explicit acceptance, completion
handshake, terminal states and the application's control of transport, timing and security.

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| 1 | Approve this design as V1 Draft 3 and start stage 1 (specification and fixtures) | Approve, after any independent review you want |
| 2 | Compute the recovery root only when needed, or put it in every offer ([comparison](DESIGN.md#35-when-the-recovery-list-is-committed)) | Only when needed. Including it is simpler, but the sender hashes every file twice |
| 3 | Shared default limits, including 1 GiB per object ([table](STORAGE_AND_RESOURCES.md#4-proposed-default-limits)) | Accept. This lowers Kotlin's 8 GiB default |
| 4 | Remove Python's SQLite payload storage once file storage passes its tests | Yes |

Decisions 3 and 4 do not affect the wire format and can wait until stages 2 and 4.
