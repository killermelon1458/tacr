# Independent audit: TACR V1 Specification, Draft 1

**Audited package:** `TACR_V1_Specification_Draft_1.zip`, SHA-256 `b1eb6448562497b4bbf70e47d525a6ad2dc9504207b1ea0110100fc7fd5065b1`. All 21 entries in `PACKAGE_SHA256SUMS.txt` verified OK. The archive held a single top-level directory, regular files only, no symlinks and no path traversal.
**Baseline:** local commit `0eb73f8`. `spec/` is unchanged since then.
**Audit date:** 2026-12-02.

---

## 0. Verdict

| Question | Answer |
|---|---|
| Can V1 report a successful reconstruction of wrong bytes (safety)? | **No defect found.** Completion requires a whole-object SHA-256 over durably stored bytes, and V1 allows at most one recovery phase, which ends in terminal failure if it does not succeed. This held under 1,500 randomized runs of the protocol as written (plus 1,500 more with A removed) with loss, duplication, reordering, crashes, CRC-colliding corruption and torn V commits (E1). It also holds analytically for every crash point (§6). |
| Is the arithmetic correct? | **Yes.** I checked chunk count, offsets, tail length, bitmap size, `Ncap`, `Lcap`, the minimum feasible C, and the tight-profile binary search. Every formula and every fixture value matches brute force that builds real frame sizes. Two admission rules can never be triggered in V1 (TACR-AUD-14). |
| Is the wire format unambiguous and canonical? | **Yes, with minor redundancy.** Each message has exactly one encoding. All 20 golden frames decode and re-encode byte-for-byte with my own codec. Three CRC-32C implementations agree with each other and with external anchors. |
| Is the specification a sufficient source of truth for independent implementations? | **Not yet.** The documents give contradictory request-selection defaults. One of them deterministically stalls exceptional recovery (TACR-AUD-01, **High**). Liveness obligations, the pending-offer lifecycle, a baseline interoperability profile and several local operations are not defined well enough (Medium findings). |
| Is the generic layer properly separated from V1? | **Yes, adequately** (§5.4). No finding would require rewriting the generic layer to add pagination, hierarchy or sub-chunk fragmentation. |
| Can V1 be made smaller? | **Yes.** The request-authorization bitmap A with its durable pre-request commit, the recovery-request flag, the start/count fields and the unreachable limits can all be removed with no safety cost (TACR-AUD-07, -13, -14). |

**Counts:** Critical 0, High 1, Medium 6, Low 9, Informational 5.

---

## 1. Method and independence

* I read all 13 documents, 6 fixtures and 2 tools in full before writing any code. The supplied tools pass (`audit/results/` has no copy of their output; reproduce with the README commands). Passing them was **not** counted as evidence.
* `audit/tools/tacr_indep.py` was written from the specification text only. It does not import or copy the supplied tools:
  * **CRC-32C** is computed MSB-first, non-reflected, with polynomial `0x1EDC6F41` applied to bit-reversed input. That is structurally different from both supplied implementations. It is anchored on external check values: `123456789` → `E3069283`, and the RFC 3720 B.4 vectors for 32×`00`, 32×`FF`, incrementing and decrementing input.
  * The **decoder** reports *every* rule a frame violates, not just the first one.
  * **Capacity** is computed by encoding every V1 frame type for a candidate N, not by reusing the spec's closed-form formulas.
* Cross-language checks:
  * C (`u64_math.c`): checked u64 arithmetic at the representation limits. It confirms that naive `(L+C-1)/C` wraps.
  * Java (`JavaCheck.java`): JDK `java.util.zip.CRC32C` reproduces every integrity fixture, including the collision pair. It also demonstrates the signed `int` pitfalls for u32 fields.
* `sim.py` is a discrete-event model of both endpoints written from my reading of STATE_MACHINE and STORAGE. It has explicit durable/volatile separation, real CRC/SHA, and switchable policies. It is **a model, not a reference implementation**: its findings show consequences of the text as I read it. Two bugs in the model were found and fixed during the audit (recorded in commit history).
* `audit/fixtures/extra-vectors.json` holds 8 new single-fault invalid vectors and 4 valid vectors (conflict, exact ordinary-manifest fit, and a two-chunk collision for multi-mismatch repair). My decoder confirms each has exactly one violation.

**Limitations:**
* No persistent adapter was built. The crash analysis is analytic (§6) plus model-level fault injection.
* No device benchmarks were run.
* Published CRC Hamming-distance tables were not re-derived.

**Severity scale.** The brief was truncated partway through its definitions, so I used this scale:

| Severity | Meaning |
|---|---|
| Critical | Silent incorrect completion, unrecoverable corruption, or fundamental protocol failure. |
| High | A stated V1 requirement fails in a reachable configuration of conforming implementations, or conforming implementations fail to interoperate. No silent corruption. |
| Medium | Material ambiguity, a liveness or performance hazard, or an unnecessary resource or complexity cost that independent implementers would hit. |
| Low | A localized gap, inconsistency or redundancy. |
| Informational | A design observation, with no defect claimed. |

---

## 2. Findings summary

| ID | Sev. | Area | Title |
|---|---|---|---|
| TACR-AUD-01 | **High** | State machine / liveness | Contradictory request-selection defaults. The STATE_MACHINE default retry requests nothing after REPAIR, after restore before the first request, and in one-at-a-time mode, so the transfer stalls until its deadline. |
| TACR-AUD-02 | Medium | Resources / recovery | Each REQUEST_RECOVERY can force a full-source SHA pass on the sender. Caching is optional even though the list is at most one frame. |
| TACR-AUD-03 | Medium | Liveness / performance | The recommended ascending pending-index selection combined with OR-coalesced re-requests collapses goodput when the retry interval is shorter than the RTT. |
| TACR-AUD-04 | Medium | Reliability | Only *necessary* liveness conditions are stated. Application obligations and what counts as "activity" for deadlines are not defined. |
| TACR-AUD-05 | Medium | Interoperability | There is no mandatory baseline capacity profile, so two conforming implementations need not share any admissible transfer. |
| TACR-AUD-06 | Medium | State machine | The pending-offer state between UNKNOWN and RECEIVING is undefined: its lifetime, deduplication, bound, and where accept gets the bytes it revalidates. |
| TACR-AUD-07 | Medium | Minimality | The request-authorization bitmap A and its durable pre-request commit add state, I/O and tests but no safety. |
| TACR-AUD-08 | Low | Completion | VERIFIED_UNCONFIRMED_EXPIRED ignores an identical MANIFEST, so endpoint knowledge diverges when it could cheaply converge. |
| TACR-AUD-09 | Low | Cleanup | The post-purge rule "not automatically accepted" contradicts auto-admission and cannot be enforced. Re-admission after purge is doomed. |
| TACR-AUD-10 | Low | Error handling | I/O failure policy is inconsistent across sender (fail), storage (fail or pause) and receiver (pause). |
| TACR-AUD-11 | Low | Persistence | The storage contract omits write isolation: a crash must not alter bytes outside the written range. This matters because arbitrary C makes chunks share sectors and pages. |
| TACR-AUD-12 | Low | Integrity | The sender's recovery-list pass reads the whole source but does not cross-check it against the manifest, so source mutation surfaces late and with the wrong diagnosis. |
| TACR-AUD-13 | Low | Minimality | The recovery-request flag is always equal to "phase ≥ WAIT_RECOVERY". |
| TACR-AUD-14 | Low | Wire / math | Redundant or dead wire fields and rules: start/count, N, `L ≤ 2^61-1` and `N ≤ 2^32-1` can never bind. |
| TACR-AUD-15 | Low | Completeness | Underspecified local operations (cancel on VERIFIED, purge of an active transfer, PREPARING inputs), no enumerated reason codes, undefined terms. |
| TACR-AUD-16 | Low | Test coverage | A conflict fixture is referenced but absent. There are multi-fault invalid vectors, the verifier does not check rejection reasons, contexts are undefined, and scenarios are prose. |
| TACR-AUD-17 | Info | Capacity | The single-message recovery manifest cuts the maximum object size about 8× at all practical B. Small budgets admit only tiny objects. |
| TACR-AUD-18 | Info | Integrity | For in-transit errors inside chunk bytes, the receiver's chunk-CRC check is mathematically redundant with the frame CRC. |
| TACR-AUD-19 | Info | Cross-language | u32 fields in Java/Kotlin `int`, array-size limits, 32-bit `off_t`/`long` offsets, CRC32C API availability. |
| TACR-AUD-20 | Info | Consistency | Fail-stop on a conflicting manifest versus reject-and-preserve on a role collision. The rationale is undocumented. |
| TACR-AUD-21 | Info | Minimality | REQUEST_MANIFEST is largely redundant with sender re-offer. |

---

## 3. Detailed findings

### TACR-AUD-01 — High — Contradictory request-selection defaults; the spec's own default stalls exceptional recovery

**Where:**
* STATE_MACHINE.md:67, retry matrix: "receiver RECEIVING/REPAIR reschedules app-selected missing subset (**default prior requested missing only; no request if none selected**)".
* STATE_MACHINE.md:55: "Request mismatches via same REQUEST_DATA process". No engine event or obligation says who selects them.
* STORAGE_AND_PERSISTENCE.md:28: "clear A for those bits too and request again". No actor is named.
* TEST_REQUIREMENTS.md:11: "Application chooses **all missing** unless otherwise stated".
* IMPLEMENTATION_GUIDE.md:31: "app chooses first subset and repeats on progress/retry".

**Defect.** "Prior requested missing" is `A ∧ ¬V`. The REPAIR transition clears A and V together for every invalidated chunk (STATE_MACHINE.md:34, 55). Immediately after REPAIR, therefore, `A ∧ ¬V = ∅` for exactly the chunks that must be re-fetched. Under the documented default, every later retry requests nothing. The sender never emits unsolicited DATA, so the receiver stays in REPAIR until its deadline expires (ABANDONED(TIMEOUT)), even with perfect communication.

The same empty set arises in three other places:
* restore after a crash between acceptance and the first request, where `A = ∅`;
* restore-time revalidation, which clears A;
* one-at-a-time selection after each chunk is validated.

**Explicit sequence** (E2, `audit/results/experiments.txt`):

```
t=1  R→S REQUEST_DATA {0,1,2}          (A={0,1,2})
     S→R DATA 0 (CRC-colliding), DATA 1, DATA 2   → V={0,1,2}
     R: VERIFY_NORMAL mismatch → WAIT_RECOVERY
t=6  R→S REQUEST_RECOVERY ; t=7 S→R RECOVERY_MANIFEST
     R: SCAN → invalidate {0}; commit REPAIR with V={1,2}, A={1,2}
t=8… every retry: selection = A∧¬V = ∅ → no frame.  Stuck in REPAIR at t=399 (run end)
```

With the app explicitly reselecting at the transition, the same run reaches CONFIRMED at t=13.

**Interoperability impact.** Two independent stacks can follow different documents (STATE_MACHINE versus TEST_REQUIREMENTS) and both claim conformance. Only one of them completes recovery. The failure appears only on the rare path, where field testing is least likely to find it.

**Proposed change:**
1. Define the default retry selection as **all currently missing indexes** (`¬V` over N bits). Apps that want one-at-a-time or a subset must supply an explicit selection.
2. Require the engine to raise a **"selection needed" event** whenever RECEIVING or REPAIR has `¬V ≠ ∅` and no pending request: on accept, on restore, on the REPAIR commit, after revalidation, and after each validation in subset mode.
3. Delete "default prior requested missing only".

These remove a family of app/engine coordination bugs. Tests needed: a REPAIR-then-retry-only test, a restore-before-first-request test, and a one-at-a-time-with-retry-only test.

### TACR-AUD-02 — Medium — REQUEST_RECOVERY can force repeated full-source hashing

**Where:**
* STATE_MACHINE.md:20 ("generation or cached ... immutable once generated. Coalesce duplicate generation requests").
* STATE_MACHINE.md:55 ("Sender need not retain recovery list before requested; regeneration must be deterministic").
* IMPLEMENTATION_GUIDE.md:39 ("Cache recovery hashes only if resource policy permits").
* RESOURCE_LIMITS.md:34 ("never automatically amplify").

**Defect.** Coalescing only covers requests that arrive while generation is running. Once the list has been handed off, a lost RECOVERY_MANIFEST plus the receiver's legitimate retry triggers another full-object read and SHA-256 pass. The same happens with each duplicate or stale REQUEST_RECOVERY. Each 32-byte request can cost L bytes of I/O and hashing. For an 8 GiB object on a low-end phone that is minutes of CPU and battery per retry.

**Evidence (E4):**
* Lossy RECOVERY_MANIFEST (70% loss): a mean of 4.2 and a maximum of 17 full-source passes per transfer without a cache, versus exactly 1 with one.
* 50 REQUEST_RECOVERY frames produced 50 full passes (50·L bytes hashed).

**Why caching is cheap.** Admission requires `40 + 32N ≤ B`, so the list is at most `B − 40` bytes: smaller than one frame the sender must already be able to produce.

**Proposed change:** "Once generated, the sender MUST retain the recovery list (in memory or durably) until terminal state. It MUST NOT regenerate it while retained. After a restart it MAY regenerate once." This removes a resource-policy branch. Test needed: duplicate and lost-response REQUEST_RECOVERY with a hash-pass counter.

### TACR-AUD-03 — Medium — Ascending selection collapses goodput under re-requests

**Where:** STATE_MACHINE.md:19 ("Select one pending index (ascending is recommended)"), WIRE_FORMAT.md:70 (OR coalescing), STATE_MACHINE.md:67 (retry re-requests).

**Defect.** When the receiver's retry interval T is shorter than the RTT, each retry re-sets pending bits for chunks that are still in flight. Under ascending selection the sender re-serves the *same lowest* indexes instead of advancing. Progress becomes about one window per RTT, and every in-flight chunk is duplicated. Nothing deadlocks: the lowest missing index always progresses. But the protocol's own retry mechanism degrades delivery.

**Evidence (E3; N=40, 1 DATA/tick, one-way delay 20 ticks):**

| T | ascending (completion tick / DATA frames) | round-robin cursor (completion tick / DATA frames) |
|---|---|---|
| 5 | 468 / 359 | 108 / 71 |
| 10 | 263 / 199 | 103 / 75 |
| 40 | 140 / 80 | 100 / 78 |
| 10% loss, T=5 (mean of 20 seeds) | 385 / 280 | 155 / 96 |

**Proposed change:**
* Recommend a **round-robin cursor**: serve the next pending index ≥ the last one served, wrapping around.
* Add guidance that the retry interval should exceed the expected RTT plus the queueing time.

This is a one-line implementation change. Tests needed: fairness and goodput with T < RTT.

### TACR-AUD-04 — Medium — Liveness assumptions are necessary-only; application obligations are undefined

**Where:** SPECIFICATION.md:9 ("... are **necessary** for eventual progress"), STATE_MACHINE.md:63–65.

**Defect.** The spec never states a *sufficient* set of conditions. The model's successful E1 runs (1,500 as written, 1,500 with A removed) needed all of the following. None of them is a normative application obligation in one place:
1. The receiver app invokes `retry` infinitely often while the transfer is active (and likewise for the sender while OFFERED and before completion).
2. The selection policy eventually covers every index in `¬V` (see AUD-01).
3. Both directions' outgoing queues are pulled fairly.
4. Each message type is eventually delivered after finitely many repetitions.
5. Deadlines are long enough relative to (1)–(4).

In addition, STATE_MACHINE.md:65 says invalid or duplicate messages "MUST NOT automatically extend deadline". Deadlines are app-owned, and the engine defines no "progress" signal, so an app cannot implement an inactivity timer conformantly.

**Proposed change:**
* Add a short normative "Liveness contract" listing (1)–(5) as application obligations.
* Define a `progress` event, emitted only when V grows, the phase advances, or a terminal state is reached, as the sole input for inactivity deadlines.

### TACR-AUD-05 — Medium — No mandatory baseline profile

**Where:** RESOURCE_LIMITS.md:17 ("Both peers must be able to accept B and store L; no automatic negotiation"), RESOURCE_LIMITS.md:32 ("No universal minimum device capacity is mandated"), TEST_REQUIREMENTS.md:45 ("Use common documented capacity profile").

**Defect.** Each implementation may choose its own finite limits. Nothing requires those limits to overlap with another implementation's, so "V1-conformant" does not imply "can exchange a transfer". Real limits differ:
* A JVM cannot hold a frame larger than about 2^31 bytes in one array.
* An embedded profile (IMPLEMENTATION_GUIDE: B=4096) has Lcap = 511,560 bytes.

The interoperability gate (TEST_REQUIREMENTS §8) depends on a profile that is not defined.

**Proposed change:** Define a mandatory **V1 baseline profile** that every conforming receiver must admit and every sender must be able to emit. For example: all `92 ≤ B ≤ 65536`, all C admissible under that B, and the derived Lcap, together with a minimum of one active transfer. Larger profiles stay optional and documented. This adds one test row and makes interoperability claims testable.

### TACR-AUD-06 — Medium — The pending-offer lifecycle is undefined

**Where:** STATE_MACHINE.md:29, 43 ("UNKNOWN + valid MANIFEST => bounded offer notification containing metadata **or a bounded reference** ... Acceptance MUST revalidate offered bytes").

**Defect.** Between notification and accept/reject there is an implicit state that is absent from the state list. Its rules are not given:
* Must the engine hold the manifest bytes? They can be several MB at large B.
* For how long, and with what bound?
* Are duplicate MANIFESTs re-notified or coalesced?
* Can `accept_offer` succeed after the engine has dropped the offer, or must it wait for a re-offer? Where do the "offered bytes" to revalidate come from?
* What happens to DATA or COMPLETE_ACK during this window? Discard is implied but not stated.

Two implementations will expose observably different APIs and resource behavior. Example: implementation X accepts immediately; implementation Y returns "offer expired" and waits up to one sender retry interval.

**Proposed change:** Add OFFER_PENDING as a *volatile, bounded, non-durable* receiver state, defined as follows:
* It holds either the exact manifest bytes or nothing.
* Duplicate offers refresh it without generating a new notification.
* Accept with no held bytes waits for the next identical MANIFEST and applies acceptance on arrival.
* It is evicted under quota.
* Every other input is discarded.

### TACR-AUD-07 — Medium (minimality) — The request-authorization bitmap A adds state but no safety

**Where:** STATE_MACHINE.md:30, 45, 49, 55; STORAGE_AND_PERSISTENCE.md:13, 19 (commit A before handing out REQUEST_DATA), :28; WIRE_FORMAT.md:66; TEST_REQUIREMENTS.md:24.

**Analysis.** In RECEIVING, an unrequested chunk that passes length and manifest-CRC checks gives exactly the same integrity assurance as a requested one. In REPAIR, the recovery SHA-256 check already rejects stale replacements. Unsolicited DATA can come only from a faulty or hostile sender, and the spec already declares those out of scope. V1 has no partial-object semantics: every chunk is eventually needed, so admitting a valid unrequested chunk wastes nothing.

**Evidence:**
* E1 was run with A-gating disabled: 1,500/1,500 runs were safe and complete, and 189 of them exercised recovery.
* E6: an unsolicited CRC-colliding chunk admitted without A is caught by the whole-SHA check and repaired, exactly as it would be if it had been solicited.

**Cost of A:**
* N bits of durable state per transfer.
* A durable commit (an fsync-class barrier) **before every REQUEST_DATA**, which doubles barriers in one-at-a-time mode.
* A-clearing inside the atomic REPAIR transaction.
* A-revalidation on restore.
* Contextual fixtures and crash-point tests.
* The AUD-01 trap, which exists only because the default retry is defined in terms of A.

**Proposed change:**
* Delete A.
* Keep "sender MUST NOT emit DATA that was not requested" as the receiver-driven rule.
* Receiver rule: accept DATA for an accepted transfer in RECEIVING if `i ∉ V` and length and CRC are valid; in REPAIR additionally require the SHA match. Keep "discard DATA for unknown or unaccepted transfers".
* If a pacing guard is still wanted, a *volatile* requested set is enough. Losing it on restart only drops delayed frames, which retry re-requests.

### TACR-AUD-08 — Low — VERIFIED_UNCONFIRMED_EXPIRED ignores an identical MANIFEST

**Where:** STATE_MACHINE.md:38, 59.

**Defect.** After the receiver's confirmation wait expires, a re-offered MANIFEST is the sender saying "I still have no COMPLETE". The receiver still holds the digest but is told to ignore it, so the sender times out to ABANDONED while the receiver holds verified bytes.

**Evidence (E5).** With COMPLETE lost until t=60: under the current rule the run ends receiver=VUE, sender=OFFERED (later ABANDONED). If VUE answers with COMPLETE, the run ends CONFIRMED/SENT_COMPLETE.

**Proposed change:** "In VERIFIED_UNCONFIRMED_EXPIRED, an identical MANIFEST MAY schedule one COMPLETE". The ACK path to CONFIRMED already exists. Add one test row.

### TACR-AUD-09 — Low — The post-purge rule cannot be enforced and contradicts auto-admission

**Where:** STATE_MACHINE.md:65 ("unknown old MANIFEST after purge is subject to fresh admission, **not automatically accepted**") versus STATE_MACHINE.md:43 ("may implement an auto-admission policy").

**Defect.** After purge the engine has, by definition, no record that the ID is old. It cannot apply a rule that differs from fresh admission.

**Explicit sequence:**
1. Receiver CONFIRMED → purge.
2. A delayed MANIFEST arrives and is auto-accepted.
3. The receiver allocates a destination and requests DATA.
4. The sender is in SENT_COMPLETE and ignores REQUEST_DATA.
5. The receiver reaches ABANDONED(TIMEOUT) for an object it already delivered.

**Proposed change:** Replace the sentence with: "After purge, an old MANIFEST is indistinguishable from a new offer; applications that auto-admit MUST keep their own admission history or tombstones for at least the maximum message delay."

### TACR-AUD-10 — Low — Inconsistent I/O-failure policy

**Where:**
* STATE_MACHINE.md:19: sender DATA pull "If read/check fails, fail locally".
* STORAGE_AND_PERSISTENCE.md:7: "fail or explicitly pause for restoration".
* STATE_MACHINE.md:51: receiver "retryable IO may pause job".

**Defect.** A transient sender read error is terminal under one rule and pausable under another.

**Proposed change:** Use one rule for both roles. A CRC or length mismatch is terminal FAILED(SOURCE_CHANGED). A retryable I/O error pauses (a local status) without changing state. A fatal I/O error is terminal.

### TACR-AUD-11 — Low — The storage contract omits write isolation

**Where:** STORAGE_AND_PERSISTENCE.md §1 and §3.3. ARCHITECTURE.md §C promises "exact bounded positional writes".

**Defect.** Arbitrary, non-aligned C means adjacent chunks share disk sectors and pages. The protocol silently assumes that a crash during a write to chunk i cannot damage the bytes of an already-committed neighbour j.
* In RECEIVING, a violation would be caught by the final SHA and repaired.
* In REPAIR, the single recovery phase is used up, so a violation causes **terminal FAILED** after a crash.

Most filesystems give this isolation through page-cache read-modify-write, but it is a storage assumption and should be written down.

**Proposed change:** Make it an explicit adapter requirement (state the assumption and require adapters to document it). Optionally allow restore-time revalidation of V in REPAIR using SHA, which is already permitted.

### TACR-AUD-12 — Low — The recovery-list generation pass does not cross-check the source

**Where:** STATE_MACHINE.md:20, 55; STORAGE_AND_PERSISTENCE.md:7.

**Defect.** Producing the SHA list requires reading the entire source. Computing the whole-object SHA-256 and the per-chunk CRCs in the same pass costs almost nothing, and comparing them with the manifest would detect source mutation at the sender, giving FAILED(SOURCE_CHANGED). Today, a CRC-preserving mutation is diagnosed only at the receiver, after a full recovery round, as FAILED(INTEGRITY_INCONSISTENCY).

**Proposed change:** Recommend this cross-check (or make it a SHOULD).

### TACR-AUD-13 — Low (minimality) — The recovery-request flag is redundant

STORAGE_AND_PERSISTENCE.md:19 requires the flag and the WAIT_RECOVERY phase to be committed together, before the handoff. The flag is therefore always equal to "phase ≥ WAIT_RECOVERY", and RECOVERY_MANIFEST is accepted only in WAIT_RECOVERY.

**Proposed change:** Delete the flag. The phase alone authorizes acceptance. This removes one persisted field, one restore check and one test dimension.

### TACR-AUD-14 — Low — Redundant fields and unreachable rules

**Redundant fields:**
* MANIFEST `start`/`count` and RECOVERY_MANIFEST `start`/`count` must be 0/N in V1 (WIRE_FORMAT.md:54–58, 78).
* The MANIFEST `N` field is derivable from L and C, and also from the payload length.

That gives three to four redundant equalities, and each one needs its own rejection test. FUTURE_EXTENSIONS already requires a new version for new semantics, so reserving these fields buys nothing.

**Unreachable rules.** The maximum admissible L in V1 is `(2^32−37)·134,217,726 = 576,460,738,747,433,034` (about 512 PiB). That is less than `2^61−1`. Ncap is at most 2^27. So "L ≤ 2^61−1" and "N ≤ 2^32−1" (RESOURCE_LIMITS.md:13–14) can never bind, and the `oversize_object` fixture cannot be single-fault.

**Proposed change:**
* Either drop start/count/N (wire version 1 is still provisional) or keep them and state explicitly that they are redundant consistency checks.
* Mark the two limits as defensive checks only.

### TACR-AUD-15 — Low — Underspecified local operations and terminology

The following are not defined:
* `cancel` on VERIFIED. "Acts similarly" (STATE_MACHINE.md:65) suggests VERIFIED_UNCONFIRMED_EXPIRED with a different reason, but the text does not say so.
* Whether `purge` is allowed on an active, non-terminal transfer.
* Sender behavior for inputs in PREPARING, for example an app-solicited REQUEST_MANIFEST that races preparation.
* Terminal reason codes. Only INTEGRITY_INCONSISTENCY, MANIFEST_CONFLICT and TIMEOUT are named; the recovery-list conflict, source change, I/O and cancellation reasons are not.
* A glossary for *context, handoff, tombstone, terminal record, sealed, bounded reference*.

**Proposed change:** Add a §0 glossary, a reason-code enumeration (a local API, not wire), and full precondition rows for cancel, expire and purge.

### TACR-AUD-16 — Low — Fixture, generator and verifier gaps

1. TEST_REQUIREMENTS.md:10 says to reject "without mutation **except explicit conflict case**", but `invalid-messages.json` contains no conflict case. One is added in `audit/fixtures/extra-vectors.json`.
2. Some invalid vectors violate several rules at once:
   * `wrong_N` violates 4 rules (N, count, payload length, recovery budget);
   * `oversize_object` violates 2 (L and N);
   * `truncated` and `extra` violate 2 each (length and CRC).

   The supplied verifier accepts *any* exception, so a decoder that misses the targeted rule still passes.
3. The 13 contextual vectors and 9 scenarios are not executed. The context labels (`sender_offered`, `receiver_requested_0`, …) and reject stages (`envelope`, `manifest`, `payload`, `context`) are never defined. Scenarios are English prose, so each harness will interpret them differently.
4. Single-fault cases are missing:
   * RECOVERY_MANIFEST with start ≠ 0;
   * DATA payload shorter than 4 bytes, and a zero-length chunk;
   * COMPLETE or ACK with 31 or 33 bytes;
   * an empty REQUEST_DATA payload when N > 0;
   * an *ordinary*-manifest-only budget violation (possible only for 92 ≤ B ≤ 95);
   * multi-mismatch repair data.

   All of these are added in `extra-vectors.json`.
5. The generator and verifier share the frame-size model and the closed-form `Ncap`. A mistake in the model would pass both. My independent brute force found no such mistake, but the package itself provides no independent check.

**Proposed change:**
* Add `expected_violation` per vector and make vectors single-fault.
* Define the context and stage vocabularies.
* Convert scenarios to a small machine-readable step grammar.

### TACR-AUD-17 — Informational — Capacity cost of the single-message recovery manifest

The recovery manifest (40+32N) is the binding constraint for every B ≥ 100. The ordinary manifest binds only for 92 ≤ B ≤ 95. The rare recovery path therefore reduces the maximum object size by about 8× compared with a design where only the ordinary manifest must fit:

| B (C=B−36) | Ncap | Lcap | Lcap if only the ordinary manifest had to fit |
|---|---|---|---|
| 244 | 6 | 1,248 B | 7,904 B |
| 1,472 | 44 | 63,184 B | 495,420 B |
| 4,096 | 126 | 511,560 B | 4.06 MB |
| 65,536 | 2,046 | 134 MB | 1.07 GB |
| 1 MiB | 32,766 | 34.4 GB | 275 GB |

This is not a defect. External framing remains available, and pagination is deliberately deferred. But the rationale (DESIGN_RATIONALE "Why arbitrary sizes") should state the trade-off and the small-budget numbers explicitly, so application designers are not surprised.

### TACR-AUD-18 — Informational — Chunk CRC versus frame CRC

CRC-32C is affine, and the chunk bytes are the final bytes covered by the frame CRC. An in-transit error confined to chunk bytes therefore escapes the frame CRC **if and only if** it escapes the chunk CRC. This was verified in 3,000/3,000 trials (`crc_redundancy.py`), including 1,000 chunk-CRC-colliding errors that all also passed the *un-recomputed* frame CRC.

Consequences:
* The receiver's chunk-CRC check adds detection only for errors introduced *before* framing: sender storage, memory or read path.
* TEST_REQUIREMENTS §5's instruction to "recompute valid frame CRC" is unnecessary for modeling transit collisions.
* The spec's "no independence claim" is accurate. This finding just makes it precise.

### TACR-AUD-19 — Informational — Cross-language notes

The spec's "check before conversion" rule is correct and sufficient, but implementers will benefit from these concrete notes:
* **Java/Kotlin:** C, B and P must be read as unsigned (`Integer.toUnsignedLong`). With naive `int`, `C=0x80000000` passes a signed `C ≤ B−36` check, and the legal `C=2^32−37` fails `C ≥ 1` (demonstrated in `java_check.txt`).
* **Array limits:** about 2^31 elements on the JVM, and `size_t` on 32-bit C. Both force a declared local cap on B.
* **CRC32C availability:** `java.util.zip.CRC32C` is Java 9+; availability on older Android API levels should be checked. A portable table implementation is about 15 lines.
* **File offsets:** 32-bit `off_t` or `long` (`fseek` on Windows) must not be used for offsets.

### TACR-AUD-20 — Informational — Two collision policies

A valid conflicting MANIFEST under an active key is fail-stop and kills the transfer (STATE_MACHINE.md:59). A role or direction collision is reject-and-preserve (SPECIFICATION.md:23). Both are safe. Fail-stop gives faster diagnosis, but it lets any party that can inject one valid frame terminate an active transfer. That is acceptable under the stated no-authentication model. The rationale should be stated.

### TACR-AUD-21 — Informational (minimality option) — REQUEST_MANIFEST

An accepted receiver always holds its manifest durably, and sender re-offer already recovers a lost offer. REQUEST_MANIFEST only shortens latency for an app that knows the ID out of band. Removing it would drop one type, the bounded-solicitation bookkeeping and its tests. Keep it only if that use case matters.

**Considered and not recommended:**
* *Removing COMPLETE_ACK.* Completion acknowledgment is a stated objective.
* *Removing the frame CRC on DATA.* It protects the header and index, and its uniformity is valuable.
* *Removing per-chunk CRCs.* They are a stated objective, and they detect sender-side errors (AUD-18).

---

## 4. Requirement-area results (what was verified correct)

1. **Normative consistency.** The contradictions found are listed in AUD-01, -09 and -10. The undefined state is in AUD-06, the undefined terms in AUD-15, and the unenforceable rule in AUD-09. Otherwise the seven normative documents agree. I found no MUST pair that cannot be satisfied simultaneously apart from AUD-09.
2. **Mathematics.** All of the following are correct:
   * `N = L//C + (L%C≠0)`, offsets, tail length, and the bitmap byte count.
   * Exhaustive partition check for L < 300, C < 40: contiguous, no gaps or overlap.
   * All 11 layouts, including u64 extremes, checked in Python and in C.
   * `Ncap`/`Lcap` against brute force for B in [92, 3000).
   * Minimum feasible C, and the tight-profile binary search against linear search. Feasibility is monotone as claimed.
   * All 17 capacities and 14 admissions.
   * Every required V1 frame fits B under the admission rules: MANIFEST 92+4N, RECOVERY 40+32N, DATA 36+C, REQUEST_DATA 32+⌈N/8⌉, COMPLETE/ACK 64, empty controls 32.
   * There is no circular dependency: given (L, C, B) the check is direct.
3. **Wire format.**
   * One canonical encoding per message.
   * Big-endian fields and LSB-first bitmap (the `09 01` example is correct).
   * Unused bits, reserved fields, version and type are rejected.
   * Length equality is checked; trailing bytes are rejected; the frame CRC covers `[0, 28+P)`.
   * All 20 golden frames were decoded and re-encoded byte-for-byte, and all 33 invalid frames were rejected, by my own codec.
4. **State machine.** The message × state matrix is complete except for the pending-offer (AUD-06) and PREPARING (AUD-15) rows. Duplicate, reordered and delayed inputs are idempotent in every specified cell: DATA never overwrites V, identical manifests and lists are no-ops, ACK and COMPLETE are idempotent. No deadlock was found other than AUD-01.
5. **Liveness.** It holds under the conditions in AUD-04 (E1: 1,500/1,500 runs as written and 1,500/1,500 with A removed completed after the fault window). Transport changes carry no state, since context is opaque and B is fixed.
6. **Integrity and recovery.**
   * CRC-32C parameters and anchors are correct.
   * The collision fixture is genuine (differs in 5 of 9 bytes, same CRC, different SHA), confirmed by three implementations.
   * Recovery is bounded to one phase.
   * "All chunk SHAs match but the whole SHA fails" → terminal.
   * A stale collision replacement is rejected by SHA.
   * No path to success skips the final SHA.
7. **Persistence.** See §6. The ordering rules are sufficient, except for the write-isolation assumption (AUD-11).
8. **Completion.** There are no contradictory terminal *claims*. CONFIRMED implies SENT_COMPLETE, which implies receiver verified; this was asserted in every simulated run. The knowledge gaps are acknowledged in the spec, and AUD-08 removes one of them needlessly present.
9. **Resources.**
   * Decoder pre-allocation checks are adequately specified.
   * Pending work is a bitmap plus flags.
   * Amplification: REQUEST_RECOVERY is AUD-02. REQUEST_DATA amplification (one bit yields one frame of size B) is inherent and app-trusted.
   * Bitmap request overhead is at most about 1/256 of a chunk.
10. **Minimality.** See AUD-07, -13, -14 and -21.
11. **Cross-language.** See AUD-19. No language or OS is favored. Only a standard SHA-256 and a small CRC-32C are needed.
12. **Tests.** See AUD-16.

## 5. Architecture separation (§ARCHITECTURE)

The required separation holds:
* Generic math carries no V1 caps; the fixtures include layouts with N > 2^32 and L = 2^64−1.
* Integrity primitives and verification against caller-supplied values are message-agnostic.
* A, phases, budget and recovery gating are confined to the V1 layer.
* The future-extension seams are sound: pagination uses manifest assembly over the same layout; hierarchy uses bounded byte-range views; push mode needs no request dependency in reconstruction.

One caution: progress granularity is per chunk, with an atomic V bit per chunk. Sub-chunk fragmentation would need a range-progress primitive *beside* V, not a rewrite. FUTURE_EXTENSIONS acknowledges this. No finding requires a change to the generic layer.

## 6. Crash-point analysis (analytic, under the spec's ordering rules)

| Crash point | State after restore | Outcome |
|---|---|---|
| Sender before manifest commit | none or PREPARING | Re-prepare. No offer was visible. ✓ |
| Sender after offer, pending DATA lost | OFFERED | Receiver retry re-requests. ✓ |
| Receiver before accept commit | UNKNOWN | Next re-offer. ✓ |
| Receiver after accept, before first request | RECEIVING, A=∅ | **The default retry requests nothing (AUD-01).** |
| After the A commit, before REQUEST_DATA handoff | A set | Retry regenerates the request. ✓ |
| During a chunk write, or between durable bytes and the V commit | V clear | Re-request and overwrite. ✓ Torn neighbour: AUD-11. |
| During VERIFY_NORMAL | RECEIVING, all V | Re-hash. ✓ |
| After WAIT_RECOVERY commit, before REQUEST_RECOVERY | WAIT_RECOVERY | Retry resends. ✓ |
| During SCAN, before the REPAIR commit | SCAN_RECOVERY (list durable) | Rescan. ✓ |
| After the REPAIR commit, before the request | REPAIR | **Requires explicit app reselection (AUD-01).** |
| During a replacement write | REPAIR, V clear | Re-request with both checks. ✓ |
| During VERIFY_REPAIR | REPAIR, all V | Re-hash. It does not fall back to normal phase. ✓ |
| After the VERIFIED commit, before COMPLETE | VERIFIED | Retry or re-offer sends COMPLETE. ✓ |
| Sender after receiving COMPLETE, before the SENT_COMPLETE commit | OFFERED | Duplicate COMPLETE completes it. ✓ |
| Sender after the SENT_COMPLETE commit, before ACK or source release | SENT_COMPLETE | ACK needs no source; release is idempotent. ✓ |
| Receiver after ACK arrives, before the CONFIRMED commit | VERIFIED | Retry COMPLETE gets another ACK. ✓ |
| During purge or cleanup | terminal record persisted before deletion (STORAGE:22) | ✓ Recognition after purge: AUD-09. |

## 7. Consolidated proposed specification changes (for the author; the baseline is unmodified)

1. **STATE_MACHINE §2.1 and §3:**
   * The default selection becomes *all currently missing*.
   * Add an engine "selection needed" event on accept, restore, the REPAIR commit, revalidation and subset progress.
   * Delete "default prior requested missing only". (AUD-01)
2. **STATE_MACHINE §1 REQUEST_RECOVERY:** the sender MUST retain the generated list (at most B−40 bytes) until terminal state. It SHOULD cross-check the whole SHA and the CRCs during generation. (AUD-02, -12)
3. **STATE_MACHINE §1 pull:** recommend a round-robin cursor instead of ascending order. Add retry-interval guidance. (AUD-03)
4. **SPECIFICATION §1:**
   * Add a normative liveness contract.
   * Define a `progress` event as the only valid input to inactivity timers. (AUD-04)
5. **RESOURCE_LIMITS:** add a mandatory V1 baseline profile. Mark the 2^61/2^32 checks as defensive only. (AUD-05, -14)
6. **STATE_MACHINE §2:** define OFFER_PENDING (volatile, bounded, coalescing). (AUD-06)
7. **Remove A, and the recovery-request flag,** from STATE_MACHINE, STORAGE and the tests. Keep the sender-side "no unrequested DATA" rule. (AUD-07, -13)
8. **VERIFIED_UNCONFIRMED_EXPIRED:** MAY answer an identical MANIFEST with COMPLETE. (AUD-08)
9. **Purge text:** replace with the enforceable wording in AUD-09.
10. **I/O policy:** use one I/O failure policy and a reason-code enumeration. Add the glossary and the operation preconditions. (AUD-10, -15)
11. **STORAGE §1:** add the write-isolation assumption. (AUD-11)
12. **Fixtures:** single-fault vectors with `expected_violation`, defined contexts and stages, machine-readable scenarios, and the vectors from `audit/fixtures/extra-vectors.json`. (AUD-16)
13. **DESIGN_RATIONALE:** document the recovery-manifest capacity trade-off and the chunk-CRC/frame-CRC relationship. (AUD-17, -18)

## 8. Reproduction

Run from the repository root:

```sh
python3 -I audit/tools/check_fixtures.py spec/tacr-v1-draft1        # 119 PASS, 0 FAIL + NOTE lines
gcc -O2 -o audit/tools/bin/u64_math audit/tools/u64_math.c           # then see results/u64_math.txt inputs
javac -d audit/tools/bin audit/tools/JavaCheck.java && java -cp audit/tools/bin JavaCheck
python3 -I audit/tools/experiments.py                                 # E1–E6 (~6 s)
python3 -I audit/tools/crc_redundancy.py
python3 -I audit/tools/make_extra_fixtures.py audit/fixtures/extra-vectors.json
```

Outputs are recorded in `audit/results/`. The simulation is deterministic per seed.
