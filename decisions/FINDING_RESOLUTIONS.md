# Draft 1 finding resolutions

Original severity and confidence are reproduced for Codex. Claude assigned
severity and did not assign per-finding confidence labels. Claude confidence
is therefore unreported for each row. Related IDs identify shared corrections
or evidence. Dispositions apply to the Draft 2 candidate pending independent
review. Evidence labeled historical was produced by the original auditors.
The [validation report](../spec/v1/VALIDATION_REPORT.md) distinguishes
candidate checks from outstanding implementation qualification.

## Codex audit

[Original report](../audits/codex/AUDIT_REPORT.md) · [original findings data](../audits/codex/FINDINGS.json) · [validation evidence](../audits/codex/VALIDATION_RESULTS.md)

| Finding · original severity · confidence | Related | Assessment and evidence | Resolution, rationale and affected requirements | Required regression |
| --- | --- | --- | --- | --- |
| TACR-001 · High · Confirmed | — | Historical same-object ID substitution passes the Draft 1 digest equality predicate for both assertions. Candidate checks same bytes with distinct IDs, manifests and purposes. | Corrected in Wire §2.1, §3.7, Lifecycle §§1, 3 and Storage §2. Bind M and header in an unchanged-size tag. External integrity alone would restrict usable transports. | Both assertions under wrong ID, M and type, empty transfer, correct duplicate after restart and source release. |
| TACR-002 · High · Confirmed | AUD-12 | Historical poisoned recovery list can lock the receiver onto impossible replacements. Candidate malformed list fixtures fail tag validation. | Corrected in Wire §2.1, §3.6 and §4, Lifecycle §3 and capacity. Tag both lists before state effects. An up-front commitment to the recovery list incurs normal-path work. | Altered ordinary/recovery body, wrong recovery M, later valid list succeeds, exact recovery budget and one byte below. |
| TACR-003 · High · High confidence | AUD-06 | A key alone identifies both offers in the reported race. Draft 1 permits a mutable notification backing. | Corrected with exact live handles and stable first offer in Lifecycle §2. No deferred acceptance or wire field. | Duplicate and competing offers, stale handle after expiry/restart, same-ID readmission and competing accepts. |
| TACR-004 · Medium · Confirmed | AUD-20 | The historical 92/96 pair gives contradictory Draft 1 outcomes. Draft 2 has a 112/116 analogue. | Corrected in Wire §4 and Lifecycle §§2–3. Use candidate B subject to hard decoder caps. Retained B would exempt valid larger conflicts. | Valid larger conflict, hard cap refusal, malformed candidate, verified record and role collision. |
| TACR-005 · Medium · Confirmed | AUD-01, AUD-07 | Invalidation left no authorized retry bits and could stall after restart. | Corrected in Lifecycle §3. Expose current holes and default to all; retain custom selections without mandatory events. | Restore before first request and after repair, loss, one-at-a-time. |
| TACR-006 · Medium · High confidence | AUD-11 | Independent phase and progress commits expose impossible mixed generations. Historical crash trace and candidate checkpoint requirements agree. | Corrected in Architecture §§B–C and Storage §§1, 3–4. Require recoverable atomic checkpoint with opaque phase metadata; permit journaling. | Interrupt list and invalidation commits, reject inconsistent restore, revalidate repair without downgrade. |
| TACR-007 · Medium · High confidence | AUD-09, AUD-11 | Losing the last owner reference before release leaves an orphan; path reuse can cross allocation identity. | Corrected in Storage §§2–4 and Lifecycle §4. Persist cleanup identity and intent for engine allocations. Applications retain ownership of supplied storage. | Kill before/after release, path reuse, orphan staging, verified handoff, purge with retained cleanup intent. |
| TACR-008 · Medium · Confirmed | AUD-03, AUD-04 | Repeated low-index requests can starve a pending higher index. Aggregate delivery does not imply each obligation succeeds. | Corrected in Lifecycle §§1, 4. Require fairness across pending work and per-obligation delivery while live; cursor is one design. | Low-index re-requests, control/data fairness, per-index loss and deadline expiration. |
| TACR-009 · Medium · Confirmed | AUD-15 | Work can become invalid between queueing and pull or outlive an incarnation. | Corrected in Lifecycle intro and §§1, 3–4. Validate current intent at handoff, cancel stale output, allow already handed-off delays. | DATA before bitmap pull, finish/expiry/ACK/purge before pull, old asynchronous job after re-admission. |
| TACR-010 · Medium · Confirmed | AUD-02, AUD-12 | Duplicate-after-handoff can perform another whole-source pass. Historical traces support the cost. | Corrected in Lifecycle §1 and Capacity. Reserve cache until terminal, coalesce attempts. Persistent cache remains optional. | Repeated requests during and after generation, dropped responses, pause and restart with/without persisted cache. |
| TACR-011 · Medium · High confidence | AUD-02 | Frame count alone does not bound a whole-object scan. | Corrected in Capacity resource policy and Lifecycle. Document per-frame and per-step work, allow strictly bounded small-profile jobs. | Count max bytes and frames per step; cancel before publication. |
| TACR-012 · Medium · High confidence | AUD-05 | A restored valid layout can exceed newly configured limits without changing wire validity. | Corrected in Capacity resource policy and Storage §4. Pause explicitly, retain immutable geometry and a bounded policy path. | Lower per-frame and aggregate limit on restore, retain and resume. |
| TACR-013 · Low · Confirmed | AUD-11 | An embedded durable adapter can meet the contract without files. | Corrected in Architecture §C and Storage. Require adapter semantics and a durable option, not a concrete filesystem. | Run durability/bounds cases on a non-file-backed adapter. |
| TACR-014 · Low · Confirmed | — | Root package prose conflated geometry and requested indexes. | Corrected package README and guide. Sender fixes C, receiver chooses indexes. | Check admission and request cannot change geometry. |
| TACR-015 · Low · Confirmed | AUD-16 | Draft 1 positive verifier omitted the nonempty mask check. | Corrected in candidate fixture verifier and Test Requirements. Independent decoding and exact named negative predicate. | All-zero accepted-shape bitmap, malformed length/budget and mismatch of expected rejection reason. |
| TACR-016 · Informational · Open design question | AUD-14, AUD-17 | Fixed page fields add width to a single-page design; no V1 variability. | Adopted omission in Wire §3 and Capacity. Also derive N. | Missing and extra entries, exact manifest capacities and Draft 1 shape rejection. |

## Claude audit

[Original report and experiments](../audits/claude/AUDIT_REPORT.md) · [recorded results](../audits/claude/results/experiments.txt)

| Finding · original severity | Related | Assessment and evidence | Resolution, rationale and affected requirements | Required regression |
| --- | --- | --- | --- | --- |
| TACR-AUD-01 · High | TACR-005, AUD-07 | Historical E2 stalls under prior-request-only retry after invalidation. | Corrected in Lifecycle §3. All holes visible through a query, default all, phased retries. | Repair and accept interrupted before first new request, single-index progression. |
| TACR-AUD-02 · Medium | TACR-010, AUD-12 | Historical E4 measures redundant whole-source passes under duplicate requests and loss. | Corrected in Lifecycle §1 and Capacity with a required cache, reserved backing and single active job. | Count source passes after repeated losses and duplicates. |
| TACR-AUD-03 · Medium | TACR-008 | E3 demonstrates delay/duplication with ascending selection. Persistent re-requests can starve. | Corrected with fair pending service in Lifecycle §1. Cursor is illustrative. | Short retry interval with repeatedly requested low indexes and pending high indexes. |
| TACR-AUD-04 · Medium | TACR-005, TACR-008 | E1 works when jobs, selections, service, retention and bidirectional delivery are all sufficient. | Corrected in Lifecycle §4. Define obligations per transfer and meaningful committed progress. | Duplicate and invalid traffic do not extend inactivity; one undelivered obligation cannot imply success. |
| TACR-AUD-05 · Medium | TACR-012 | Configurations can have disjoint interoperable ranges under Draft 1. | Corrected Capability profiles. Baseline one transfer up to 1 MiB with 64 KiB frames, plus constrained declaration. Full mathematical storage limit was unnecessary for common capability coverage. | Both roles at profile boundaries with recovery and independent admission/quota refusal. |
| TACR-AUD-06 · Medium | TACR-003 | Draft 1 pending deduplication/lifetime underdefined. Deferred accept would renew an old decision. | Corrected Lifecycle §2: pin exact offer, bounded lifetime, reject stale operation, no duplicate deadline extension. | Duplicate, conflict, stale after restart and pre-admission DATA. |
| TACR-AUD-07 · Medium | TACR-005, AUD-13 | E1 and E6 support that request history is not a content safety barrier. | Corrected Lifecycle §3 and Storage §2. Drop durable A; retain sender gating and phase/data checks. | Eligible delayed DATA without receiver request history, pre-admission discard and stale CRC collision rejected in repair. |
| TACR-AUD-08 · Low | AUD-09 | E5 shows lost COMPLETE can remain unresolved after local confirmation expiry. | Corrected Lifecycle §§3–4. Retained verified record answers identical offers and accepts valid late ACK. Active retry stops on expiry. | Expire, reoffer, COMPLETE, duplicate or late ACK, historical verified output intact. |
| TACR-AUD-09 · Low | TACR-007, AUD-08 | An engine without retained state cannot identify delayed offers. | Corrected Lifecycle §4. Fresh candidacy after purge, replay recognition provided by retained state or app history. | Delayed offer before and after purge, re-admission policy and stale handle. |
| TACR-AUD-10 · Low | AUD-12, AUD-15 | Draft 1 read failure could be pausable or terminal depending on section. | Corrected Storage §1 and Lifecycle §1. Explicit retryable versus fatal I/O and SOURCE_CHANGED. | Transient reads, short source, CRC/SHA mismatch and failed durability barrier. |
| TACR-AUD-11 · Low | TACR-006, TACR-007 | Adjacent arbitrary-sized chunks may share physical write units. | Corrected Storage §§1, 3–4. Require isolation or known conservative affected ranges, preserving repair metadata. | Interrupted write damages neighbor; atomically clear both suspect progress bits or safely fail. |
| TACR-AUD-12 · Low | TACR-010, AUD-02 | A CRC-preserving source change can otherwise surface only at receiver repair. | Corrected Lifecycle §1. MUST compare length, chunk CRCs and whole SHA in the existing source pass before publishing. | Use the known collision pair for source mutation; no recovery reply published on mismatch. |
| TACR-AUD-13 · Low | AUD-07 | Durable WAIT_RECOVERY suffices to gate valid response and recover after restart. | Corrected Lifecycle §3 and Storage §2. Remove the extra request flag. | Drop early list in normal receive; accept applicable list in WAIT_RECOVERY without a persisted send flag. |
| TACR-AUD-14 · Low | TACR-016, AUD-17 | N and pagination fields are derived/fixed, and representation bounds cannot bind after wire capacities. | Corrected Wire §3 and Capacity. Remove fields and distinguish defensive algorithm bounds. | u32 ceiling and next-object-byte rejection, list shape and both capacity cliffs. |
| TACR-AUD-15 · Low | TACR-009, AUD-10 | Local operations on preparation, verification and terminal records were ambiguous. | Corrected Lifecycle intro and §§1, 4. Define state outcomes and distinguish reason semantics without common language ABI. | PREPARING drops input, expiry preserves verified state, active purge rejected. |
| TACR-AUD-16 · Low | TACR-015 | Original positive shape audit and supplemental negatives expose predicate gaps. | Corrected fixture structure and Test Requirements. Named faults and contextual references distinguish branches. Lifecycle traces are qualification inputs. | Short control/DATA/bitmap and completion payloads, conflicts, multi-hole recovery, drift/label verification. |
| TACR-AUD-17 · Informational | TACR-016, AUD-14 | Capacity cost is inherent in the retained single-message recovery list. | Documented trade-off in rationale and Capacity. Pagination remains deferred under project scope. | Recalculate small/exact and large capacities from encoded sizes. |
| TACR-AUD-18 · Informational | TACR-001 | Historical CRC experiment verifies correlation for chunk-only corruption. Candidate uses the known equal-length collision. | Clarified in Wire §2 and rationale. Retain frame and source metadata checks with separate responsibilities. | Same header and unchanged trailer on colliding chunk, different whole SHA. |
| TACR-AUD-19 · Informational | AUD-14 | Historical C/JVM evidence shows unsigned and native-width hazards. | Documented widening and platform limits in Guide. Capacity arithmetic stays checked. | u32 high bit, near-u64 generic ranges and signed/native conversion gates. |
| TACR-AUD-20 · Informational | TACR-004, AUD-06 | Role collision and incompatible active manifest are distinct lifecycle events. | Clarified Lifecycle §§2–3 and decision record. Preserve sender at role collision; fail active receiver on fully valid different immutable offer. | Wrong-role offer, conflicting pending candidate, active conflict and terminal immunity. |
| TACR-AUD-21 · Informational | AUD-04 | Reoffer suffices for eventual progress but cannot replace immediate known-ID solicitation. | Retained REQUEST_MANIFEST in Wire §3.2 and Lifecycle §§1–2 for the bounded app-directed use case. | Known-ID solicitation, unknown-ID reoffer and ignored solicitation when sender is terminal. |

## Claude Draft 2 review D2-REVIEW-01

Claude reviewed `5a9c75eee00c444e9353be23acff4f86a0f839e6` in
[D2-REVIEW-01](../audits/claude-draft2/reviews/D2-REVIEW-01_5a9c75e.md).
In [D2-REVIEW-02](../audits/claude-draft2/reviews/D2-REVIEW-02_0afdc1f.md),
Claude verified every disposition below against
`0afdc1ff9bf2928e71a0708ace9517a31080f35f` and accepted all ten.
Each entry is closed. All identified implementation-blocking specification
defects are resolved.

| Finding and original classification | Assessment and evidence | Disposition and affected requirements | Regression |
| --- | --- | --- | --- |
| D2R-01 · Medium · High confidence, confirmed ambiguity | A torn neighbor can survive to final repair verification and exhaust the single recovery phase. Claude's fault model distinguishes this from unsafe publication. Local checks exercise ordinary CRC revalidation and repair SHA detection of a CRC collision. | **Accepted with a stronger restore rule.** Architecture §C, Storage §§1, 3–4 and Qualification §6 require a conservative durable checkpoint before resuming any affected active receiver, including normal receive. Recover or clear known ranges, or revalidate all V-set chunks when the impact is unknown. Reads must reflect durable state. The existing byte barrier, metadata ordering, exact whole digest and durable seal still apply. Revalidation can avoid a per-write intent barrier at the cost of another scan. Refines AUD-11 and TACR-006. | Known and unknown affected ranges, ordinary and repair restart, interruption of revalidation and metadata publication, retained recovery state. |
| D2R-02 · Medium · High confidence, confirmed regression | Draft 1's opening qualification contract was removed when fixture documentation was replaced. | **Accepted.** Qualification preamble and §§8–9 restore the deterministic simulator and persistent adapter gates, evidence metadata, constrained fixture exemption, and bidirectional interoperability between at least two independent implementations in different languages before freeze. Receiver acceptance follows admission under Draft 2. | Compare the corrected requirements to the Draft 1 gates, including an explicit check of both language and adapter requirements. |
| D2R-03 · Low · High confidence, confirmed regression | Draft 1 README defined authority and capitalized terminology, which the new document list alone did not preserve. | **Accepted.** README and Qualification §1 restore each normative document's subject authority, normative precedence over fixtures, defect treatment for contradictions, RFC 2119/8174 semantics and native independent implementations. | Check the standalone package links, conflict wording and keyword list. |
| D2R-04 · Low · Confirmed | An encoded list length bounds the count without multiplying the untrusted derived N. The valid-wire capacity equations are unchanged. Claude's C probe found the counterexample in a wrapping formulation that also omitted the SHA bound. | **Accepted.** Wire §4 requires deriving the bounded entry count from payload length, checking L and C, dividing to compare counts, and comparing recovery capacity by division. Capacity retains the explicit SHA bound. | Malformed list alignment, a large claimed layout with no entries, the SHA input boundary, and a scalar 2^62 admission rejection. |
| D2R-05 · Low · High confidence | The profile's largest possible frame and declared B differ. For the sample they are 160 and 192; cap 170 distinguishes them. | **Accepted.** Capacity, Wire §4 and Lifecycle §2 require local cap ≥ B for new offers and acceptance and pause active restore below B. Known-key MANIFEST comparison continues to use actual frame cap and candidate wire validity, independent of fresh admission. | Cap 170 and cap 192 on admission and restore, and a valid known-key conflict whose declared B exceeds the cap. |
| D2R-06 · Low · Medium confidence, design analysis | One local originator could assign an identical ID and manifest to two destinations, producing indistinguishable completion assertions. A context cannot be reconstructed from wire bytes. | **Accepted with originator scope.** Core §3 requires fresh IDs across all locally originated transfers, including concurrent allocation, restart and purge. Independent remote originators can still coincide; application routing remains required. No wire field or global ID registry is added. | Qualification §4 tests identical objects for different receivers, duplicate local allocation and equal IDs from independent originators. Existing wrong-ID and same-object frames pin wire binding. |
| D2R-07 · Low · Confirmed | Encoded N and start/count fields no longer exist. | **Accepted.** Qualification §3 tests derived chunk count against encoded payload, with missing, extra and misaligned entries. | Existing missing/extra entries and Draft 1 shape negatives, plus new alignment fixture. |
| D2R-08 · Informational | Clearing mismatched bits first is conservative. A restored read-only SCAN_RECOVERY can skip cleared bits and finish. The reverse can retain CRC-only bits under repair. Claude's negative control observed 64 failed repairs. | **Accepted as an optional implementation method.** Storage §3 permits ordered clears before repair commit alongside atomic publication. Lifecycle §3 delegates to that ordering and keeps one recovery phase. | Cut between clear batches and before phase publication, verify the resumed scan and repair holes. |
| D2R-09 · Informational | Strict control priority can starve DATA. The budget negatives include multiple potential failures. Claude's directed evidence includes transfer-ID corruption with valid frame CRC. | **Accepted with alternative regression coverage for transit-only ID corruption.** Lifecycle §1 and Qualification §§3–4 name control type fairness and its service bound. Added scheduler and capacity traces, bounded-count checks and first-check labels. Retained the candidate's exact wrong-ID valid-envelope negatives for both assertions and recorded Claude's transit-only evidence against the reviewed wire encoding. | Continuous MANIFEST/recovery re-raise and pending DATA, declared vs actual cap, overflow and rejection-stage fixtures, existing wrong-ID completion and acknowledgment negatives. |
| D2R-10 · Low · Confirmed | The prior text made replies to an identical offer in retained terminal states both required and optional. | **Accepted.** Lifecycle §3 requires coalesced COMPLETE in VERIFIED and VERIFIED_UNCONFIRMED_EXPIRED and permits it in CONFIRMED. Timer-driven retry stops in either terminal state. | Expire, deliver an identical offer, confirm late, then verify historical success and optional replies after confirmation. |

## Claude Draft 2 review D2-REVIEW-02

The four observations below are open and nonblocking. Proposed directions
are candidates for [central specification change control](../implementations/README.md#specification-change-control).
The reviewed specification and fixtures remain the approved baseline.

| Finding and severity | Affected requirement and observation | Proposed direction and evidence |
| --- | --- | --- |
| D2R-11 · Low | Storage §4 and Wire §4. Input disposition while a persistent transfer is unavailable for restart revalidation is unspecified. | Consider discarding frames without advancing state or replying. Qualify that retransmission recovers frames arriving during restore. |
| D2R-12 · Informational | Storage §§1, 4. Adapters that cannot distinguish process termination from possible storage damage may require O(L) readback on each restart. | Preserve the durability and correctness rules. Measure readback cost and consider faster restore only where the adapter can establish that relevant bytes remain trustworthy under its documented failure model. |
| D2R-13 · Informational | Core §3. The relation between random 128-bit IDs and sender-wide collision prevention needs clarification. | Distinguish probabilistic uniqueness, allocation collision detection against retained IDs and the scope of non-reuse. Assess an implementable policy across contexts, restart and purge. |
| D2R-14 · Informational | Lifecycle §2 and Capacity receiver limits. Local reporting order is unspecified when a different pending MANIFEST also fails the applicable budget limit. | Clarify deterministic local validation and reporting order. Preserve wire behavior. Add a directed qualification case if a rule is approved. |

## M6 implementation observations

M6 continues to use reviewed normative revision
`0afdc1ff9bf2928e71a0708ace9517a31080f35f`. This triage records behaviors
and follow-up work. It does not change normative requirements or fixtures.
The independent implementation baselines are Python `c317bd2` and Kotlin
`7e27563`.

| ID | Classification and severity | M6 disposition and evidence |
| --- | --- | --- |
| D2R-11 | Specification clarification · Low | Open. Both engines drop input during active restore revalidation and rely on application retry. Distinguish active revalidation from resource pause when clarifying this language (see K-02). Retain the restart and retransmission regressions. |
| D2R-12 | Performance concern · Informational | Open. Measure readback independently of wire throughput. A better adapter guarantee or a documented clean checkpoint can avoid some reads. Preserve conservative readback for uncertain ranges. |
| D2R-13 | Specification clarification · Informational | Open. Both implementations check all live and retained locally originated IDs across contexts. Random freshness after purge remains probabilistic. Preserve concurrency, restart, and collision tests. |
| D2R-14 | Local diagnostic ordering · Informational | Open. The two engines can use different diagnostic names for a valid pending-offer conflict. Both preserve the original exact offer and send no conflict response. The admission-race fixture covers the observable behavior. |
| K-01 | Local policy and possible specification clarification · Low | Open, nonblocking. Admission and restore define a cap check. Kotlin also pauses when a running receiver's configured cap drops below B. A future clarification could specify an observable pause on live policy reduction. Existing runtimes keep immutable geometry. |
| K-02 | Specification clarification related to D2R-11 · Low | Open, nonblocking. Kotlin handles valid known-key MANIFESTs while paused for resources and drops other messages. Python can defer MANIFEST processing when a restored transfer awaits revalidation. Consider explicit requirements for each kind of unavailability. No frame format change is implicated. |
| K-03 | JVM platform limit and optional fixture documentation · Informational | Open, nonblocking. A fixture cap at the wire maximum exceeds native JVM array capacity. A constrained byte-array cap above every frame in those fixtures preserves results. Keep wire arithmetic and actual native input limits separate. |
| M6-K-IMPL-01 | Kotlin file-adapter defect · Moderate | File store reads can allocate from an oversized checkpoint or session marker before record validation. Reported to the Kotlin maintainer for bounded reads and a constrained-heap restore regression. No normative correction required. |

K-01 through K-03 originated in Claude's Kotlin independent qualification
issue submission for `7e27563`. M6-K-IMPL-01 originated in Codex's
adversarial Kotlin review during interoperability work.

## M6 closeout dispositions

Recorded 2026-12-03 by the primary maintainer (Claude, successor to Codex as
M6 coordinator) after the final pinned qualification: Python `969d43d`,
Kotlin `32d9c04`, spec `0afdc1f` (see
`implementations/interop/QUALIFICATION.md`, "Final pinned M6
qualification"). The table above is the M6 triage; this table supersedes its
"Open" statuses. Text-only normative clarifications were committed in
`cbd975a` after focused review by the Kotlin maintainer (coordination
M6-UPDATE-05). No frame bytes, fixtures, vectors or capacity changed.

| ID | Source | Classification | Severity | Validation | Resolution and status | Regression evidence |
| --- | --- | --- | --- | --- | --- | --- |
| D2R-11 | D2-REVIEW-02 | Normative ambiguity | Low | Both engines drop input to restoring transfers; reproduced in cross-language restart traces | **Resolved by clarification** `cbd975a` (Storage §4): input to a restoring or paused transfer does not change validated state, reply or count as progress; liveness via application retry. | Shared harness restart cases; xharness `collision_dropped` accounting |
| K-02 | Kotlin M5 issue | Normative ambiguity (with D2R-11) | Low | Kotlin fails a resource-paused receiver on a conflicting known-key MANIFEST; Python discards | **Resolved by clarification** `cbd975a`: a resource-paused receiver MAY classify (including MANIFEST_CONFLICT) or MAY discard. Both wire-invisible. | Kotlin `SchedulingTest` paused-conflict rows; Python engine drop |
| K-01 / M6-P-01 | Kotlin M5 issue; Kotlin review of Python | Normative ambiguity with liveness impact; Python defect | Medium | Reproduced (Python livelocked: requests whose DATA was always rejected) | **Resolved.** Python fixed `ba3b4dd`; Kotlin already conformed. Normative clarification `cbd975a` (Resource limits). | Python `test_engine` live-cap regression; shared directed pause/resume; Kotlin `SchedulingTest` runtime cap |
| D2R-12 | D2-REVIEW-02 | Performance concern | Informational | Python reads back all validated chunks on every restart; Kotlin skips after orderly close | **Deferred improvement.** Correctness unaffected; conservative readback preserved. | Restart benchmarks not separately measured |
| D2R-13 | D2-REVIEW-02 | Documentation issue | Informational | Both check live and retained local IDs across contexts | **Deferred** wording clarification; no behaviour change needed. Random freshness after purge stays probabilistic. | Concurrency and ID-collision tests in both |
| D2R-14 | D2-REVIEW-02 | Implementation-specific (local diagnostic names) | Informational | Different local names, identical wire behaviour | **Closed as local**; no normative rule needed. | Admission-race fixture |
| K-03 | Kotlin M5 issue | Implementation-specific limitation (JVM array capacity) | Informational | Confirmed | **Documented limitation**; wire arithmetic separate from native input caps. | Kotlin fixture cap rows |
| M6-P-03 | Kotlin review of Python | Correctness defect (progress semantics) | Low | Reproduced in both | **Fixed** Python `ba3b4dd`, Kotlin `5ea91cf`. | Restore-invalidation regressions in both |
| M6-K-IMPL-01 | Codex review of Kotlin | Correctness/robustness defect (unbounded restore reads) | Moderate | Reproduced (4 GiB sparse blob OOM; 32,000→1 quota quarantine; CRC-valid malformed geometry) | **Fixed** Kotlin `dc986be`, `c18d687`, `32d9c04`. | Kotlin `PersistenceTest` bounded/quota/malformed; reproducers pass on final jar at `-Xmx64m` |
| K-M6-01/02 | Python harness against Kotlin | Kotlin defects (retry during restore; multi-job work call) | Low | Reproduced in fixtures | **Fixed** Kotlin `1124711`. | `PersistenceTest.retryDuringRestoreIsAppliedAfterRevalidation`; repair_checkpoint fixture |
| M6-H-01…07, M6-P-02, F1–F10 | Harness and supplemental reviews | Test-evidence gaps and driver robustness | Low–Medium | Confirmed | **Closed**; see `implementations/interop/REVIEW_CLAUDE.md`. | Final pinned campaign and xharness 7400–7539 |

No implementation-blocking finding remains open. M6 is complete for the
tested desktop platform. Remaining before a V1 freeze: owner approval; an
independent review of the final normative revision including `cbd975a`;
durability evidence on the storage profiles to be claimed (physical power
loss is unverified); and Android qualification before claiming Android
support.
