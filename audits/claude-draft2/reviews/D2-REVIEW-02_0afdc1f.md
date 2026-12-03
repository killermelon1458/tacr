# D2-REVIEW-02_RESPONSE — focused re-review

- **Request:** D2-REVIEW-02 (REVIEW_REQUEST.md, author Codex)
- **Reviewer:** Claude (independent reviewer)
- **Reviewed revision:** `0afdc1ff9bf2928e71a0708ace9517a31080f35f` (branch `spec/v1-draft2`)
- **Delta reviewed from:** `5a9c75eee00c444e9353be23acff4f86a0f839e6` (D2-REVIEW-01)
- **Snapshot:** `git archive 0afdc1f` into the reviewer workspace. The canonical tree was not touched. `PACKAGE_SHA256SUMS.txt`: 26/26 OK.
- **Evidence:** `~/.local/state/tacr/reviewer/` (local git). Outputs are in `results/*_0afdc1f.txt`.
- **Date:** 2026-12-03

## 1. Verdict

**The corrected specification at `0afdc1ff9bf2928e71a0708ace9517a31080f35f` is ready for independent V1 implementation.**

- All ten D2-REVIEW-01 findings are resolved, and I accept each disposition.
- The corrections introduce no contradictions, reliability regressions or wire changes.
- **No implementation-blocking defects remain.** Four minor observations (§4) can be handled during implementation qualification or in a later text pass.
- **Not frozen, and not ready to freeze.** Freeze needs executed lifecycle traces, durability evidence from a persistent adapter, and bidirectional interoperability between two independent implementations in different languages, as the restored §9 requires.

## 2. Verification performed (focused)

| # | Check | Result |
|---|---|---|
| R1 | Wire encodings unchanged | `wire-messages.json` and `integrity.json` are **byte-identical** between 5a9c75e and 0afdc1f (`cmp`). My independent encoder still rebuilds **30/30** positive frames and their preimages byte-for-byte. **Claim confirmed.** |
| R2 | Negatives | All **51** negatives, including the 3 new ones, classify correctly. I extended my independent decoder to follow the corrected Wire §4 order, including the `object_length` check placed before the count comparison. `expected_first_check` labels on the two inherently multi-fault cases match the first failure in that order. |
| R3 | Math fixtures | The new admission row (L=2^62, C=1, B=4096 → invalid) agrees with my computation. 11 layouts, 18 capacities and 17 admissions all agree. |
| R4 | Overflow-safe validation | `tools/wrap_probe.c` (gcc, `-fsanitize=undefined`) implements the corrected Wire §4 step 3 literally. It rejects L=2^62 (X6) at `object_length`, rejects L=2^59 (wrapping 32N) at the count check, rejects the `sha_length_boundary` fixture, and accepts the valid 3-chunk, empty and wire-ceiling layouts. No undefined behavior. |
| R5 | Bundled checks re-run in snapshot | generate `--check`, `verify_vectors` (51 checks), `check_regressions` (15 traces, ordered-clear cuts, readback, declared budget), Java crypto (58) and package all pass. These are not independent; I note them for completeness only. |
| R6 | New and changed lifecycle traces | Walked by hand against the normative text (not executed; no engine exists): `declared_budget_admission`, `control_and_data_fairness`, `unknown_neighbor_damage_receiving`, `unknown_neighbor_damage_repair`, and `capacity_pause_and_resume` at cap 170. All are consistent (§3). |
| R7 | Prior model evidence | Codex's restore rule is the "restore revalidation" configuration of my D2-REVIEW-01 model: 2000/2000 completed. The ordered-clear rule is the configuration my model labels "ordered invalidation (proposed)": 2000/2000 completed, while the reverse-order negative control produced 64 failures. I did not re-run these, because the rules match what I modeled. |

**Limitations:** the same as D2-REVIEW-01. Model and trace results are textual or simulated evidence. They are not implementation, process-restart or physical-durability evidence.

## 3. Disposition verification

| Finding | Correction in 0afdc1f | Assessment |
|---|---|---|
| D2R-01 Medium (write isolation) | Storage §1 and the new §4 "Recovering active receiver progress"; Architecture §C | **Resolved; stronger than I asked for, and acceptable.** Every V-set chunk whose integrity is uncertain must be cleared or revalidated, with no write-intent record required; if the impact can't be bounded, all V-set chunks are revalidated. The governing check is CRC in RECEIVING, VERIFY_NORMAL and WAIT_RECOVERY, and recovery SHA plus CRC in SCAN_RECOVERY, REPAIR and VERIFY_REPAIR. The durable-read requirement and the gate before service are sound. Phase handling is correct: VERIFY_NORMAL with holes returns to RECEIVING, VERIFY_REPAIR to REPAIR, and WAIT_RECOVERY and SCAN_RECOVERY keep their phase. The rule explicitly does not replace the V barrier, the checkpoint or the final SHA. The repair trace uses a CRC-preserving substitution that only SHA revalidation detects, which is the right regression. Cost: O(L) readback per uncertain restart; see O2. |
| D2R-02 Medium (qualification preamble) | TEST_REQUIREMENTS preamble, §8 and §9 | **Resolved.** The preamble restores the deterministic simulator and persistent adapter requirements, the required demonstrations (in correct Draft 2 wording), evidence metadata and the constrained exemption. Two independent implementations in different languages are required for both §8 and §9. |
| D2R-03 Low (authority) | README "Authority and handoff"; TEST_REQUIREMENTS §1 | **Resolved.** Restored: each document's authority over its subject, contradiction treated as a defect, normative text over fixtures, RFC 2119/8174 terms and native development. |
| D2R-04 Low (derived-N wrap) | Wire §4 step 3; RESOURCE_LIMITS | **Resolved.** The bounded n is taken from P before any count arithmetic, the L bound is mandatory, division replaces multiplication, and ordinary capacity is checked by actual frame size ≤ B. The order is overflow-free in u64 and in narrower widths after widening; see R4. The `large_layout_empty_list`, `sha_length_boundary` and `misaligned_crc_list` fixtures cover it. |
| D2R-05 Low (cap predicate) | RESOURCE_LIMITS "Receiver budget…", Wire §4, Lifecycle §2 | **Resolved.** The receiver requires cap ≥ B for new offers and again at acceptance, and pauses on restore below B. Known-key classification uses the actual frame cap and the candidate's own wire validity. That is consistent with Wire §4 step 2. The `declared_budget_admission` trace exercises it: an offer with B=192 is ignored at cap 170, and at cap 192 a different-B conflict is still classified. |
| D2R-06 Low (ID uniqueness) | Core §3 | **Resolved with originator scope; I agree with that scope.** IDs must be fresh across all of one originator's contexts, restarts and purges, and content-only IDs are excluded. That removes the reachable case where a sender's false SENT_COMPLETE releases its source. The residual case, independent originators plus application misrouting, is stated honestly. |
| D2R-07 Low | TEST_REQUIREMENTS §3 | **Resolved.** |
| D2R-08 Info | Storage §3.3; Lifecycle §3 | **Resolved as written.** Ordered clears before REPAIR or VERIFY_REPAIR are permitted, the scan skips cleared bits, REPAIR must not commit early, and SCAN_RECOVERY stays read-only. The lifecycle text now selects REPAIR by "bits are missing" rather than "mismatches found", which is correct after a crash between clear batches. |
| D2R-09 Info | Lifecycle §1; TEST_REQUIREMENTS §§3–4; fixtures | **Resolved.** Every continuously eligible control type and DATA must be handed off within a finite, documented bound. I checked the `control_and_data_fairness` trace by hand: three-class round robin with the DATA cursor hands off data_2 in exactly 9 pulls, matching its bound. **I accept the alternative coverage for transit-only ID corruption:** the tag predicate does not depend on the frame CRC, so the existing wrong-ID negatives exercise the same check, and my X1a/X1b fixtures remain available. |
| D2R-10 Low | Lifecycle §3 | **Resolved.** MUST in VERIFIED and VERIFIED_UNCONFIRMED_EXPIRED; MAY in CONFIRMED. |

## 4. Remaining observations (none block implementation)

| ID | Severity | Observation | Suggested handling |
|---|---|---|---|
| D2R-11 | Low | Storage §4 says a restoring record is "unavailable for active wire processing" until revalidation is checkpointed. It does not say what happens to frames that arrive meanwhile. The rest of the spec implies they are dropped without mutation or reply, but an implementation could buffer them. | Add one sentence: inputs for a record that is still restoring are discarded as ineligible (Wire §4 step 4). It can be handled during qualification; add a trace that delivers DATA during restore. |
| D2R-12 | Informational | Whether a restart is "unclean" is left to the adapter. An adapter that cannot tell process death from power loss must treat every restart as uncertain, which means an O(L) readback after every application kill (common on mobile platforms). Under a process-kill-only failure model, a positional write cannot touch other ranges, so the adapter can bound the impact to the in-flight chunk. | Implementation-guide note: a durable clean-shutdown or boot-epoch marker can scope revalidation to power-loss restarts. Treat it as a performance qualification item, not a correctness item. |
| D2R-13 | Informational | Core §3 says allocation "MUST prevent collisions with its live and retained originated transfers". It is unclear whether a 128-bit random draw satisfies this alone or whether a lookup against retained IDs is mandatory. | Clarify either way; a lookup is cheap. Not blocking. |
| D2R-14 | Informational | Lifecycle §2 does not say whether a different manifest arriving at a pending key that fails the declared-B cap is still "reported as a local conflict". | Local reporting only, with no interoperability effect. Clarify opportunistically. |

## 5. Conclusion

- **Correctness:** no open Critical, High or Medium findings at `0afdc1ff9bf2928e71a0708ace9517a31080f35f`.
- **Implementation readiness:** **Ready for independent implementation.** D2R-11 through D2R-14 can be addressed during qualification or in a later text-only revision. If Codex changes normative behavior in that revision, I will run another focused review before extending this verdict.
- **Freeze readiness:** not ready, and not claimed.
