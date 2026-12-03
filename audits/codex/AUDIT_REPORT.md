# Independent TACR V1 Draft 1 specification audit

## Executive summary

**Implementation readiness: Requires substantial specification corrections before implementation.**

**Freeze readiness: No.** Draft 1 has a sound generic/wire separation and consistent size formulas, but the terminal and recovery control paths can accept accidentally corrupted metadata with consequences that retries cannot resolve. The draft also leaves important application-facing, scheduling and persistence decisions open. Independent developers can implement and test the generic primitives and unambiguous parts of the codec now. Treating a full Draft 1 engine as the common interoperability target would embed divergent behavior and provisional encodings.

The audit identified **0 Critical, 3 High, 9 Medium, 3 Low, and 1 Informational** findings. The high findings concern transfer binding in completion and acknowledgment, corruption of the recovery hash list, and application admission bound only to a pending key. The first two have executable, byte-level counterexamples. No counterexample produced receiver success without whole-object verification under the specified storage and trust preconditions.

## Scope and method

The immutable baseline is Git commit `f96aa301906e59bb5a6b4a870e210331157a5968`. The ZIP SHA-256 is `b1eb6448562497b4bbf70e47d525a6ad2dc9504207b1ea0110100fc7fd5065b1`. Scope covered all seven normative documents, the package’s informative material, both bundled scripts, all six JSON fixture files and the integrity manifest. No external implementation or historical audit informed the results.

The audit derived range and capacity rules from endpoints and encoded fields, reconstructed and decoded the wire frames with independent code, inspected each type against all local states, traced recovery and terminal messages, modeled representative crash boundaries, and reviewed resource limits and language mappings. It ran both supplied checks and compared them to a separate Python oracle plus C and Java boundary probes. These establish scalar and wire results and selected trace invariants. There is no production implementation, physical crash qualification or two-engine interoperability demonstration. [Validation details](VALIDATION_RESULTS.md)

The analysis distinguishes receiver content safety, sender assertion handling, confirmation, resource availability and application policy. A permitted optional late ACK policy, an exceeded wire budget on a replacement transport, terminal timeout after network loss and recognition lost after explicit purge are deliberate behavior. Authentication, fragmentation, pagination, hierarchy, adaptive sizing, push mode and remote cancellation were outside V1.

## Architecture

The mandatory dependency direction is viable. Generic layout uses only L and C. Generic reads and writes accept bounded ranges, incremental integrity accepts bytes or a stream, and reconstruction accepts indexed chunks with caller-supplied expected values. Neither V1 request permission nor its single-frame manifest policy is needed by those operations. Storage views can translate checked base offsets for parent/child object composition without a temporary file. State phase, authorization, conflict decisions, scheduling, wire size and terminal acknowledgment correctly belong to V1.

A paginated manifest producer could supply integrity values to the same generic reconstruction primitives. A future fragment assembler would complete a logical chunk before invoking the existing chunk commit operation. Alternative scheduling can replace the authorization predicate without changing range math or storage. The generic layer should expose a transaction or checkpoint seam that can atomically publish progress beside opaque caller metadata, especially at repair invalidation. It should not own V1 phase names, tombstones or wire bitmap packing. Keep provider limits such as SHA-256’s input length and the storage adapter’s representable offsets separate from generic integer layout and V1 deployment quotas. File-backed storage should be an option under the abstract contract. See TACR-006 and TACR-013.

## Independent mathematics and capacity assessment

For L>0 write L=qC+r, with 0≤r<C. If r=0 there are q full intervals. Otherwise there are q full intervals and one length-r interval. For i<N, iC<L; the half-open interval `[iC,min((i+1)C,L))` begins at the preceding end, and the last end is L. Its implementation can use `offset=i*C; length=min(C,L-offset)` so it never needs an intermediate end beyond L. For L=0 the interval set is empty. For L=1 and any valid positive C, index 0 has length 1. Order of application does not affect the partition. Check C and index before division or multiplication. An arbitrary non-power-of-two C works without additional cases. Generic ranges near unsigned limits were tested without enormous allocation.

The common envelope contributes 32 bytes. Candidate frame bounds in type order are `92+4N, 32, 36+C, 32+ceil(N/8), 32, 40+32N, 64, 64`. Actual DATA uses the actual chunk length. Request issuance requires at least one selected index, so the zero-chunk bitmap size is a planning bound and the empty transfer emits no REQUEST_DATA or DATA. The recovery frame remains a required capacity check even if recovery never runs. With B≥92, completion and zero-payload frames fit, and `32+ceil(N/8) ≤ 40+32N` for nonnegative N. Ordinary manifest dominates for N≤1; recovery dominates for N≥2. Thus the draft min/floor formula for Ncap is correct. For valid C and B, `N ≤ Ncap` is equivalent to `L ≤ C*Ncap`; intersect with the algorithm limit and independent app quotas. At a fixed budget, if Ncap>0, solve `C ≥ ceil(L/Ncap)` while preserving `1 ≤ C ≤ B−36`. At Ncap=0 only the empty object is feasible. Under tight B=C+36, required N is nonincreasing in C, while admissible N is nondecreasing. Binary search is valid within the budget-limited search interval; if its upper bound fails, there is no feasible C.

| Draft B | C max | Ncap | Lcap at C max |
|---:|---:|---:|---:|
| 92 | 56 | 0 | 0 |
| 95 | 59 | 0 | 0 |
| 96 | 60 | 1 | 60 |
| 103 | 67 | 1 | 67 |
| 104 | 68 | 2 | 136 |
| 135 | 99 | 2 | 198 |
| 136 | 100 | 3 | 300 |
| 65,536 | 65,500 | 2,046 | 134,013,000 |
| 1,048,576 | 1,048,540 | 32,766 | 34,356,461,640 |
| 4,294,967,295 | 4,294,967,259 | 134,217,726 | 576,460,738,747,433,034 |

At the draft wire ceiling, index max is 134,217,725. The largest actual ordinary manifest, recovery manifest and bitmap request are respectively 536,870,996, 4,294,967,272 and 16,777,248 bytes. P cannot exceed 4,294,967,263 even though P is stored in a u32. An allowed maximum object plus one byte needs an extra chunk and fails. The admissible maximum lies well below the SHA-256 limit of 2^61−1 bytes, which already lies below the raw u64 length range. As a separate case, empty with B=92, C=57 fails nominal capacity even though no DATA is sent. This intentional uniform constraint is inexpensive and keeps admission simple. The two published capacity examples are correct.

Use exact integer operations throughout. Prefer length-minus-envelope comparisons after the minimum check, and widen raw N products before validating them, including in error paths. Subtractions such as B−92 need prior range validation. Validate a nested view by intersection with parent length before converting to native offsets. Avoid JSON floating-point conversions of decimal strings representing wide integers.

## Wire format and interoperability

The canonical common layout is 4 octets magic, one version, one type, two reserved, 16 ID, four payload length, payload, and four CRC. Numeric fields are unsigned and big-endian. Raw IDs and SHA values are uninterpreted byte arrays. CRC-32C uses normal polynomial 0x1EDC6F41 or its reflected form 0x82F63B78, all-ones init and final XOR, with reflected input/output. Trailer coverage is the full exact header plus payload. Chunk CRC covers exact bytes independent of frame, so it can also detect changes in source/destination storage. With a fixed DATA header and length, a same-length chunk alteration that preserves frame CRC also preserves the chunk CRC. These are two checks of different objects, not statistically independent protection against that corruption. The scenario with the supplied intentional collision is valid.

| Type | Canonical payload and primary rejection rules |
|---|---|
| MANIFEST | u64 L, u32 C/N/B, raw 32-byte whole digest, u32 zero start, u32 count=N, then N ordered u32 CRCs. Check scalar bounds, exact length, empty digest and both manifest budgets before storage allocation. |
| REQUEST_MANIFEST | Zero length. No negotiation. Unknown ID at the receiving sender is ignored. |
| DATA | u32 index followed by exact logical length. Reject wrong index/range; check phase and A, avoid overwrite when V is set; apply chunk CRC and, in repair, chunk SHA. |
| REQUEST_DATA | Exactly ceil(N/8) bytes. Bit i is LSB-first within byte i//8. Unused high bits zero and at least one bit set. N=10, indices 0,3,8 gives 09 01. |
| REQUEST_RECOVERY | Zero length. Bounded/coalesced sender work. Receiver initiates only in the required phase. |
| RECOVERY_MANIFEST | u32 zero start, u32 count=N, N ordered raw 32-byte hashes. Requires an authorized recovery request; conflict policy after acceptance exposes TACR-002. |
| COMPLETE | Exactly 32 raw bytes matching retained whole digest in Draft 1, valid sender phase. Payload match is insufficient transfer binding. |
| COMPLETE_ACK | Same draft payload and equality check, valid receiver phase. Same binding defect and separate state change. |

Wrong magic, version, type, nonzero reserved, CRC, missing fields, truncated bytes and trailing bytes have a unique rejection outcome without mutation. A zero ID is legal. Encoding representatives of all eight types matched the package byte-for-byte. No independent differences in canonical positive layout were found. Interoperability differences remain around over-budget conflict classification, which offer the app accepted, authorization re-entry after restore, pending output expiration and fair delivery. The proposed recovery strong check does change wire sizes; mixed provisional encodings would not interoperate and require an explicit draft/profile boundary.

## State-machine coverage and reliability

The tables below summarize the audited transitions for well-formed traffic in the right context. Malformed, wrong direction, wrong digest, ineligible context or impossible shape is ignored throughout, before mutation. The analysis uses the draft names and calls out ambiguity where a transition cannot be read uniquely.

| Role/state | REQUEST_MANIFEST | REQUEST_DATA | REQUEST_RECOVERY | COMPLETE |
|---|---|---|---|---|
| Sender PREPARING | Drop before offer | Drop | Drop | Drop |
| Sender OFFERED | Schedule immutable offer | OR requested bits; pull each pending index and clear on handoff | Schedule/coalesce complete list | Matching digest commits terminal record, cancels active work, permits release and schedules ACK |
| Sender SENT_COMPLETE | Drop | Drop | Drop | Matching duplicate schedules ACK without source |
| Sender FAILED/ABANDONED | Drop | Drop | Drop | Drop |

For all sender states, peer MANIFEST, DATA, RECOVERY_MANIFEST and COMPLETE_ACK are wrong-role and must not overwrite state. A new opposite-direction offer on the same key is a collision. Different keys isolate simultaneous transfers in both directions. Same ID under different contexts remains separated by application routing. Engine-held jobs must be bound to a transfer incarnation if an incoming old offer can be admitted after purge.

| Receiver state | MANIFEST | DATA | RECOVERY_MANIFEST | COMPLETE_ACK |
|---|---|---|---|---|
| UNKNOWN or offer awaiting app | Bounded candidate, no destination; offer replacement/identity open | Drop | Drop | Drop |
| RECEIVING | Identical preserves state; distinct valid conflict | Accept authorized missing and valid chunk | Drop | Drop |
| VERIFY_NORMAL | Same active rule | Drop | Drop | Drop |
| WAIT_RECOVERY | Same active rule | Drop | Drop before authorization; otherwise accept first valid list | Drop |
| SCAN_RECOVERY | Same active rule | Drop | Identical ignore; valid distinct conflict | Drop |
| REPAIR | Same active rule | Accept authorized missing, both hashes | Identical ignore; valid distinct conflict | Drop |
| VERIFY_REPAIR | Same active rule | Drop | Identical ignore; valid distinct conflict | Drop |
| VERIFIED | Identical may trigger COMPLETE; conflict ignored | Drop | Drop | Matching ACK durably confirms |
| CONFIRMED | Identical may trigger COMPLETE; conflict ignored | Drop | Drop | Drop duplicate |
| VERIFIED_UNCONFIRMED_EXPIRED | Drop | Drop | Drop | Matching late ACK optionally confirms |
| Receiver FAILED/ABANDONED | Drop | Drop | Drop | Drop |

All four remaining types are wrong-role for an accepted receiver. Unknown nonoffers produce no state or automatic replies. Expected unknown IDs may be manually solicited with bounded state; only the sender reoffer can recover an initial MANIFEST loss when the receiver cannot know the ID. Local rejection does not notify the sender on wire. Terminal conflict behavior depends on the budget predicate in TACR-004. Local expiry/cancellation does not invalidate verified content or prove a remote failure.

A persists before request handoff and remains set for the validity epoch, so reordering, duplicate requests and delayed responses do not require per-request epochs/tokens, retransmission identifiers or in-flight credit. Dropped handed-off requests can be retried; dropped volatile sender bitmap work can be regenerated by another request. A duplicate DATA cannot overwrite valid bytes. After invalidation, delayed DATA before a new request is discarded and after the new request must meet stronger repair checks. An ACK or DATA handed off before a phase change can still arrive later; receiver/sender state decides its effect. The draft leaves the distinct case of still-queued output open (TACR-009).

Conditional liveness requires the sender to reoffer until acceptance, the receiver to select all eventually needed indexes including new repair holes, an app schedule that gives each live obligation service, and complete message delivery both ways with at least one successful response per needed obligation. Request deliveries alone are insufficient. If jobs or queues reset on restart, there must be enough uninterrupted execution or a checkpoint for each remaining bounded job to finish. Delivery, polling and jobs must fit within active deadline, confirmation window and tombstone retention, or the app must explicitly extend those policies. Permanent loss, app refusal, permanent storage failure and incompatible transport caps can prevent completion. Mandatory finite local policy cannot promise success for all arbitrarily long but finite faults. It does bound resources and preserve local knowledge. TACR-005 and TACR-008 explain the draft’s progress and fairness gaps.

Switching transports requires the app to preserve context, complete frame boundaries and logical routing. The wire budget and C remain fixed. A path with smaller message capacity needs external framing or a later capable path; altering transfer geometry would break manifest identity and persisted offsets.

## Integrity and exceptional recovery

Whole-object SHA-256 is authoritative. CRC-only acceptance advances durable progress, not success. The intentional equal-length pair has CRC `2ddc99fc` with different per-chunk SHA digests. Receiving the altered chunk leaves the other chunks valid; normal whole-object verification fails. With the uncorrupted recovery list the receiver selectively invalidates index 0, repairs it only after reauthorization and checks the final object again. The directed poisoned list scenario invalidates index 2 as well, even though its bytes match the source. Whole-object verification remains a safety barrier, but it cannot repair the poisoned expected hash. An exact recovery list seems trustworthy under the frame CRC alone. TACR-002 specifies a stronger accidental corruption check without another phase.

A different list after commitment is a conflict. SHA-matching bytes with wrong ordinary CRC indicate inconsistent metadata and fail. If all chunk SHAs match but final SHA does not, repeat that whole hash once under the draft, then fail rather than cycle. A replacement with nonmatching SHA remains invalid and can be retried; repeated bad replacements are bounded by app deadlines. Source CRC/length/short-read failures and known mutation fail locally. The source adapter contract must prevent changes across preparation, read, recovery and restart; a same-CRC source substitution is outside that immutability contract. Destination must be exclusively writable until sealed and whole-object SHA must cover exactly L after bytes are durable. Latent corruption before verification is detectable. Hardware corruption after verified publication and malicious substitution of a trusted expected value are outside its guarantee.

## Persistence and completion

Useful evidence is the state recoverable after a barrier, transaction and asynchronous output boundary. A buffered write, handing off a frame and observing network delivery are different events.

| Cut or fault | Draft-derived safe disposition and open issue |
|---|---|
| Sender creation/preparation | Before manifest/source durable there is no offer. After commit and before handoff, explicit retry reconstructs the offer. Stable source binding, exact length and immutability must survive restore. |
| Receiver acceptance and storage reservation | No request before committed manifest, reference and V/A. A partial allocation can leave staging/orphans and requires exact offer correlation and a recoverable owner (TACR-003, TACR-007). |
| Request selection, authorization and handoff | Before A commit no authorized frame can have been handed off. After A commit, retry regenerates selection even if output was lost. First selection and repair transition need defined application re-entry (TACR-005). |
| Chunk write, barrier and V commit | Partial or failed write leaves V clear. Bytes durable but V absent permit overwrite/retransmission. V set with nondurable bytes is an invalid adapter. Duplicate DATA cannot overwrite committed V. |
| Final normal hash and mismatch record | With no durable decision, restart reads durable committed bytes and rehashes. After WAIT_RECOVERY commit, retry continues recovery. No published success from a provisional hash result. |
| Flag, recovery list and scan | Restore flag before accepting matching recovery output. List/SCAN is one durable checkpoint. Repeating a read-only scan is safe. Repair V/A invalidation and phase need coordinated commit. |
| Replacement write and repair hash | Same barrier-to-V order, both CRC and SHA required. Interrupted verification is repeated, with optional revalidation semantics needing definition (TACR-006). |
| Sealing and verified status | Before commit, never hand off successful output or COMPLETE. After commit, output readiness and repeat COMPLETE derive from durable state. A separate app handoff needs durable recovery and an idempotent application effect; a missing/unsealed destination is not current successful output. |
| Sender COMPLETE, source release, ACK | Commit SENT_COMPLETE before ACK/release. On lost ACK or restart, the receiver repeats COMPLETE and sender answers from its tombstone; no source needed. Source cleanup can orphan between terminal commit and actual release (TACR-007). |
| Receiver ACK, terminal expiry and purge | Commit CONFIRMED before reporting it. Retained expiry can still permit late ACK. After explicit purge, old keys are no longer recognized and a delayed MANIFEST is a new admission candidate. Outstanding release must preserve allocation identity. |

Receiver verified but sender OFFERED after lost COMPLETE is a difference in knowledge. Sender SENT_COMPLETE with receiver VERIFIED after lost ACK is also expected. If sender expires or purges before correct COMPLETE arrives, confirmation is not guaranteed; receiver verified status and output are independent of that fact. Accidental cross-transfer completion (TACR-001) differs because sender records an assertion the intended receiver did not make. No unbounded retention or exactly-once publication is required. Intentional ID reuse is prohibited within a context even after purge; applications that require replay recognition beyond engine retention must keep their own admission history. A random ID reduces collisions but does not act as either replay authentication or a frame integrity check.

The abstract storage approach can support the necessary commits on a filesystem, database, flash store or other adapter capable of those guarantees. The specification does not invent a universally durable flush. Use platform and device guarantees for byte durability, metadata transaction and directory entries where relevant. It needs stronger checkpoint and cleanup semantics, not a common on-disk format. Adapter behavior after real power loss, including write caches, remains to be qualified.

## Resource management and minimality

Numerical wire limits grant no allocation permission. Input can be rejected by actual length and local cap before copying or indexing by declared values. Check untrusted widths, length coherence, scalar products and role/context before allocating lists, bitmaps, storage or output work. Caps should cover rejected/accepted offers, per-context and total keys, metadata, staged and active source/destination storage, tombstones, control jobs, recovery list, decoder memory and max bytes/frames processed per call. An ID or declared L cannot reserve an object before app admission. Arbitrary invalid input must not solicit responses. A valid same-ID conflict is an explicit exception only after the record is safely located and the candidate validated.

A bounded sender pending bitmap plus one intent per control kind avoids an unbounded frame queue. Loss after handoff justifies bounded logical retries; active deadlines and external pacing manage time without a protocol timer. Size-first checks limit CRC work per frame; repeated CRC on B-byte incoming frames still needs application pacing. Sender full-source recovery hashing has a disproportionate per-request cost even if each call and queue is bounded (TACR-010). Quotas need to reserve or bound that cost and separate local policy changes from immutable transfer assumptions (TACR-011 and TACR-012). Compact terminal records shorten retained storage, while deletion and ownership need durable recovery. Reject or explicitly pause when reservation is unavailable.

Keep eight types unless a product decision accepts giving up explicit known-ID solicitation. REQUEST_MANIFEST is useful without changing offer content. COMPLETE_ACK answers the sender-knowledge question after source deletion, which a one-way completion message cannot provide. Coalesced bitmaps, immutable geometry and one recovery phase avoid per-request windows, sequence numbers, EOF and error negotiation. Durable A supports accepting delayed legitimate DATA after restart and prevents accepting stale unauthorized DATA. Dropping durable A while retaining authorization would require reauthorization on restore and intentionally discard delayed responses; the test surface would grow around those retries. CRC on control and per-chunk CRC both have practical roles despite correlation for in-transit DATA. An optional wire simplification is dropping fixed pagination fields before freeze (TACR-016). It reduces parse branches and eight bytes per list, with fixture/capacity churn and no promise of compatibility with later paginated semantics. No deferred feature is needed to address the findings.

## Cross-language implementation assessment

| Language | Practical mapping and limits |
|---|---|
| Python | Arbitrary precision and `int.from_bytes` simplify width checks. `hashlib.sha256` streams. Python 3.12 standard `zlib.crc32` is IEEE, so use a verified local Castagnoli routine. Bytes/memoryview and storage limits remain finite. |
| Kotlin/Java | Widen u32 to Long before arithmetic and mask before shifting from signed bytes. Reject raw u64 above SHA cap via unsigned compare before using signed Long; generic wide layouts can use ULong or BigInteger. Java CRC32C and MessageDigest worked on the installed JDK. Validate native array/buffer limits independently of wire range; use streamed or storage-backed metadata and Long offsets where needed. Older runtimes may need local CRC-32C. |
| C | Use explicit-width types, unsigned bit operations and widened sums/products. Avoid casting an arbitrary byte address to an integer pointer. Check size_t, signed file offset and platform API lengths before conversion. ISO C has no standard CRC-32C or SHA-256; verified local code or a platform provider can meet the same octets. |
| Rust | Use `from_be_bytes`, checked arithmetic and `usize::try_from` for buffer sizes; slice only after validating bounds. File offsets can be wider than pointer sizes. No Rust compiler detected in this workspace; language mapping is analytical. |
| Other conventional runtimes | Follow the same widen/check rules and use integer types capable of exact offsets. IEEE binary64 alone cannot preserve every accepted L. Device-specific array, transport message and persistence limits belong to documented deployment capability. |

Codec math does not force a shared reference implementation, native binding, transport, OS or serialization library. C and JVM can use independent code and common golden bytes. A conforming low-capacity deployment can document lower maxima and reject unsupported offers safely, with the unresolved restore-policy issue above. Cross-language interoperability must be demonstrated on exact frames in both directions after corrections.

## Test coverage

The supplied qualification requirements cover most topics broadly and specifically call for a simulator, directed and randomized tests, persistent crash fault injection, cross-language exchanges and capacity profiling. The checked-in assets are smaller. Six declarative normal and three recovery scripts do not exercise an engine by themselves. The supplied verifier checks selected structural negatives and never runs the 13 contextual cases. Both supplied scripts use the same hash provider and can share semantic assumptions even though their CRC algorithms have different structures. The audit independently checked all positive wire frames, all scalar fixtures, all structural negatives and all contextual predicates, and reproduced three directed wire counterexamples. It added small ordering models and C/Java boundary probes. It did not execute the nine scripts against a full transfer engine or demonstrate adapter durability. Missing or inadequate cases and required expected outcomes are listed separately. [Test gaps](TEST_GAPS.md)

## Findings by severity

### Critical (0)

No critical findings under the stated trust and storage assumptions.

### High (3)

#### TACR-001 — Undetected transfer-ID corruption can complete the wrong transfer

- **Confidence.** Confirmed
- **Affected sections.** [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §§1, 2, 3.7, 4, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§1, 2.4, [SPECIFICATION.md](../tacr-v1-draft1/SPECIFICATION.md) §§1, 3, 4, [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §3 step 6
- **Issue.** Two offers for the same object have identical COMPLETE payloads. The only transfer binding is the ID in a header protected by CRC-32C.
- **Normative requirements.** The sender records a matching COMPLETE durably and may release the source. The receiver records confirmation on a matching ACK. Matching uses the retained digest, role and state.
- **Reproduction.** Use the two IDs in directed-wire-cases.json in one context for the same object. A completes while B remains OFFERED at the sender without a verified receiver. Apply the fixture’s ID-only bit flips to A’s COMPLETE. The original trailer still matches and B’s retained digest equals the payload. The corresponding ACK mutation also passes the B digest check when B is VERIFIED.
- **Expected behavior.** A genuine success assertion for A cannot complete B because of corruption in delivery under the stated trust model.
- **Draft behavior.** B durably enters SENT_COMPLETE and may release the source. The original assertion was genuine for A. The draft does not explicitly require protection of the received assertion’s transfer binding beyond the frame CRC.
- **Consequences.** B can permanently stop serving data although its receiver needs it. A substituted ACK can also record confirmation prematurely. The reproduced path does not cause the receiver to expose unverified bytes.
- **Recommended correction.** Replace the 32-byte COMPLETE and COMPLETE_ACK payload with SHA-256 of the exact 28-byte canonical header (P=32) followed by the retained whole-object digest. Validate by recomputing it for the current type and ID and comparing before any state mutation. Retain digest and B as before. Keep the frame CRC and explicitly scope this check to accidental corruption. Application routing and any required authenticity remain external.
- **Alternative.** Require the application to integrity-protect the received binding of control frames to their type, ID and context. This preserves bytes but restricts which channels can carry unprotected TACR.
- **Implementation complexity.** One short SHA computation per terminal message and revised golden vectors. Message lengths and retained state stay the same.
- **Required regression tests.** Deliver the fixture’s unchanged original A assertion and its CRC-preserving altered ID to B. Only A completes. Repeat for ACK, altered type, same digest under two IDs, correct duplicate after source deletion, and empty objects.

#### TACR-002 — An undetected recovery-list corruption can pin an impossible repair

- **Confidence.** Confirmed
- **Affected sections.** [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §§2, 3.5–3.6, 4, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§2.2–2.3, [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) V1 capacity, [SPECIFICATION.md](../tacr-v1-draft1/SPECIFICATION.md) §§1–3
- **Issue.** The first looked-up recovery list is committed after shape and CRC checks. Only comparison with that list determines whether a replacement may be installed.
- **Normative requirements.** Accept one full list after durable authorization, invalidate all mismatching chunks, fail on a different subsequent valid list, and require replacements to pass SHA and CRC.
- **Reproduction.** Run the supplied collision to produce an ordinary mismatch at index 0. Deliver the audit list whose last digest was altered without changing its trailer. It invalidates the clean index 2. A correct DATA[2] cannot match the pinned digest; the unaltered original list delivered later provokes terminal conflict.
- **Expected behavior.** One accidental list corruption can be discarded and a later correct response can start the single repair phase.
- **Draft behavior.** One CRC-valid alteration can create permanent nonprogress despite valid retransmission. Correct late metadata cannot displace the accepted list.
- **Consequences.** Recoverable corruption becomes terminal failure or expiry. Authoritative whole-object SHA still prevents silent receiver success.
- **Recommended correction.** Append a 32-byte strong check inside the recovery payload. Define it as SHA-256 over the canonical 28-byte header (including P=40+32N) followed by start/count/list, excluding the check and trailer. Verify it before list commitment or conflict handling. Change recovery total to 72+32N; update every budget formula and vector consistently.
- **Alternative.** Bind the recovery list through a commitment in a trusted ordinary manifest. That option also detects substitutes with recomputed checks, but adds sender setup hashing or metadata and changes MANIFEST capacity. A strong check has no authenticity role against a party that can recompute it.
- **Implementation complexity.** One sequential SHA over the recovery metadata and 32 extra frame bytes. No additional message type, round trip, persistent list or recovery phase.
- **Required regression tests.** Reject the audit’s CRC-valid altered list without changing state, then accept a valid copy and repair only index 0. Flip the check or binding header and recompute CRC; reject. Test nonempty recovery capacity at B=104 and one byte below.

#### TACR-003 — Admission by ID can accept a different offer than the application reviewed

- **Confidence.** High confidence
- **Affected sections.** [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §2.1, [SPECIFICATION.md](../tacr-v1-draft1/SPECIFICATION.md) §§1, 4–5, [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) Resource policy, [IMPLEMENTATION_GUIDE.md](../tacr-v1-draft1/IMPLEMENTATION_GUIDE.md) Example API
- **Issue.** Pending offers are bounded and surfaced to the application. Offer lifetime, identity and handling of different bytes for a pending key are unspecified. The illustrative API accepts a key and destination only.
- **Normative requirements.** An unknown valid MANIFEST creates an offer event. The application decides admission based on metadata, and acceptance revalidates offered bytes and reserves resources.
- **Reproduction.** Notify app of manifest M1 for key K, then receive M2 for K before the app acts. M2 has another digest and fits the same destination/quotas. A last-offer cache can revalidate M2 and accept it on accept(K) although the application reviewed M1. A first-offer cache would accept M1 or treat the call as stale.
- **Expected behavior.** Explicit admission is bound to precisely the application-reviewed immutable manifest instance.
- **Draft behavior.** The draft does not specify the identity of the offer being revalidated when the application acts by key.
- **Consequences.** A receiver may commit a different object, metadata or destination association from the one authorized; endpoints can disagree on which manifest was admitted.
- **Recommended correction.** An offer event MUST carry an opaque offer handle bound to one context, ID and canonical payload or its fingerprint. Admission and rejection consume the handle, or fail stale if it no longer identifies that offer. Different pre-admission offers MUST NOT replace the accepted content behind an existing handle. Reserve quota and revalidate the exact reviewed bytes immediately before commitment.
- **Alternative.** For a key-only API, pin the notified offer and require explicit invalidation before notifying a new one; include a generation to reject delayed application decisions.
- **Implementation complexity.** One bounded handle per retained offer and stale-decision path. No wire change.
- **Required regression tests.** Two different valid offers before accept; expired/evicted handle; identical duplicates; role collision and simultaneous accept calls.

### Medium (9)

#### TACR-004 — Manifest conflict classification depends on incompatible budget rules

- **Confidence.** Confirmed
- **Affected sections.** [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §§1, 3.1, 4 steps 2–4, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §2.4, [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) V1 capacity
- **Issue.** Known-transfer frames must fit retained B before contextual handling, but a structurally valid same-key MANIFEST with a different layout is expressly a terminal conflict.
- **Normative requirements.** Ignore invalid MANIFEST. Fail an active accepted receiver on a different valid MANIFEST. Validate a candidate’s own B against its layout.
- **Reproduction.** Under a local cap of at least 96, accept the 92-byte empty offer with B=92 and delay its verification. Deliver the 96-byte one-chunk same-key candidate in the audit fixture, whose own B is 96.
- **Expected behavior.** All implementations apply the same validity predicate and produce the same state transition.
- **Draft behavior.** Retained-B-first drops the candidate. Validated-manifest conflict wording can be read as requiring terminal failure on the same bytes.
- **Consequences.** Different local outcome on the same traffic, including a receiver that fails where another can finish.
- **Recommended correction.** For conflict classification only, parse same-key MANIFEST under the global/local actual-frame cap and candidate-declared B. In an active accepted receiver, a canonically valid different payload is a conflict even when larger than retained B. All other known-transfer types remain bounded by retained B. Do not allocate metadata or object storage to compare candidates.
- **Alternative.** Prefer retained B as the universal limit and explicitly define an over-retained-B MANIFEST as ineligible for conflict; this is smaller and retains the original transfer on such a collision.
- **Implementation complexity.** A single explicit validation branch or conflict-definition restriction. No wire expansion.
- **Required regression tests.** Deliver same-key different MANIFEST with valid own budget on either side of retained B, over local cap, malformed, terminal and wrong-role.

#### TACR-005 — Retry after repair invalidation needs an explicit new-selection event

- **Confidence.** Confirmed
- **Affected sections.** [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§2.1–2.3, 3 retry matrix, [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §§2–4, [SPECIFICATION.md](../tacr-v1-draft1/SPECIFICATION.md) §§4–5
- **Issue.** All repair holes lose their A bits. The default retry only replays authorized missing indexes. The same gap can occur after a crash before the first authorization or an optional restore revalidation.
- **Normative requirements.** Only the application selects new indexes. Repair atomically clears V and A for invalidated indexes. No request is generated for previously unselected indexes via default retry.
- **Reproduction.** Request and receive all three sample chunks including the CRC collision. Scan clears V[0] and A[0], then crash before app sees repair. Restore and invoke default retry even with all frames delivered. No REQUEST_DATA is generated until the application discovers the need for a fresh selection.
- **Expected behavior.** Restore exposes a deterministic indication that transfer progress needs a new application selection, including first selection and repair.
- **Draft behavior.** A default retry is correctly a no-op, but a receiver is only required to expose counts and verified/confirmed status. It can lack a specified query or outcome for currently selectable holes and durable attention after restore.
- **Consequences.** A generic application loop that relies on retry can stall indefinitely before expiry. The wire authorization mechanism itself continues to accept legitimately delayed authorized DATA.
- **Recommended correction.** Expose a bounded way to enumerate/select missing indexes and a queryable needs-selection condition when missing work has no retryable authorized index. Recompute that condition after admission, repair invalidation, restore and progress. State that the app MUST select each needed index eventually, including newly invalidated ones. An app-supplied persistent selection policy MAY regenerate selection automatically.
- **Alternative.** Require callers to supply a selection on every retry and eliminate underspecified default retry. A caller still needs a query or selection policy.
- **Implementation complexity.** Small local API contract and restore coverage. Retains app pacing and no wire changes.
- **Required regression tests.** Restore before first authorization and immediately after repair invalidation. Default retry emits nothing and exposes selection need. App selects holes, rejects stale same-CRC repair DATA, then completes.

#### TACR-006 — Restore and generic storage need a shared recovery commit contract

- **Confidence.** High confidence
- **Affected sections.** [ARCHITECTURE.md](../tacr-v1-draft1/ARCHITECTURE.md) §§B, C, E, [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §§1–4, especially §3 steps 3–5 and §4, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§2.2–2.3
- **Issue.** Durable progress lives in generic reconstruction, while phase and authorization belong to V1. The package requires atomic changes spanning these records without defining the preconditions for composition or the observable result of optional repair revalidation on restore.
- **Normative requirements.** Persist list before scan. Publish repair phase and V/A invalidation atomically or via journal. Restore validates invariants and may revalidate V. Repair never reverts to normal.
- **Reproduction.** Combine a generic adapter that individually commits V with one that individually commits V1 phase. Interrupt between commits. Old SCAN with cleared V or REPAIR with uncleared V does not equal either required snapshot. In REPAIR a later storage bit flip can leave V marked, while different adapters may keep that bit or clear it before retry.
- **Expected behavior.** Restored records expose an entire pre- or post-transition invariant. Optional restore revalidation has explicit rules for invalidated ranges and verified history.
- **Draft behavior.** The required atomicity is clear, but no portable shared commit/replay boundary or table of restored invariants specifies how to obtain it with independently provided backends.
- **Consequences.** Implementers must invent integration decisions. Mixed generations or ambiguous REPAIR restore can stall or cause avoidable terminal failure. Final SHA still gates publication.
- **Recommended correction.** Require one logical checkpoint for phase plus the affected progress, authorization and metadata. Define adapter semantics as commit returning old-or-new recoverable state, or a journal that deterministically finishes/rolls back before input. Validate phase-specific invariants on open. If an optional repair revalidation finds a known invalid range in REPAIR or VERIFY_REPAIR, commit REPAIR with that V/A cleared, retain the existing list and request again; read errors follow the documented IO path. The generic checkpoint accepts opaque caller metadata and has no V1 semantics.
- **Alternative.** Keep one application-provided metadata transaction including both bitmaps and phase; byte durability may remain a separate ordered barrier.
- **Implementation complexity.** Explicit adapter contract and fault-injection cases, with no mandated backend, filesystem or on-disk format.
- **Required regression tests.** Interrupt each journal and barrier step; reject invalid mixed-generation records; resume validated return to REPAIR without repeating ordinary verification.

#### TACR-007 — Source and destination cleanup lack a restart-safe ownership contract

- **Confidence.** High confidence
- **Affected sections.** [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §§2, 3 steps 1, 5–6, 4–5, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§1, 2.4, 3
- **Issue.** Terminal records can discard active storage references immediately. The package specifies commit-before-release, but omits who resumes a release after a crash and how it remains bound to the original allocation.
- **Normative requirements.** Retain a compact sender tombstone, permit release only after durable success or explicit abandonment, and do not delete output solely upon ACK. Persist expiry/cancel before deleting active storage.
- **Reproduction.** Use an engine-owned source snapshot. Commit SENT_COMPLETE, compact away the source reference, then crash before deletion. An ACK after restart works but no record locates the snapshot. Alternatively retry an outstanding deletion by a pathname that has since been reused.
- **Expected behavior.** Crash recovery can finish explicitly authorized cleanup without deleting a new object or published output.
- **Draft behavior.** Applications may build a separate durable ownership ledger, use deterministic per-transfer storage names, or leak resources; the adapter contract does not distinguish these modes. Source release after local FAILED is also unclear.
- **Consequences.** Leaked reservations can block later transfers. Unsafe release retries can delete unrelated storage if an adapter equates a name with stable object identity.
- **Recommended correction.** Identify the application or adapter as cleanup owner at allocation. For engine-owned bytes, keep a durable identity and idempotent release intent before dropping the last owner reference. Clear intent after release is durable; replay it on restore using a non-reassignable storage identity or generation. Allow release after durable local FAIL or ABANDON without implying sender success. Never release published receiver bytes via tombstone purge.
- **Alternative.** For entirely app-owned storage, expose durable terminal status and require the app to retain its own release record. Engine does not delete app-owned artifacts.
- **Implementation complexity.** One durable cleanup intent per engine-owned allocation in flight, or use the application’s existing ledger. No network state.
- **Required regression tests.** Crash before and after terminal record, release, lease resumption, app handoff, purge, and retry with a path reused for a different allocation.

#### TACR-008 — Fairness and eventual delivery are not defined per outstanding obligation

- **Confidence.** Confirmed
- **Affected sections.** [SPECIFICATION.md](../tacr-v1-draft1/SPECIFICATION.md) §1, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§1, 3–4, [TEST_REQUIREMENTS.md](../tacr-v1-draft1/TEST_REQUIREMENTS.md) §§4, 7
- **Issue.** The necessary conditions mention delivery of repeated valid messages and fair application scheduling, while sender ascending choice and control precedence can starve an index or job within a regularly serviced transfer.
- **Normative requirements.** Service pending responses eventually, subject to resources. App configures finite deadlines and may extend them explicitly. Ascending DATA index is recommended.
- **Reproduction.** Keep indexes 0 and 1 pending initially. Deliver a duplicate or retry of the old request for 0 immediately before each pull. A strict minimum-index pull always sends 0. Separately, deliver correct packets only after the finite active deadline. Every packet can have a finite delay, yet the receiver is already terminal.
- **Expected behavior.** Continued scheduling within the admissible lifetime guarantees eventual service and a successful delivery opportunity for each still-obligated response, conditional on the application and path.
- **Draft behavior.** A naïve application can service both directions and all transfers while the draft’s recommended index selection never services 1. The text does not make the quantification and time window explicit.
- **Consequences.** Different conforming schedulers may complete or starve on the same input pattern. A fixed deadline cannot guarantee success for arbitrary finite delay.
- **Recommended correction.** Require fair service of continuously pending indexes and nonterminal control/work classes per transfer. A cyclic cursor over pending indexes is sufficient for DATA. State liveness conditional on repeated pulls, fresh receiver selections and retries per outstanding obligation, eventual successful delivery of both its initiating message and a resulting response, and sufficient active/confirmation deadlines and retention. No guarantee extends past expiry or purge.
- **Alternative.** A single fair FIFO of distinct indexes plus coalescing meets fairness, at higher queue metadata cost.
- **Implementation complexity.** One cursor or an equivalent scheduler rule and deterministic fairness tests. Timers remain application-owned.
- **Required regression tests.** Inject repeated low-index and MANIFEST requests while high indexes are pending, and apply fair pulls; test delays inside and outside active/confirmation/retention windows.

#### TACR-009 — Pending output lacks a handoff-time validity rule

- **Confidence.** Confirmed
- **Affected sections.** [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) intro, §§1, 2.1–2.4, 3, [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §3 steps 2, 4, 6
- **Issue.** Retry output can be deferred and rules describe the time of selection. There is no universal rule for revalidating a pending intent when state changes before pull.
- **Normative requirements.** Never generate receiver requests for already valid chunks. Sender discards jobs on terminal transition. VERIFIED resends COMPLETE and CONFIRMED has only specified duplicate-MANIFEST behavior.
- **Reproduction.** Receiver with A[0] set schedules retry for index 0. A delayed valid DATA[0] commits before pull. Alternatively queue COMPLETE, receive a valid ACK to an earlier COMPLETE, or expire confirmation before pull.
- **Expected behavior.** Current state determines whether an engine-owned pending intent is still eligible. Already handed-off frames may arrive late independently.
- **Draft behavior.** An eager encoder may hand out a snapshotted stale request or COMPLETE while a lazy encoder removes it. A stale async result can also target a purged and re-admitted key.
- **Consequences.** Unnecessary payload and contradictory state behavior, particularly when an app assumes expiry means no new assertions are handed out.
- **Recommended correction.** At handoff, under transition serialization, intersect pending requested bits with currently missing bits and current-phase eligible selections; drop an empty result. Drop work and frames whose phase or record incarnation no longer permits the output. Clear queued COMPLETE on confirmation/expiration, then allow only explicitly specified triggers to enqueue another. Handoff is the boundary beyond which the app may still deliver a stale frame.
- **Alternative.** A strict design could encode only within pull and store replaceable intents, avoiding a full frame revalidation path.
- **Implementation complexity.** One phase/generation check, a bitmap intersection and two cleanup rules. No extra wire state or revocation mechanism.
- **Required regression tests.** Commit DATA between selection and pull; ACK, expire, cancel, purge or finish during output generation; late delivery of a frame handed off before each transition.

#### TACR-010 — Optional SHA-list caching permits repeated full-source work

- **Confidence.** Confirmed
- **Affected sections.** [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §1 OFFERED table and §3, [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §3.5, [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) Resource policy, [IMPLEMENTATION_GUIDE.md](../tacr-v1-draft1/IMPLEMENTATION_GUIDE.md) Storage adapters
- **Issue.** Coalescing covers concurrent generation, but a recovered copy handed off or dropped can be discarded and then recomputed from the entire source on every subsequent REQUEST_RECOVERY.
- **Normative requirements.** Sender may regenerate or cache the list. Pending outputs and generation are bounded. Receiver reserves worst-case recovery resources.
- **Reproduction.** At B=1,048,576 and C=1,048,540, a 32-byte valid request may trigger hashing 34,356,461,640 source bytes. Wait until response handoff before delivering another copy. Active deadlines and per-call CPU limits do not bound this repeated per-request cost to a metadata operation.
- **Expected behavior.** Ordinary recovery retries consume bounded metadata IO and budgeted output without repeating a whole-source pass each time within one live sender incarnation.
- **Draft behavior.** Both cache and complete regeneration per request are allowed.
- **Consequences.** A valid duplicate pattern or lost replies can consume disproportionate CPU and IO and can crowd out other transfers.
- **Recommended correction.** Reserve a bounded sender recovery-list backing resource in admission. Cache the list on its first successful generation until active transfer termination within a process incarnation; repeat requests reuse it and coalesce output. Regeneration after restart MAY occur only once per incarnation; a durable cache is optional.
- **Alternative.** Rate-limit regeneration via an app-supplied budget with explicit paused state and fair eventual retries, preserving bounded storage at higher operational complexity.
- **Implementation complexity.** One potentially storage-backed list reserved from existing per-transfer quotas. A bound on whole-source recomputation between restarts.
- **Required regression tests.** Repeated request after each handoff, duplicate during hashing, loss after handoff, bounded cache quota and restart with/without persisted cache.

#### TACR-011 — Bounded work rules do not define the supported granularity

- **Confidence.** High confidence
- **Affected sections.** [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) Resource policy, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §3, [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §4 validation order, [IMPLEMENTATION_GUIDE.md](../tacr-v1-draft1/IMPLEMENTATION_GUIDE.md) Example API and synchronous guidance
- **Issue.** One-frame pull bounds output count, but CRC of a full frame, DATA construction, recovery/manifest hashing and blocking IO have distinct work bounds.
- **Normative requirements.** Bound CPU per scheduling operation or expose incremental jobs. Guide allows a synchronous implementation that documents maximum blocking and uses app workers.
- **Reproduction.** Set B large enough to process a near-limit DATA frame. A synchronous implementation hashes all B bytes on its only pull call or hashes an entire L for recovery. Another implementation requires repeated work calls before pull can complete.
- **Expected behavior.** The application knows which operations may process O(B) and which are required to yield, with deterministic resume semantics.
- **Draft behavior.** The draft gives neither a unit for work nor an explicit distinction between a single bounded frame and a multi-frame or whole-object job.
- **Consequences.** Implementers can satisfy different interpretations of bounded work, leaving application integrations unpredictable under RAM/CPU or time limits.
- **Recommended correction.** Document and enforce maximum accepted frame size and maximum frames per call. Allow one O(B) codec or exact-frame operation per call subject to documented capacity. Whole-object preparation, verification, scan and recovery generation MUST be schedulable as bounded byte/IO work units or explicit caller-run jobs with equivalent pacing and cancellable publication. Document whether IO can block.
- **Alternative.** For device profiles requiring strict latency, use incremental one-frame operations as well; avoid mandating that API for all profiles.
- **Implementation complexity.** Clarifies testable units and job boundaries. No threading requirement, wire field or timing loop.
- **Required regression tests.** Bound or count bytes processed per work step on large layouts, pause/retry midjob, cancel before publication, and maintain fairness while oversized inputs are discarded.

#### TACR-012 — Live capacity changes have no explicit restore policy

- **Confidence.** High confidence
- **Affected sections.** [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) V1 capacity and Resource policy, [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §1, [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §§2, 4–5, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §3
- **Issue.** A restore must validate original metadata and apply post-restart app policies. The handling of tighter current limits that make a previously accepted transfer unserviceable is unspecified.
- **Normative requirements.** Known frames cannot exceed B or local cap. Active state must not be silently evicted, B is immutable, and resources must be bounded.
- **Reproduction.** Accept B=1 MiB, then restart with a 64 KiB local cap and a 128 KiB required DATA frame. Retained state is valid, but a peer can never reach completion through the new cap. Similar conflict occurs when many retained records exceed a reduced total limit.
- **Expected behavior.** Expose paused or explicit failure status and preserve immutable metadata, subject to safe bounded restore.
- **Draft behavior.** An implementation can keep a permanently silent active transfer, reject restore, or fail locally without a defined canonical outcome. The rules address smaller transports but not changed local engine limits.
- **Consequences.** Potential prolonged silent interruption and different resource consumption after otherwise valid restart.
- **Recommended correction.** Validate persisted layout against format and original B first. If current policy cannot service it, do not make it active: report capacity-paused or an explicit policy failure and require application action. Restore or lazily index records within configured metadata limits; do not mutate B or silently erase old valid records.
- **Alternative.** Require configuration to retain old capacity for live transfers until they terminate; reject tighter limits on startup and explain why.
- **Implementation complexity.** Small local state/reporting path or configuration preflight; no negotiation.
- **Required regression tests.** Restart with lower B cap and lower aggregate record quota. Expose paused/failure and confirm resumability after restoring original capacity when policy supports pause.

### Low (3)

#### TACR-013 — File-adapter requirement exceeds the platform-neutral protocol contract

- **Confidence.** Confirmed
- **Affected sections.** [ARCHITECTURE.md](../tacr-v1-draft1/ARCHITECTURE.md) §C, [STORAGE_AND_PERSISTENCE.md](../tacr-v1-draft1/STORAGE_AND_PERSISTENCE.md) §§1, 5, [SPECIFICATION.md](../tacr-v1-draft1/SPECIFICATION.md) §§1, 5
- **Issue.** The normative architecture says to support ordinary files and memory-backed fixtures. The storage contract permits app-supplied abstractions and treats file/database adapters as choices.
- **Normative requirements.** Provide exact ranges, durable commits for resumable claims, and no particular platform or persistence technology requirement.
- **Reproduction.** An embedded target implements conforming persistent flash storage with bounded positional IO but has no filesystem, while its simulator supplies memory fixtures.
- **Expected behavior.** A deployment with the required abstract storage semantics can conform.
- **Draft behavior.** A strict reading makes an ordinary-file adapter mandatory, while a capability-based reading accepts raw flash.
- **Consequences.** Unnecessary adapter qualification and different conformance claims.
- **Recommended correction.** Require exact, bounded positional IO and declared durability through the abstract interfaces. Require a memory-backed qualification harness and at least one persistent adapter for a resumable conformance claim. Explicitly make ordinary-file, DB and flash implementations optional.
- **Alternative.** Treat the reference to ordinary files solely as an example of valid backing.
- **Implementation complexity.** Removes an adapter class from mandatory implementation scope without relaxing persistence.
- **Required regression tests.** Qualify a non-filesystem adapter against the same barrier, bounds, restart and publication tests.

#### TACR-014 — Package description assigns chunk selection to the wrong endpoint

- **Confidence.** Confirmed
- **Affected sections.** [README.md](../tacr-v1-draft1/README.md) opening paragraph, [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §3.1, [STATE_MACHINE.md](../tacr-v1-draft1/STATE_MACHINE.md) §§1, 2.1, [IMPLEMENTATION_GUIDE.md](../tacr-v1-draft1/IMPLEMENTATION_GUIDE.md) Example API
- **Issue.** The README attributes chunk-size selection to the receiver. The sender has already created the immutable layout before the receiver can see it.
- **Normative requirements.** The sender prepares C and B before offering the immutable MANIFEST. The receiver admits or rejects and selects requested indexes.
- **Reproduction.** A reader implementing the README waits for a receiver choice of C. The peer sends only a request bitmap for the layout already offered.
- **Expected behavior.** Describe one owner for each decision and no wire negotiation.
- **Draft behavior.** Narrative and normative behavior disagree, although README authority rules allow the conflict to be resolved.
- **Consequences.** Risk of a stalled or undocumented pre-negotiation in an implementation that uses the README as API guidance.
- **Recommended correction.** Describe sender-proposed fixed chunk size, explicit receiver admission and receiver-selected requested indexes. Application may coordinate values out of band.
- **Alternative.** Keep the prose neutral on selection ownership and point to §3.1.
- **Implementation complexity.** Documentation only.
- **Required regression tests.** Review that create_send establishes C before offer and accept cannot rewrite C.

#### TACR-015 — The bundled verifier accepts drift outside the pinned positive fixture set

- **Confidence.** Confirmed
- **Affected sections.** [TEST_REQUIREMENTS.md](../tacr-v1-draft1/TEST_REQUIREMENTS.md) §§1, 3, 9, [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §§1, 3.4, [tools/verify_vectors.py](../tacr-v1-draft1/tools/verify_vectors.py) main, type-4 and invalid-fixture branches, [VALIDATION_REPORT.md](../tacr-v1-draft1/VALIDATION_REPORT.md) Results
- **Issue.** The generator and verifier share key expectations and a SHA provider. In the positive type-4 branch the verifier tests width and unused bits but never tests that at least one bit is set. It validates draft structure, not exact rejection stages and not contextual behavior.
- **Normative requirements.** Valid REQUEST_DATA has a nonempty selection. Negative fixtures exercise specific constraints; freeze requires independent implementation qualification.
- **Reproduction.** In an in-memory copy of positive request_0, replace the payload with 00, replace decoded indexes with an empty list, and recompute CRC. The verifier’s type-4 predicates all hold; current checked-in positive data is correct and generator --check would identify drift.
- **Expected behavior.** An independent verifier refuses a supposedly positive all-zero request and checks the intended reason for targeted negative cases.
- **Draft behavior.** The positive-branch assertion accepts a semantically invalid sample. Error-stage classification for the structural cases is only used to decide which fixtures to run.
- **Consequences.** A future generator/verifier pair could agree on bad golden data. Current package results remain valid within their stated scope.
- **Recommended correction.** Add nonempty positive mask checks, known transfer budget and frame shape checks for all relevant types, and require a single intended failing predicate for isolated negatives. Independently regenerate semantic expectations from object bytes and add context-level tests outside the fixture verifier.
- **Alternative.** Keep the fixture verifier structurally limited and label that scope, while routing semantic verification through an independent qualification harness.
- **Implementation complexity.** Small script changes and a mutation-test case. No change to production protocol.
- **Required regression tests.** In-memory all-zero positive-frame substitution with valid CRC; short, trailing, high-bit, and bad budget mutations; intentional negative label mismatch.

### Informational (1)

#### TACR-016 — Fixed pagination scaffolding has a measurable current cost

- **Confidence.** Open design question
- **Affected sections.** [WIRE_FORMAT.md](../tacr-v1-draft1/WIRE_FORMAT.md) §§3.1, 3.6, [RESOURCE_LIMITS.md](../tacr-v1-draft1/RESOURCE_LIMITS.md) V1 capacity, [FUTURE_EXTENSIONS.md](../tacr-v1-draft1/FUTURE_EXTENSIONS.md) Manifest pagination
- **Issue.** V1 serializes zero start and fixed count in both lists despite forbidding subsets and requiring a different version for changed semantics.
- **Normative requirements.** Ordinary start is zero and count agrees with N. Recovery start is zero and count is known from the retained layout.
- **Reproduction.** For a one-chunk original draft at B=96, both list forms are legal. Their 8-byte fixed pairs occupy 16 bytes across the ordinary and exceptional responses and add shape checks.
- **Expected behavior.** If retained, each field has one canonical value and is validated. If removed before freeze, all peers apply the revised shape.
- **Draft behavior.** The fields are unambiguous but promise no V1 extension compatibility.
- **Consequences.** Minor wire and qualification overhead; choosing otherwise affects the provisional wire format.
- **Recommended correction.** Optional before freeze: omit both fixed pairs, deriving ordinary and recovery list size from N. Recalculate lengths, minima and tests together with any recovery strong-check change.
- **Alternative.** Keep the current fields as a defensive count check, and defer the omission indefinitely once deployed.
- **Implementation complexity.** Fewer scalar checks and 8 bytes saved per list, at the expense of fixture churn and a wire decision now.
- **Required regression tests.** Regenerate all manifests and cap boundaries under the selected shape, including extra or missing entries and attempted old-format frames.

## Recommended corrections and unresolved choices

Resolve completion binding, recovery list integrity and exact offer identity before independent full protocol implementation. Fix the budget conflict predicate, output handoff lifetime, work/selection fairness and adapter restore/cleanup semantics in the same revision. Roll new wire checks and capacities into one provisional draft and regenerate fixtures as part of that change. The consolidated replacement rules specify a compatible set of choices for review. [Proposed changes](PROPOSED_SPEC_CHANGES.md)

Two independent teams would still need to agree which pending offer was admitted, whether to fail on a conflict larger than retained B, whether to hand out queued output after phase changes, how to discover newly selectable work after restore, which bounded work contract to expose and how local policy treats temporarily unserviceable records. Optional late ACK processing is already a declared local policy. Physical durability, per-profile fairness and recovery under actual adapter faults remain to be measured in implementations. The optional fixed-field omission is a wire design choice, with no bearing on current correctness.

## Audit limitations

The audit used local arithmetic, source inspection, codec probes, deterministic fault orderings and small state abstractions. It did not observe real device failure modes, benchmark an embedded profile, run interoperability between two engines or test external link framing. Verification of external design-reference documents and novelty were outside this local audit. Probability of accidental occurrences and the C/Rust/JVM behavior of specific storage providers were not measured. The CRC-preserving counterexamples establish possibility and consequence, without inferring frequency.

## Final recommendation

**Requires substantial specification corrections before implementation.** Two reproducible wire-path defects and several underdefined state and durability contracts warrant revising Draft 1 before it becomes the target of full independent implementations. The generic reconstruction boundary and capacity model are suitable foundations for that revision.

**Do not freeze Draft 1.** After the revision, require the package’s independent bidirectional interoperability gate and real persistent-adapter fault testing, with exact wire fixtures and explicit tests for the resolved ambiguities. Independent low-level prototype work can proceed against the parts whose contracts are already stable enough to exercise.
