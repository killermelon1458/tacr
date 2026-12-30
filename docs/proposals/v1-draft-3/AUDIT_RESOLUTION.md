# Draft 3 proposal: review findings and inherited rules

> **PROPOSED DRAFT 3. NOT APPROVED FOR IMPLEMENTATION.** "Corrected" below means corrected in this proposal's text and,
> where stated, in a design model. Every item is **waiting for a focused independent review**.

| Source | Reviewed | Findings | Report (Git blob, in the owner's private records) |
|---|---|---|---|
| Independent audit (Codex) | `4607a47` | B1–B2, H1–H4, M1–M5, L1–L2 | `d7f88f3ac93e28ad4e01d4e6a59e4e7c3ca0e8eb` |
| Independent re-review (Codex) | `ee48927` | R1–R5 and further corrections C1–C10 (numbered here) | `8c80fa726c74a09fb191a45b45b97c6d90786a81` |
| Adversarial review by the proposal's author, not independent | `ee48927` | A1–A13, owner choices O1–O3, model gaps T1–T4 (numbered here) | `49d6bf5e869325d88ba86e398f78fc84db2ee4a3` |
| Third independent review (Codex) | `e50c85c` | F1–F5, supplementary points G1–G6 (numbered here) | `bc18b2e62beb456a658a8887ee6deff87d9bb41e` |

[Decision 0003](../../../decisions/0003-draft3-paged-lists-and-windowed-requests.md) records the owner's directions, and
[decision 0004](../../../decisions/0004-bounded-recovery-fail-closed.md) the fail-closed policy. P, S, D and
L are [PROTOCOL.md](PROTOCOL.md), [STORAGE_AND_RESOURCES.md](STORAGE_AND_RESOURCES.md), [DESIGN.md](DESIGN.md) and
[PLAN.md](PLAN.md). Models are groups of `tools/check_rules.py` or `tools/check_storage.py` unless another tool is named. Later
tests are in L 2.

**No finding needed a wire change, and none is disputed.** [Decision 0005](../../../decisions/0005-simpler-storage-and-restart.md) (2026-12-30) then removed many of the
mechanisms that the findings were about. The corrections of `77c426b` are in that commit's version of this file. The tables below say what protects against each finding **now**.

## 1. Findings

"Gone" means that the mechanism with the defect no longer exists. Models are groups of `tools/check_rules.py` unless another tool is named.

### 1.1 Blockers and high

| ID and severity | Finding | What protects now | Text | Model |
|---|---|---|---|---|
| **B1** Blocker | A restart can report damaged chunks as valid | The crash rule: saved chunks within reach of a gap are dropped, and the smaller set is saved before the next write | P 6.4 | `check_crash.py` |
| **R1** Blocker | A restore can accept matching CRC-32Cs after the whole digest failed | Only the whole SHA-256 leads to success. A restart verifies again | P 6.4 | `collision` |
| **F1** Blocker | An older checkpoint can undo a recovery list, cancellation or failure | No older record is used, and none is acted on before it is known to be durable | P 6.4; S 6.1 | `decisions`, `recovery_list` |
| **B2** Blocker | A crash before the directory flush can still lead to COMPLETE | Gone: the engine changes no names. The application guarantees a durable name, or holds COMPLETE | P 6.5; S 5 | `confirmation` |
| **F2** Blocker | Replay can move a foreign file, complete a wrong output or delete the last copy | Gone: the engine never renames or deletes payload files. A replaced file is refused where it can be told; otherwise it is the application's guarantee | S 5.1 | None: nothing left to model |
| **H1** High | A full sender can refuse the same chunk for ever | One pending bit per chunk and page; rotation | P 6.1; D 3.3 | `starvation` |
| **H2**, **R4**, **A2**, **F4** High | Pages that come and go discard answers, stop the transfer, or make selection ambiguous | Gone: pages stay. Selection controls requests only | P 6.2; D 3.3 | `pages` |
| **H3** High | Recovery generation, binding and conflicts were loose | One pass per incarnation, exact conflict table, each page compared with the tree | P 6.1, 6.3 | `source`, `recovery_list` |
| **H4**, **R2**, **F5** High | Budgets can be overcommitted, above all after a restart | One engine counts everything it owns before it accepts anything | S 2, 3 | `budgets` |
| **R3** High | The declared-B limit hides conflicts for known keys | Actual frame limit for all input; declared B only for new offers and acceptance | P 5.6; S 2 | `known_keys` |
| **R5** High | Hand-over needs durable state, and a rename can make it fail | HELD is durable, and the engine does not look at the file. Limits of records in memory are stated | P 6.5; S 5.4 | `confirmation` |
| **A1** High | Repeating a failed flush can lose the file after COMPLETE | Chunks under a failed flush are received and written again. Name flushes are gone | P 6.4 | `check_crash.py` |
| **F3** High | Doubt can cause writes into a finished object | Gone: a restart writes nothing, and nothing is written or read after HELD or VERIFIED | P 6.4, 6.5 | `check_crash.py`, `check_lifecycle.py` |

### 1.2 Medium and low

| ID | Finding | What protects now | Text |
|---|---|---|---|
| **A3** | A damaged stored recovery list gives a second root | Gone: it is not stored. A changed source fails | P 6.1; D 3.5 |
| **A4** | COMPLETE could rest on process-death durability | Adapter and records must survive a power loss, or COMPLETE is held | P 6.5; S 5.2 |
| **A5** | Life of damage evidence and strength of identity undeclared | Gone. One declared number, R | S 5.2 |
| **A6**, **A7**, **A11** | Gaps in publishing, hand-over by rename, publishing without replacing is hard to reach | Gone | S 5.4 |
| **A8**, **M4** | Failed appends, damaged checkpoints and lost clears | Additions may be lost; removals replace the whole set before the next write; an unclear step means reading again | S 6.2; P 6.4 |
| **A9** | Restored transfers escape the budgets | As R2 | S 2 |
| **A10** | Pages may be lost, so they do not protect progress | Pages are not needed to restore progress | P 6.4 |
| **A12** | Changing pages can be very wasteful | Gone: a jump wastes nothing | P 6.2 |
| **A13** | Three statements too strong | No numeric bound is promised; separate WAIT_RECOVERY deadline; page counted in sender memory | P 6.1; S 3.2 |
| **M1** | Wrong minimum budget; bounds shown as exact | Corrected examples and exact totals | P 7; D 5 |
| **M2** | The subtree shortcut was underspecified | Not present. Conditions for a later proposal are recorded | D 3.6 |
| **M3** | The largest chunk is not always best; defaults did not agree | The chosen chunk is estimated again; defaults deferred to stage 2 | S 3.3, 4 |
| **M5** | ARQS Chat needs more than a new chunk constant | Full list of changes | L 3.2 |
| **L1** | "Wrong index must fail" is false for identical pages | The identical case is a positive test | P 4.3; L 2.1 |
| **L2** | Kotlin `poll()` drops events | Separate fix with its own test. **Not fixed, still open** | L 4 |

### 1.3 Numbered points

| ID | Status |
|---|---|
| C1–C3 staging, replacement, in-place commit; G1 recorded intent; G2 hand-over answers; T3, T4 foreign and unrecorded files | Gone with publishing |
| C4 unlimited memory in a calculation; C7 malformed recovery body; C10 wording | Still corrected |
| C5 guarantees instead of formats; C9 order of durable steps | Kept, shorter: S 6 |
| C6, T2 checks that follow the governing list | Kept: `collision`, `check_lifecycle.py` |
| C8 native overhead in the memory plan | Kept: S 3.2 |
| G3 repair DATA before its page is compared | No longer a rule: such DATA is a duplicate (D 3.8). Unselected pages may now be stored |
| G4, G5 limits of the liveness argument | Argument rewritten and shorter: P 6.7 |
| G6 platform support needs qualification | One question is left per platform: the value of R. Stage 4 |
| O1 recheck uncertain chunks; O2 reserve space for the recovery list | Reversed by the owner: decision 0005 |
| O3 return from publication to repair | Gone |
| T1 overwriting validated bytes | Asserted on every write in both state models |

### 1.4 Trade-offs that remain

They are listed in D 6. The most important one: everything about crashes rests on R, and no platform has been tested.

## 2. Inherited Draft 2 rules

Every normative Draft 2 file was compared with the proposal. "Kept" means that the Draft 2 text applies unchanged.

| Draft 2 | Rule | Under Draft 3 |
|---|---|---|
| SPECIFICATION 1, 3, 5 | Application boundary, transfer identity, security limits, interfaces | Kept. A memory-only adapter may exist, but its COMPLETE must be held (P 6.5) |
| SPECIFICATION 2 | Each manifest fits one message; no pagination | Replaced (P 3–5) |
| SPECIFICATION 4 | Validated means durable; verified means durable and sealed; progress reported honestly | Kept for saved chunks. Accepted but unsaved chunks are reported apart (P 6.2) |
| SPECIFICATION 6 | Eight types; drafts matched out of band | Nine types. Drafts also isolated by context, store and ID (P 2.1) |
| ARCHITECTURE A–F | Generic layers know nothing of the wire | Kept. Pages, roots and pending sets belong to the V1 layers |
| WIRE_FORMAT 1–2 | Envelope, CRC-32C, SHA-256, tags | Kept, except the tag prefix (P 2.1) |
| WIRE_FORMAT 3 | Message bodies | Types 1, 3, 4, 6 changed, 9 added (P 5) |
| WIRE_FORMAT 4 | Validation order; invalid input has no effect | Kept and extended (P 5.6) |
| STATE_MACHINE 1 | DATA only on request; fair service; one recovery pass, kept; paused pass not restarted by messages | Kept. Admission is now guaranteed, and pages follow the same rules. The pass keeps the tree, not the list (P 6.1) |
| STATE_MACHINE 2 | Offer handles, stale handles, role collisions, atomic acceptance | Kept (P 5.6; S 2) |
| STATE_MACHINE 3, progress | Every hole is visible and eventually requested; nothing overwrites a valid chunk | Kept in full, including "no app-unselected bits". Outside recovery only chunks whose entry is there are requested. In recovery the order is fixed (P 6.2, 6.3) |
| STATE_MACHINE 3, recovery | SCAN_RECOVERY; both checksums in repair; conflict rules | Scan merged into REPAIR; SHA-256 alone; conflict rules kept as a table (P 6.3) |
| STATE_MACHINE 3, completion | Duplicate offers, COMPLETE, ACK, late and repeated messages | Kept. HELD ignores offers until the application confirms (P 5.6) |
| STATE_MACHINE 4 | Deadlines, committed progress, liveness conditions, purge, terminal outcomes | Kept, including purge. An accepted chunk counts as progress before it is saved. Liveness restated (P 6.7); cancel rule added for HELD, separate WAIT_RECOVERY deadline (P 6.1, 6.2, 6.5) |
| RESOURCE_LIMITS, layout and capacity | Checked arithmetic; both lists must fit | Arithmetic kept; capacity replaced (P 2, 3) |
| RESOURCE_LIMITS, profiles | Baseline of B ≤ 65,536 and L ≤ 1 MiB; frame limit at least B for new offers, actual frame limit for known keys | Kept (P 5.6). The baseline is now more work for one-octet chunks (S 4) |
| RESOURCE_LIMITS, policy | Finite quotas, bounded steps, reserved recovery space, pause under lowered limits | Kept, except the reserved recovery space, which a stated memory bound replaces. Everything is counted at start (S 2, 3) |
| STORAGE 1 | Adapter contract, stated failure model, immutable source | Kept, plus the declared reach (S 5.2) |
| STORAGE 2 | Contents of durable records | Kept, plus the *hold COMPLETE* setting. Verification phases need no record (P 6.4; S 6) |
| STORAGE 3 | Bytes before bits; checkpoints; seal before VERIFIED; commit before ACK | Kept. Failed flushes and unclear commits are specified; external publication is the application's (P 6.4, 6.5) |
| STORAGE 4, restore | Closed until rechecked and committed; phases on new holes | Changed. Chunks in doubt are cleared, not revalidated: those within reach of a gap, or all if there is no bound. The smaller set is saved before the next write instead of before reopening. Unreadable lifecycle record fails closed (P 6.4) |
| STORAGE 4, ownership | Never delete application files; replayable cleanup by identity | Kept and simpler: the engine owns no payload files at all (S 5.1) |
| TEST_REQUIREMENTS | All sections | Kept, with the additions and changed fixtures in L 2 |

Draft 2 remains the active specification. Nothing in `spec/v1` or the libraries was changed.
