# REVIEW_RESPONSE — D2-REVIEW-01

- **Request:** D2-REVIEW-01 (REVIEW_REQUEST.md, author Codex)
- **Reviewer:** Claude (independent reviewer)
- **Reviewed revision:** `5a9c75eee00c444e9353be23acff4f86a0f839e6` (branch `spec/v1-draft2`), baseline `798a369fd203060de32c22303a936020a930b6ca`
- **Snapshot method:** `git archive 5a9c75e` into `~/.local/state/tacr/reviewer/snapshots/5a9c75e/`. The canonical working tree was not touched. `PACKAGE_SHA256SUMS.txt` verified (26 files, all OK).
- **Reviewer evidence:** `~/.local/state/tacr/reviewer/` (local git). Tools are in `tools/`, outputs in `results/` and regression fixtures in `fixtures/d2r_regression_fixtures.json`.
- **Date:** 2026-12-02

## 1. Verdict

| Question | Assessment |
|---|---|
| Correctness of the reviewed specification | **No Critical or High findings.** Wire bytes, tag preimages and capacity arithmetic were verified independently. Each of the three original High defects (TACR-001, -002, -003) is corrected, and I confirmed each correction with byte-level counterexamples. The A-less receiver, default all-missing retry, recovery caching and checkpoint ordering held under 2,000 randomized fault runs of my own model, with zero safety violations. |
| Readiness for independent implementation | **Ready after limited specified corrections.** Two Medium findings need fixing. D2R-01 (storage write-isolation contract) needs a normative clarification. D2R-02 restores qualification text that was deleted without a recorded decision. Five Low findings are text-only clarifications. None of these changes wire bytes or fixtures, except optional added negative fixtures. |
| Readiness for specification freeze | **Not ready.** That is expected at this stage, and freeze is out of scope for this request. No engine has executed the 11 lifecycle traces, there are no persistent-adapter crash tests, and no two independent engines have interoperated. |

When the corrections land, I will run a focused review of the changed text against the new commit before extending this verdict to it.

## 2. Verification performed

The categories below are kept separate on purpose. None of this is implementation evidence.

| # | Check | Method | Result |
|---|---|---|---|
| V1 | Candidate's bundled checks | `generate_vectors.py --check`, `verify_vectors.py`, `check_regressions.py`, Java `CheckCrypto`, `package.py`, run in the snapshot | All pass (re-run). The candidate's own counts were reproduced. |
| V2 | Independent CRC-32C | Two structurally different implementations (MSB-first non-reflected on bit-reversed input; reflected table) checked against the RFC 3720 B.4 anchors and `123456789` | Agree on all anchors |
| V3 | Independent codec rebuild | `tools/tacrlib.py` + `tools/verify_candidate_fixtures.py`. All **30** positive frames were rebuilt from the `sources` object bytes, and the MANIFEST, RECOVERY and COMPLETE preimages were recomputed | **30/30 byte-identical**. All preimages match `prefix‖H‖…` as defined in Wire §2.1. |
| V4 | Independent negative classification | My decoder reports every violated predicate for each of the **48** negatives | 48/48 rejected with the named predicate. Two cases are inherently multi-predicate (see D2R-09d). |
| V5 | Chunk-math fixtures | 11 layouts (including the u64 extremes), 18 capacities and 16 admissions, recomputed | All agree |
| V6 | Capacity brute force | `tools/capacity_check.py`: size functions checked against real encodings, then max-N by frame scan for every B in [60, 6000], compared with `Ncap=min((B-112)//4,(B-64)//32)` | No mismatches. B≥112 holds for empty transfers and B=116 for one chunk. The ordinary manifest dominates exactly when N≤1. REQUEST_DATA and completion frames are implied. The stated examples hold: 2046 / 134,013,000; 32,766 / 34,356,461,640; 134,217,725 / 576,460,734,452,465,775. Both "unreachable" limits are confirmed. The tight-profile binary search matches a linear scan. Under the baseline, 1 MiB needs C≥513 at B=65536. |
| V7 | CRC-preserving corruption | `tools/crc_counterexamples.py`. Masks come from a GF(2) null space confined to the named field, and the trailer is unchanged | X1a/X1b: the ID-corrupted COMPLETE/ACK is accepted by Draft 1 and **rejected** by the 5a9c75e tag. X2: the corrupted recovery list is rejected. X3: a CRC-list corruption in the manifest stalls Draft 1 permanently and is rejected by M. X4: a corrupted duplicate MANIFEST makes Draft 1 report a false conflict and is rejected by M. X5: type-swap and moved-ID frames are rejected. X7: 2000/2000 trials confirm the "both or neither" CRC claim in Wire §2. |
| V8 | Derived-N overflow | Python wrap emulation + `tools/wrap_probe.c` (gcc, uint64_t) | A 112-byte MANIFEST with L=2^62, C=1, P=80 is accepted by a wrapping validator and rejected by the overflow-free order (D2R-04) |
| V9 | Scheduler fairness | `tools/sched_modelcheck.py`: exhaustive worst-case wait, N≤5, against an adversarial legal request stream | Cursor: wait ≤ N pulls. Ascending order: starves. **Strict control priority starves DATA even with the cursor.** Alternation: ≤ 2N. |
| V10 | Receiver/sender fault model | `tools/d2_receiver_model.py`, 2,000 seeds per configuration (loss, duplication, reordering, delays up to 60 ticks, CRC-colliding chunk substitution, crashes of both sides at every durable step, and unsolicited DATA from a nonconforming sender) | Proposed design: 2000/2000 safe and complete. No empty request occurred, and there was at most 1 recovery-list pass per incarnation. Stale collisions in REPAIR were rejected 244 times, and 1,421 unsolicited chunks were accepted safely. Negative control (REPAIR committed before V is cleared): 64 terminal FAILED. Torn-neighbor writes: 46 FAILED without restore revalidation and 0 with it. |
| V11 | Lifecycle traces | Manual walk of all 11 traces against the normative text | Consistent with the text. The traces were **not executed**; no engine exists. |
| V12 | Register completeness | `decisions/FINDING_RESOLUTIONS.md` | All 37 original IDs (16 Codex, 21 Claude) have a justified disposition. I disagree with none. D2R-01 refines the AUD-11/TACR-006 correction. |
| V13 | Regression sweep | Diff against 798a369, and a grep for Draft 1 residue (A, authorization, start/count, 92/40+32N, the recovery flag) | Found D2R-02, D2R-03 and D2R-07. Other residue is limited to informative FUTURE_EXTENSIONS. |

**Limitations.** My model (V10) is a simplified single-transfer abstraction. It omits contexts, the pending-offer API, expiry, purge and quotas. It shows consequences of the design as I read it; it is not an implementation. No physical durability, device performance or cross-language interoperability is claimed. I did not audit the candidate generator and verifier source line by line; I treated them as non-independent and replaced them with V2–V6. The informative documents were checked only for consistency with the normative text.

## 3. Findings

Format: ID · severity · confidence · section · description · violated/ambiguous requirement · counterexample · consequence · correction · regression test · blocks implementation?

### D2R-01 · Medium · High confidence · Confirmed ambiguity — The write-isolation contract does not recognize restore revalidation and has an over-broad fail-safe

- **Section:** STORAGE_AND_PERSISTENCE §1 (lines 13–23) and §4 (lines 89–91); ARCHITECTURE §C.
- **Description:** The candidate text says an interrupted write must leave other ranges intact, or "the adapter must recover them or identify the entire set of potentially affected ranges before use". Otherwise it must "provide a recoverable isolation mechanism or fail the transfer safely". With arbitrary unaligned C, adjacent chunks share sectors or pages. Ordinary file and flash adapters generally cannot prove isolation under power loss. After a crash they also do not know which write was in flight, unless they persist a write intent before every chunk write. §4 calls revalidation "optional" and does not say whether full revalidation of the V-set chunks counts as "identifying" the affected ranges.
- **Ambiguous requirement:** what a non-isolating adapter MUST do after an unclean restart.
- **Divergent readings:** (a) add a durable write-intent barrier before each chunk write, which doubles barriers and restores the cost that removing A saved; (b) fail every transfer after any unclean restart; (c) revalidate; (d) do nothing and claim conformance.
- **Counterexample (model):** `results/d2_receiver_model.txt`, "torn neighbour writes". There were 243 torn-neighbor events across 2,000 runs. Without revalidation, 46 runs ended FAILED, all from VERIFY_REPAIR, and more runs consumed their only recovery phase (941 vs 882). With restore revalidation, 2000/2000 completed. Safety held in every run. The candidate trace `interrupted_neighbor_write_in_repair` assumes an adapter that already knows `affected`.
- **Consequence:** there is no false success. The costs are terminal liveness loss in REPAIR, wasted recovery in RECEIVING, and conformance claims that cannot be compared across adapters.
- **Correction:** state that a non-isolating adapter, after an unclean restart and before accepting input, MUST do one of the following:
  - (i) identify the affected ranges from a durable write-intent record; or
  - (ii) revalidate every V-set chunk under the governing check: list SHA (and CRC) in SCAN_RECOVERY, REPAIR and VERIFY_REPAIR, and CRC in RECEIVING and WAIT_RECOVERY. Failures are cleared in the restore checkpoint.

  To stay proportionate, require (i) or (ii) for the recovery phases and make it SHOULD for RECEIVING and WAIT_RECOVERY, where the final SHA and the recovery phase already catch damage. Narrow "fail the transfer safely" to adapters that cannot read back committed ranges. Note that (ii) costs O(L) per unclean restart and needs no extra barrier.
- **Regression test:** use an adapter with no write-intent record. Tear a neighbor during a REPAIR write. Restore revalidation must clear the neighbor, the next request must include it, and the transfer must verify. Repeat in RECEIVING to show the transfer does not fail.
- **Blocks independent implementation:** **Yes** for persistent-adapter conformance; codec and state-machine work can start.

### D2R-02 · Medium · High confidence · Confirmed regression — Normative qualification preamble deleted

- **Section:** TEST_REQUIREMENTS, opening (798a369 `TEST_REQUIREMENTS.md:3` was replaced by "## 1. Fixture interpretation").
- **Description:** These obligations no longer appear anywhere in the package:
  - implementations MUST pass the applicable cases with a deterministic in-memory simulator **and** a persistent adapter;
  - **at least two independently implemented languages for wire freeze**;
  - tests MUST demonstrate no unverified success, no DATA emission without a request, no silent state loss and bounded resources;
  - record implementation and fixture versions, seed, platform, storage guarantees and quotas;
  - a constrained implementation may reject fixtures outside its declared capacity.

  §9 says only "independent interoperability passes". The removal is not recorded in CHANGELOG, the decision record or the register.
- **Violated requirement:** AGENTS.md §3 requires owner direction before weakening a reliability guarantee. AGENTS.md §9 says freeze requires independent implementation evidence.
- **Consequence:** implementers lose the stated conformance bar. The constrained-profile fixture exemption also disappears, which contradicts RESOURCE_LIMITS "Capability profiles".
- **Correction:** restore the paragraph with Draft 2 wording. Replace "no unauthorized DATA acceptance or emission" with "no DATA emission without a valid request; no DATA acceptance before admission". If the deletion was intended, record it as a decision and give the owner a rationale.
- **Regression test:** a document check that §9 and the preamble name the two-language and persistent-adapter gates.
- **Blocks independent implementation:** no protocol impact, but include it in the limited corrections, because implementers need the conformance bar before they start.

### D2R-03 · Low · High confidence · Confirmed regression — README authority paragraph removed

- **Section:** README (compare with 798a369 README:29–32).
- **Description:** The candidate README lists the normative documents but has lost several rules:
  - each normative document controls its own subject;
  - a contradiction is a specification defect, not a free choice;
  - fixtures illustrate and do not supersede the normative text;
  - RFC 2119/8174 keyword semantics apply; REFERENCES cites the RFCs but nothing applies them;
  - "implement natively, not as a wrapper around the generator; do not implement deferred features".
- **Consequence:** two implementations that meet a fixture/text conflict have no rule for resolving it. TEST_REQUIREMENTS §1 ("Do not change expected bytes to fit an implementation") reads as if fixtures were authoritative.
- **Correction:** restore the paragraph.
- **Regression test:** document check.
- **Blocks:** No; fix in the same pass.

### D2R-04 · Low · Confirmed (V8) — Derived-N validation order permits u64 wrap; the L bound is called "redundant"

- **Section:** WIRE_FORMAT §4 step 3 ("derive N and check the ordinary and recovery capacities and exact body length"); RESOURCE_LIMITS V1 capacity, bullet 2 ("this check is redundant after valid V1 capacity arithmetic").
- **Counterexample:** `fixtures/d2r_regression_fixtures.json` case `X6`. The frame is 112 bytes with a valid tag, L=2^62, C=1, B=4096 and P=80. Deriving N=2^62 and then checking `P==80+4N`, `112+4N≤B` and `64+32N≤B` in wrapping u64 accepts the frame: 4N and 32N both wrap to 0. The candidate's text order, combined with the "redundant" wording, invites exactly that implementation. The Wire §1 "checked" rule technically forbids it, which is why this is Low.
- **Consequence:** an offer with absurd L and N and an empty CRC list reaches admission. A quota normally stops it, but downstream bitmap and range arithmetic sees N=2^62.
- **Correction:** specify an overflow-free order:
  1. Require `P≥80` and `(P−80) mod 4 = 0`, and set `n=(P−80)/4`, which is at most 2^30.
  2. Require `C≥1`.
  3. Require `L//C + (L%C≠0) = n`, with no multiplication of an untrusted N.
  4. Run the capacity checks on n.

  Keep `L ≤ 2^61−1` as a required check, and say it is redundant **only** under non-wrapping arithmetic.
- **Regression test:** add `X6` as a named negative (`manifest_length`) and a variant with L=2^61 to exercise the SHA bound.
- **Blocks:** No.

### D2R-05 · Low · High confidence — The "serviceable capacity" predicate for admission and paused restore is undefined

- **Section:** RESOURCE_LIMITS lines 155–157 ("must support B…") and 205–212 ("incompatible active record"); WIRE §1 and §4.
- **Description:** It is unclear whether a record is serviceable when `local cap ≥ B` or when `local cap ≥` the largest frame the layout can produce, `max(112+4N, 64+32N, 36+C)`. All valid frames are at most that maximum, which can be well below B.
- **Example:** the `manifest` fixture has B=192, but its largest frame is 160. With a local cap of 170, one implementation admits and runs the transfer while another refuses it or reports it paused. The trace `capacity_pause_and_resume` uses cap 159, below both thresholds, so it does not decide the question.
- **Consequence:** different admission and restore outcomes on the same offer. Within the general-purpose baseline (B ≤ 65536 always supported) there is no divergence; it affects constrained profiles and profiles above the baseline.
- **Correction:** define the predicate once and reference it from admission, restore and the baseline profile. I recommend `local cap ≥ B`: B is the declared contract, and the rule is simpler to test.
- **Regression test:** an offer with B=192 under a cap of 170 has a single defined outcome on admission and on restore.
- **Blocks:** No.

### D2R-06 · Low · Medium confidence (design analysis) — Cross-context completion relies on an ID-uniqueness scope the text leaves open

- **Section:** SPECIFICATION §3; WIRE §2.1, last paragraph.
- **Description:** The tags bind the ID, the type and the full ordinary manifest, but not the local context, by design. If two contexts on one endpoint hold transfers with equal (ID, manifest), they have identical M and therefore byte-identical MANIFEST, COMPLETE and ACK frames. A frame misrouted between them is valid at the wrong key, and the TACR-001 consequence returns: the sender records SENT_COMPLETE and may release the source. Misrouting is an application fault or a corruption of application-layer routing that TACR cannot see.

  The current text makes equal IDs across contexts reachable, not merely improbable. It forbids reuse only "within its context", and it allows deterministic IDs with "equivalent uniqueness". A content-derived ID is the natural deterministic choice, and sending one object to two receivers then yields equal (ID, M). With random 128-bit IDs the probability is negligible.
- **Correction:** do **not** add context to the wire. Make one of two changes:
  - (a) "IDs MUST be unique across every context of the local endpoint; content-derived IDs do not satisfy this"; or
  - (b) state the residual explicitly: misrouting between contexts with equal (ID, M) is undetected and is an application routing obligation.

  (a) is preferable.
- **Regression test:** none at wire level; a document check only.
- **Blocks:** No.

### D2R-07 · Low · Confirmed — Stale Draft 1 terms in TEST_REQUIREMENTS §3

- **Description:** The list "N mismatch, start/count mismatch" names fields that no longer exist.
- **Correction:** replace it with "payload length inconsistent with N derived from L and C (missing or extra CRC entries)".
- **Regression test:** this is already covered by `missing_crc`, `extra_crc` and `draft1_empty_shape`.
- **Blocks:** No.

### D2R-08 · Informational · Optional improvement — Allow ordered invalidation as the REPAIR checkpoint

- **Section:** STORAGE §3 item 3 ("Scan results become visible only when recovery phase and invalidations publish together"); STATE_MACHINE §3 recovery ("Leave any already invalidated bits clear").
- **Observation:** the scan already skips cleared bits, and no destination writes occur in SCAN_RECOVERY. That makes the following sequence restore the same invariant without a multi-record transaction over an N-bit V:
  1. Clear the mismatched V bits, in any number of batches.
  2. Commit REPAIR.
  3. If a crash leaves the record in SCAN_RECOVERY, resume the scan on restore.

  The reverse order is unsafe. Model evidence (V10): the ordered sequence completed 2000/2000; committing REPAIR first produced 64 terminal FAILED.
- **Recommendation:** name this as a conforming "equivalent replay" and explicitly forbid committing REPAIR before invalidation is durable.
- **Blocks:** No.

### D2R-09 · Informational · Test-suite gaps (directed fixtures)

- (a) **Control-vs-DATA fairness.** STATE_MACHINE §1 requires that both classes "receive service". V9 shows that strict control priority starves DATA even with the cursor whenever sender `retry` or REQUEST_MANIFEST is raised before every pull. That is plausible when an application retries on a timer over a slow link. Add a trace: DATA pending, the reoffer re-raised before each pull, and DATA handed off within a documented bound.
- (b) **Transit-only ID corruption.** Add X1a/X1b: CRC-preserving ID corruption of COMPLETE and ACK with the trailer unchanged. These are the purest TACR-001 regressions.
- (c) **Derived-N wrap.** Covered by D2R-04 (X6).
- (d) **Inherently multi-predicate negatives.** `over_retained_budget_data` (a DATA frame larger than B always has a wrong length too) and `ordinary_budget_one_short` (identical to "frame exceeds its own B") cannot be single-fault. Label them as rejection-stage tests, meaning reject before shape parsing and allocation, so that verifiers do not demand a unique predicate.
- (e) **Capacity predicate.** Add a trace with a cap between 160 and 191 (D2R-05).

### D2R-10 · Low (nit) · Confirmed — MUST/MAY conflict for duplicate offers on confirmed records

- **Description:** STATE_MACHINE §3 line 127 says that on any retained verified record, an identical MANIFEST *schedules* one COMPLETE. Lines 135–136 say expired and confirmed records *may* answer.
- **Correction:** pick one. I suggest MUST for VERIFIED and VERIFIED_UNCONFIRMED_EXPIRED, and MAY for CONFIRMED.
- **Interoperability:** the effect is harmless.
- **Blocks:** No.

## 4. Independent assessment of the corrections (D2-DESIGN-01 topics, as committed in 5a9c75e)

| Topic | Assessment |
|---|---|
| Transfer-bound completion | **Sound.** The COMPLETE and ACK tags both bind (ID via H, type, M); M covers L, C, B, the digest and the CRC list, and the type octet separates COMPLETE from ACK. Message size is unchanged. X1/X5 confirm the fix. The text does not claim authentication. The prefix `TACR-V1-SHA256\0` duplicates the domain separation that H already provides (magic, version, type). It is harmless; keep it, since fixtures now pin it. Cross-context residual: D2R-06. |
| Strong manifest integrity | **Sound and justified beyond TACR-002.** M also fixes two Draft 1 defects that neither audit isolated. X3: a CRC-preserving corruption of the manifest's CRC list made a chunk permanently unvalidatable, so recovery could never start. X4: a corrupted duplicate manifest caused a false terminal conflict. The preimages are non-circular: H carries the final P and the tag is excluded. Capacities were re-derived in V6. The validation order needs D2R-04. |
| Removing durable request authorization | **Sound.** The sender still never emits DATA without a request (sender conformance), and the receiver accepts only after admission. In V10, 1,421 unsolicited valid chunks were accepted with no safety effect, and 244 stale colliding chunks were rejected in REPAIR by SHA. Removing A also removes a durable barrier per request and the AUD-01 trap. Duplicates are bounded because V is monotone within a phase. Progress cannot grow without bound (≤ 2N V-set events plus finite phase transitions). |
| Missing-chunk selection | **Sound.** In RECEIVING and REPAIR, ¬V is non-empty by construction: when V is full the receiver moves to VERIFY. Default all-missing therefore can never be empty (V10: 0 empty requests). The handoff intersection is correct. Custom policies carry an explicit obligation. |
| Fair scheduling | **Sound as worded.** The cursor bound is ≤ N pulls (V9). The "both classes receive service" sentence is necessary, because control priority can otherwise starve DATA. Add trace D2R-09a. |
| Recovery caching | **Sound.** There is one pass per incarnation (V10 max = 1), the cross-check of length, CRC and whole SHA yields SOURCE_CHANGED, and the paused-job semantics are explicit. Residual cost: an unauthenticated REQUEST_RECOVERY can force one full source pass per sender incarnation. That is bounded and acceptable. |
| Immutable offer admission | **Sound.** The first offer is pinned, the handle is unique per pending incarnation and retired on reject, expiry, accept or restart, and a stale accept fails. Identical duplicates do not renew the deadline. A different candidate is a local conflict that leaves the handle intact. Competing accepts serialize by key. The application cannot accept bytes it did not review. |
| Persistence | **Sound ordering**, apart from the D2R-01 clarification. D2R-08 is an optional simplification. Dropping the recovery-request flag is correct, because the WAIT_RECOVERY phase is the gate. |
| Correlated checks | **Accurate.** The "both or neither" statement was verified (X7). There is no independence claim. |
| Wire simplification | **Reduces the test surface.** It removes 3 equality predicates and 8 bytes per list. One arithmetic hazard is introduced (D2R-04), with a cheap fix. |
| Capacity profiles | **Reasonable.** The baseline (B≤65536, L≤1 MiB, one transfer, both roles) is modest. It needs at most a 65,472-byte recovery list, which may be storage-backed. Constrained implementations self-declare, and admission policy stays separate. No negotiation. D2R-05 covers a predicate gap. |
| Timing and terminal behavior | **Sound.** Progress is defined so that duplicates and invalid input do not count, VUE answers identical offers, purge is honest about lost recognition, and purge requires cleanup to be done or durably obligated. |

## 5. Readiness conclusion

**Ready after limited specified corrections** for `5a9c75eee00c444e9353be23acff4f86a0f839e6`.

- **Required before implementation begins:**
  - D2R-01 (normative adapter rule);
  - D2R-02 and D2R-03 (restore the deleted normative text);
  - D2R-04 (validation order and L-bound wording);
  - D2R-05 (capacity predicate).
- **Should be folded into the same revision:** D2R-06, D2R-07 and D2R-10, plus the D2R-09 fixtures.
- **Optional:** D2R-08.

None of these alters existing wire bytes. Codec and generic-layer implementation could start on 5a9c75e today without rework risk. Lifecycle and adapter work should target the corrected revision.

Freeze is not ready. It needs executed lifecycle traces on two independent engines, persistent-adapter crash and kill qualification, and bidirectional interoperability.
