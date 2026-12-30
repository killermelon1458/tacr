# Draft 3 proposal: review findings and inherited rules

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** "Corrected" below means corrected in this proposal's text and,
> where stated, in a design model. Every item is **waiting for independent re-review**.

| Source | Reviewed | Findings | Report (Git blob, in the owner's private records) |
|---|---|---|---|
| Independent audit (Codex) | `4607a47` | B1–B2, H1–H4, M1–M5, L1–L2 | `d7f88f3ac93e28ad4e01d4e6a59e4e7c3ca0e8eb` |
| Independent re-review (Codex) | `ee48927` | R1–R5 and further corrections C1–C10 (numbered here) | `8c80fa726c74a09fb191a45b45b97c6d90786a81` |
| Adversarial review by the proposal's author, not independent | `ee48927` | A1–A13, owner choices O1–O3, model gaps T1–T4 (numbered here) | `49d6bf5e869325d88ba86e398f78fc84db2ee4a3` |

[Decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) records the owner's directions. P, S, D and
L are [PROTOCOL.md](PROTOCOL.md), [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md), [DESIGN.md](DESIGN.md) and
[PLAN.md](PLAN.md). Models are groups of `tools/check_rules.py` or `tools/check_storage.py` unless another tool is named. Later
tests are in L 2.

**No finding needed a wire change, and none is disputed.**

## 1. Findings

### 1.1 Re-review and adversarial review

| ID and severity | Finding | Reproduced? | Correction | Text | Model |
|---|---|---|---|---|---|
| **R1** Blocker | A restore in PUBLISHING can accept matching CRC-32Cs after the whole digest failed | Yes, with the real fixture | Only a matching whole SHA-256 over stable bytes continues. A private object returns to RECEIVING or REPAIR; a visible or offered one fails | P 6.4; D 3.8 | `r1`, `b1` |
| **R2** High, **A9** Medium | Restored transfers escape the budgets | Yes, 190 of 100 | Inventory everything first, charge it even above the limit, reserve only the additional need, explicit write-off | S 2 | `budgets` |
| **R3** High | The declared-B limit hides conflicts for known keys | Yes, 112-octet offer | Actual frame limit for all input; declared B only for new offers and acceptance; table of roles | P 5.6; S 2 | `r3` |
| **R4** High, **A2** High | A page without selected work can hold the only place for ever | Yes, both traces | Pages need selected work or an unanswered request. Jumping: finish (one chunk per page) or supersede | P 6.2, 6.7; D 3.3 | `r4`, `h2`, `check_lifecycle.py` |
| **R5** High, **A7** Medium | Hand-over needs durable state, and a rename can make it fail | Yes, both | Recorded reference per incarnation, ask the application first, exact answers for repeated and late confirmations, stated limits of volatile mode | P 6.5, 6.7; S 5.6 | `handover` |
| **A1** High | Repeating a failed flush can lose the file after COMPLETE | Yes, name and payload flush | Repeat the operation, then the flush. An unrecorded flush counts as failed. The last copy is not deleted | S 5.3–5.5; P 6.2, 6.4 | `publish`, `b1`, `check_lifecycle.py` |
| **A3** Medium | A damaged stored recovery list gives a second root or a stall | Yes, real SHA-256 | Tag and root are committed and checked before every handoff. A new pass must reproduce them | P 6.1; D 2 | `h3`, `check_lifecycle.py` |
| **A4** Medium | COMPLETE could rest on process-death durability | By reading | Power-loss coverage of adapter and state store required, else hand-over | S 5.1, 5.2; P 6.5 | None: a declaration |
| **A5** Medium | Life of damage evidence and strength of identity undeclared | Yes, both | Both declared. No durable evidence: everything is in doubt. Weak identity: rehash to continue, never enough to delete | S 5.1; P 6.4 | `b1`, `publish` |
| **A6** Medium | Gaps in the publishing recovery table | Yes | All nine combinations and unreadable storage; new names committed first; unresolved intents reported and charged; copy and in-place steps; PUBLISHING always committed | S 5.4, 5.5; P 6.5 | `names`, `publish` |
| **A8** Medium | Failed appends and damaged checkpoints undefined | Yes, both | Settle an unclear commit with a new checkpoint before writing. No silent step back | S 6.1 | `records` |
| **A10** Low | Kept pages may be lost, so they do not protect progress | By reading | Solved by O1: pages are fetched again and the stored bytes rechecked | P 6.2, 6.4; D 3.7 | `b1` |
| **A11** Low | Publishing without replacing is hard to reach | Adversarial review's host test | No default until each platform is qualified. No "check, then rename" | S 5.7; L 1 | None |
| **A12** Low | Changing pages can be very wasteful | Yes | Limit on outstanding octets; no waste under the default policy; the text no longer suggests speed | P 6.2, 6.7 | `r4` |
| **A13** Low | Three statements too strong | Yes | Bound is per transfer, 5·T·m for a shared engine; separate WAIT_RECOVERY deadline; page counted in sender memory | P 6.1; S 3.2 | `h1`, `h4` |

| ID | Further correction asked for by the re-review | Result | Text or model |
|---|---|---|---|
| C1 | Staging ownership; an existing staging file was deleted | Corrected. Exclusive creation under a recorded name; an existing file is left alone; ownership declared | S 5.1, 5.4; `publish` |
| C2 | Replacement was allowed in one place and forbidden in another | Replacement removed everywhere | S 5.1 |
| C3 | In-place output skipped the PUBLISHING commit | The commit is always made | S 5.4; `publish` |
| C4 | Unlimited memory in the proof calculation | One step per bit, nothing kept | `check_layout.py` |
| C5 | Require guarantees, not formats | Six required guarantees; the layout is an example. The index of segments is bounded too | S 6 |
| C6 | Model checked ordinary CRC-32Cs during SHA-only repair | The check follows the governing list, and the wrong-CRC fixture runs through every stop | `check_lifecycle.py`, `r1` |
| C7 | Malformed recovery body with a valid tag | Length first, then tag, then conflict | P 5.4, 6.3 |
| C8 | Memory plan: pending bits in storage, native overhead | Both charged explicitly | S 3.2; `h4` |
| C9 | Durable order of segments, header and reclaiming | Required and modelled, with two wrong orders that fail | S 6.1; `records` |
| C10 | Wording: wire-triggered passes; "original inline entries or root"; cancellation drops pending output | Corrected | P 6.1 |

| ID | Owner choice or model gap | Result |
|---|---|---|
| O1 | Recheck uncertain chunks instead of clearing them | Adopted by the owner: P 6.4, D 3.7 |
| O2 | Reserve space for the recovery list before every offer | Kept |
| O3 | Return from PUBLISHING to repair | Adopted while the object is private: P 6.4, D 3.8 |
| T1 | Overwriting validated bytes was not noticed | Asserted on every write |
| T2 | CRC-only recheck during repair was not noticed | Damage now also keeps the CRC-32C |
| T3 | Foreign staging file was not noticed | Intruders at both names, before and during publication |
| T4 | Unrecorded staging name was not noticed | Every leftover file must be recorded or reported |
| | Two rules called unnecessary | The K rule is kept, journal sequence numbers are no longer required: D 3.9 |

### 1.2 First audit

| ID and severity | Finding | Correction, including this revision's changes | Text | Model |
|---|---|---|---|---|
| **B1** Blocker | A restart can report damaged chunks as valid | The transfer closes, and chunks in doubt leave V before anything is shown. They are now kept as uncertain instead of cleared | P 6.4 | `b1`, `check_lifecycle.py` |
| **B2** Blocker | A crash before the directory flush can still lead to COMPLETE | PUBLISHING state; no replacing; capable adapters or confirmation. Now also safe after failed flushes (A1) | P 6.5; S 5 | `publish` |
| **H1** High | A full sender can refuse the same chunk forever | One pending bit per chunk and page; rotation, now also over transfers | P 6.1; D 3.3 | `h1` |
| **H2** High | Dropping pages can discard every response | A page that was asked stays until it answers. Now bound to the selection (R4) | P 6.2, 6.3, 6.7 | `h2`, `r4` |
| **H3** High | Regeneration, binding and conflicts were loose | One bounded job per incarnation; exact conflict table; now with a recorded commitment (A3) | P 6.1, 6.3 | `h3` |
| **H4** High | The estimate cannot protect storage by itself | Estimate and reservation are separate; three shared budgets; now with an inventory after a restart (R2) | S 2, 3 | `h4`, `budgets` |
| **M1** Medium | Wrong minimum budget; bounds shown as exact | Corrected examples and exact totals | P 7; D 5 | `check_layout.py` |
| **M2** Medium | The subtree shortcut was underspecified | Removed. Conditions for a later proposal are recorded | D 3.6 | None: not present |
| **M3** Medium | The largest chunk is not always best; defaults did not agree | The chosen chunk is estimated again; defaults deferred to stage 2 | S 3.3, 4 | `check_layout.py` |
| **M4** Medium | Progress records could lose a clear | Records only add; clears are checkpoints. Now stated as guarantees (A8, C5, C9). Persistence proposal amended | S 6 | `m4`, `records` |
| **M5** Medium | ARQS Chat needs more than a new chunk constant | Full list of changes | P 2.1; L 3 | None |
| **L1** Low | "Wrong index must fail" is false for identical pages | The identical case is a positive test | P 4.3; L 2.1 | `check_layout.py` |
| **L2** Low | Kotlin `poll()` drops events | Separate fix with its own test. **Not fixed, still open** | L 4 | None |

### 1.3 Trade-offs that remain

- Space for the recovery list is reserved before every offer, although it is rarely used: 4.9 GB for 100 GiB at 1 KiB.
- Storage that cannot bound damage costs a local read, and usually a rewrite, of everything received so far after an unclean stop.
- By default, a jump may still request one unselected chunk per held page. "Supersede" avoids that and can waste answers.
- Unlimited replay cannot starve a chunk, but it can waste time until a deadline passes.
- Publishing can end with an output that exists but was never confirmed durable. This is reported, never shown as success.
- A volatile engine cannot repeat a lost COMPLETE after a restart.
- Which platforms offer publishing without replacing, above all Android, is unknown until it is tested.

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
| STATE_MACHINE 2 | Offer handles, stale handles, role collisions, atomic acceptance | Kept (P 5.6; S 2) |
| STATE_MACHINE 3, progress | Every hole is visible and eventually requested; nothing overwrites a valid chunk | Kept, limited to requestable chunks; unchecked pages are also outstanding work. "No app-unselected bits" gets one documented exception, at most one chunk per held page (P 6.2, 6.3) |
| STATE_MACHINE 3, recovery | SCAN_RECOVERY; both checksums in repair; conflict rules | Scan merged into REPAIR; SHA-256 alone; conflict rules kept as a table (P 6.3) |
| STATE_MACHINE 3, completion | Duplicate offers, COMPLETE, ACK, late and repeated messages | Kept. PUBLISHING ignores offers until VERIFIED (P 5.6) |
| STATE_MACHINE 4 | Deadlines, committed progress, liveness conditions, purge, terminal outcomes | Kept. Liveness restated with pages (P 6.7); cancel rule added for PUBLISHING, separate WAIT_RECOVERY deadline (P 6.1, 6.5) |
| RESOURCE_LIMITS, layout and capacity | Checked arithmetic; both lists must fit | Arithmetic kept; capacity replaced (P 2, 3) |
| RESOURCE_LIMITS, profiles | Baseline of B ≤ 65,536 and L ≤ 1 MiB; frame limit at least B for new offers, actual frame limit for known keys | Kept (P 5.6). The baseline is now more work for one-octet chunks (S 4) |
| RESOURCE_LIMITS, policy | Finite quotas, bounded steps, reserved recovery space, pause under lowered limits | Kept, with adapter-aware reservations and an inventory after a restart (S 2, 3) |
| STORAGE 1 | Adapter contract, stated failure model, immutable source | Kept, plus declared capabilities (S 5.1) |
| STORAGE 2 | Contents of durable records | Kept, plus U, K, the publishing record with its intents, the hand-over reference and the sender's recovery commitment (P 6.1, 6.4; S 5, 6) |
| STORAGE 3 | Bytes before bits; checkpoints; seal before VERIFIED; commit before ACK | Kept. External publication and failed flushes are now specified step by step (S 5.3–5.5) |
| STORAGE 4, restore | Closed until rechecked and committed; phases on new holes | Kept. Chunks in doubt leave V at once and are rechecked when their page is there; SHA-256 alone after the recovery list (P 6.4) |
| STORAGE 4, ownership | Never delete application files; replayable cleanup by identity | Kept, with declared ownership (S 5.1, 5.3–5.5) |
| TEST_REQUIREMENTS | All sections | Kept, with the additions and changed fixtures in L 2 |

Draft 2 remains the active specification. Nothing in `spec/v1` or the libraries was changed.
