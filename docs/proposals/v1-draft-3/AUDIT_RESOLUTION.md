# Draft 3 proposal: audit findings and inherited rules

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** "Corrected" below means corrected in this proposal's text and,
> where stated, in a design model. Every item is **waiting for independent re-review**.

Source: independent Codex audit of 2026-12-29, of TACR `4607a47cccef50afb409076161d94ad06a6afbe6`. The report is held
in the owner's private records (Git blob `d7f88f3ac93e28ad4e01d4e6a59e4e7c3ca0e8eb`). The owner accepted all findings.
[Decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) records the directions. P, S, D and L are [PROTOCOL.md](PROTOCOL.md), [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md),
[DESIGN.md](DESIGN.md) and [PLAN.md](PLAN.md). "Model" names a group in `tools/check_rules.py` unless another tool is given.

## 1. Findings

| ID and severity | Finding | Reproduced here? | Correction and reason | Text | Model now | Tests required later |
|---|---|---|---|---|---|---|
| **B1** Blocker | A restart can report damaged chunks as valid | Yes, exact trace | The transfer closes, every uncertain chunk is rechecked or cleared, and V, K and phase are committed before anything is shown or requested. A failed write in a live process follows the same path | P 6.4 | `b1`, `check_lifecycle.py` | L 2.2 Restore |
| **B2** Blocker | A crash before the directory flush can still lead to COMPLETE, then the file is lost | Yes, by simulation | New PUBLISHING state. Barriers are repeated even if the final name is visible. No replacing. Durable result only from capable adapters; otherwise the application confirms or the request is refused | P 6.5; S 5 | `b2` | L 2.2 Publishing, Durability policy |
| **H1** High | A full sender can refuse the same chunk forever | Yes, exact trace | One pending bit per chunk and page, reserved before the offer. Nothing is refused, and rotation bounds the wait | P 6.1; D 3.3 | `h1` | L 2.2 Admission and service |
| **H2** High | Dropping pages can discard every response | Yes, 100 of 100 | A page is kept until it has yielded something. Unchecked SHA-256 pages are fetched even with no holes | P 6.2, 6.3, 6.7; D 3.3 | `h2`, `check_lifecycle.py` | L 2.2 Page residency, Recovery |
| **H3** High | Regeneration, binding and conflicts were loose | By reading. The corrected rules are modelled | One bounded job per incarnation with a kept result; entries come only from the committed list; exact table for a second recovery list | P 6.1, 6.3; D 2, 3.5 | `h3` | L 2.2 Recovery list, Recovery job |
| **H4** High | The estimate cannot protect storage by itself | Yes, 2 GiB need against 1.5 GiB | Estimate and reservation are separate; the adapter declares its needs; three shared budgets; a reservation is held until cleanup is known | S 2, 3 | `h4` | L 2.2 Resources |
| **M1** Medium | Wrong minimum budget; bounds shown as exact | Yes. First paged MANIFEST is at B = 233 | Corrected examples, exact totals (equal to the audit's figures), and labelled lower bounds | P 7; D 5 | `check_layout.py` | L 2.1 |
| **M2** Medium | The subtree shortcut was underspecified | By reading | Removed from Draft 3 and its first qualification. Conditions for a later proposal are recorded. No wire change | D 3.6 | None: not present | None now |
| **M3** Medium | The largest chunk is not always best; defaults did not agree | Yes, both examples | The chosen chunk is estimated again at its final value, with no search promised. All default limits deferred to stage 2 with a list of points to settle | S 3.3, 4 | `check_layout.py` | L 2.2 Resources |
| **M4** Medium | Progress records could lose a clear | Yes, for a journalled clear | V and K are segmented. The journal only adds; clears and phase changes are checkpoints. Persistence proposal amended for windowed requests. Backend-neutral wording | S 5.4, 5.5, 6 | `m4` | L 2.2 Progress records |
| **M5** Medium | ARQS Chat needs more than a new chunk constant | Source references confirmed | Full list of changes, including the misread index and the ninth-chunk failure. Isolation of Draft 2 state | P 2.1; L 3 | None | L 3.2, in that application |
| **L1** Low | "Wrong index must fail" is false for identical pages | Yes | The negative test now needs different content, and the identical case is a positive test | P 4.3; L 2.1 | `check_layout.py` | L 2.1 |
| **L2** Low | Kotlin `poll()` drops events | Confirmed by reading | Recorded as a separate fix with its own test. **Not fixed** | L 4 | None | L 4 |

### Choices that differ from the audit's wording

- **H1.** The audit's simplest option is used. No bounded alternative is specified, so a sender that cannot reserve one
  bit per item refuses the transfer.
- **B1.** The audit asks to remove affected pages from K. Because uncertain chunks are cleared, K would remain true
  without this. The removal is kept: it is simple and costs only a local recheck.
- **M4.** The audit asks for detection and safe recovery of damaged journal records. Making the journal add-only means
  that losing records is always safe, which is simpler than proving which record was acknowledged.
- **B2.** Every COMPLETE now needs durable storage or the application's confirmation. This follows the owner's direction,
  but it **changes what memory stores do today** in both libraries.

No finding is disputed.

### Trade-offs that remain

- Space for the recovery list is reserved before every offer, although it is rarely used. It is small at normal message
  sizes and 4.9 GB for 100 GiB at 1 KiB.
- Storage that cannot bound damage, with no pages kept, loses all progress of a paged transfer in an unclean stop.
- Unlimited replay cannot starve a chunk, but it can waste time until a deadline passes.
- Publishing can end with an output that exists but was never confirmed durable, if flushes keep failing and the application
  gives up. This is reported, never shown as success.

## 2. Inherited Draft 2 rules

Every normative Draft 2 file was compared with the proposal. "Kept" means that the Draft 2 text applies unchanged.

| Draft 2 | Rule | Under Draft 3 |
|---|---|---|
| SPECIFICATION 1, 3, 5 | Application boundary, transfer identity, security limits, interfaces | Kept. A memory-only adapter may exist, but its COMPLETE needs hand-over (P 6.5) |
| SPECIFICATION 2 | Each manifest fits one message; no pagination | Replaced (P 3–5) |
| SPECIFICATION 4 | Validated means durable; verified means durable and sealed; progress reported honestly | Kept and made explicit for restore and PUBLISHING (P 6.4, 6.5) |
| SPECIFICATION 6 | Eight types; drafts matched out of band | Nine types. Drafts also isolated by context, store and ID (P 2.1) |
| ARCHITECTURE A–F | Generic layers know nothing of the wire | Kept. Pages, roots and pending sets belong to the V1 layers |
| WIRE_FORMAT 1–2 | Envelope, CRC-32C, SHA-256, tags | Kept, except the tag prefix (P 2.1) |
| WIRE_FORMAT 3 | Message bodies | Types 1, 3, 4, 6 changed, 9 added (P 5) |
| WIRE_FORMAT 4 | Validation order; invalid input has no effect | Kept and extended (P 5.6) |
| STATE_MACHINE 1 | DATA only on request; fair service; one recovery pass, kept; paused pass not restarted by messages | Kept. Admission is now guaranteed, and pages follow the same rules (P 6.1) |
| STATE_MACHINE 2 | Offer handles, stale handles, role collisions, atomic acceptance | Kept (S 2) |
| STATE_MACHINE 3, progress | Every hole is visible and eventually requested; nothing overwrites a valid chunk | Kept, limited to requestable chunks; unchecked pages are also outstanding work (P 6.2, 6.3) |
| STATE_MACHINE 3, recovery | SCAN_RECOVERY; both checksums in repair; conflict rules | Scan merged into REPAIR; SHA-256 alone; conflict rules kept as a table (P 6.3) |
| STATE_MACHINE 3, completion | Duplicate offers, COMPLETE, ACK, late and repeated messages | Kept. PUBLISHING ignores offers until VERIFIED (P 6.5) |
| STATE_MACHINE 4 | Deadlines, committed progress, liveness conditions, purge, terminal outcomes | Kept. Liveness restated with pages (P 6.7); cancel rule added for PUBLISHING (P 6.5) |
| RESOURCE_LIMITS, layout and capacity | Checked arithmetic; both lists must fit | Arithmetic kept; capacity replaced (P 2, 3) |
| RESOURCE_LIMITS, profiles | Baseline of B ≤ 65,536 and L ≤ 1 MiB; frame limit at least B | Kept. The baseline is now more work for one-octet chunks (S 4) |
| RESOURCE_LIMITS, policy | Finite quotas, bounded steps, reserved recovery space, pause under lowered limits | Kept, with adapter-aware reservations (S 2, 3) |
| STORAGE 1 | Adapter contract, stated failure model, immutable source | Kept, plus declared capabilities (S 5.1) |
| STORAGE 2 | Contents of durable records | Kept, plus K, the publishing record and generations (P 6.4; S 5.3, 6) |
| STORAGE 3 | Bytes before bits; checkpoints; seal before VERIFIED; commit before ACK | Kept. External publication is now specified step by step (S 5.3) |
| STORAGE 4, restore | Closed until rechecked and committed; phases on new holes | Kept. "Recheck or clear" when a page is not held; SHA-256 alone in REPAIR (P 6.4) |
| STORAGE 4, ownership | Never delete application files; replayable cleanup by identity | Kept (S 5.3) |
| TEST_REQUIREMENTS | All sections | Kept, with the additions and changed fixtures in L 2 |

Draft 2 remains the active specification. Nothing in `spec/v1` or the libraries was changed.
