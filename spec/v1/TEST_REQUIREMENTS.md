# Testing and qualification requirements (normative)

Implementations MUST pass applicable cases in a deterministic in-memory
message simulator and with a persistent adapter. The tests MUST demonstrate
that unverified output is never reported as success, DATA is only emitted
upon a valid request, receiver DATA acceptance follows admission, state is
preserved across interruption, and resources remain bounded. Record the
implementation, specification and fixture revisions, seed, platform, storage
guarantees, quotas and results. Constrained implementations MAY reject
fixtures outside their documented capabilities and MUST test their own
limits and a shared peer profile separately.

## 1. Fixture interpretation

Consume the [fixture schemas](test-vectors/README.md) and exact encoded bytes.
The package verifier checks math, exact wire assertions and the named invalid
predicates or required rejection checks for their given contexts. Lifecycle traces are directed inputs
for qualification. Run them using each implementation and claimed adapter.
Do not change expected bytes to fit an implementation. Report any fixture conflict against the governing normative document.
Capture failures with the exact spec revision, fixture, environment and
relevant trace.

## 2. Generic primitive tests (independent of V1)

Test L=0, 1, C-1, C, C+1, exact multiples, partial tail, C=1, odd/non-power-of-two, C>L, representable maximums, negative/zero C, invalid indexes, checked range arithmetic and native signed conversions. Include layouts with > V1 Ncap or Lcap; math must succeed even when V1 admission rejects. Generate randomized positive lengths and sizes with reproducible seed; check partition disjointness/coverage, exact reconstruction, no allocation proportional to L for math-only tests. Test source/destination views at nonzero base, bounds overflow, short reads/writes, no intermediate copy. Check incremental CRC/SHA across different splits; empty and known vectors. Test generic reconstruction accepting caller-supplied valid chunks in arbitrary order without V1 request tracking or wire headers.

## 3. Codec and capacity

Encode and decode all eight types; byte-for-byte match golden vectors, big-endian fields, LSB-first bitmap, exact frame CRC, final partial length and empty manifest. Reject truncation at every field boundary, extra bytes, bad magic, unknown version/type, reserved bits, false lengths, invalid CRC, a payload length inconsistent with the N derived from L and C (including missing or extra CRC entries), B too small, C=0, overflowing lengths, inconsistent empty digest, bitmap high bits, all-zero request, invalid index, incorrect chunk length, wrong COMPLETE and ACK tags and invalid recovery list length. Test both ordinary and exceptional manifest capacity: exactly fitting, one byte too small, ordinary-dominated small sizes, recovery-dominated large sizes, B larger than C+36, B at local maximum, C near wire maximum (math only), N and L at representation limits, impossible L, tight-profile binary search, policy rejection independently of mathematical feasibility. Malformed/unknown input MUST NOT create destination, pending work, auto replies or deadline extension. Before list copy or object allocation, test the SHA input bound, the
division-based encoded entry count check and the ordinary and recovery
budget checks with large decoded lengths. Test admission and restore with
a cap between the largest possible frame and B, at B, and below both.
Check that the same candidate remains eligible for known-key conflict
classification if its actual frame fits the cap and its own wire layout is
valid.

## 4. Normal protocol and scheduling

* Empty accepted object verifies and completes without REQUEST_DATA; rejected offer never completes.
* One chunk, many chunks, non-power-of-two chunk sizes, last short chunk, manifest at budget; receiver requests all, one at a time, and disjoint arbitrary subsets. Sender emits no DATA before request; zero bits do not cancel previously pending work. Receiver discards DATA before admission. After admission validate missing DATA against current phase metadata even without local request history; unknown DATA produces no manifest request. App can solicit a known missing ID explicitly. Verify lost first offer recovered by reoffer.
* Inject loss, duplicate, corruption and reorder separately for each of the eight types, plus random combinations, including lost handoff and retransmitted requests after original response arrives. At least one valid delivery eventually for each outstanding obligation. Confirm no progress resets on identical MANIFEST; conflicting valid active manifest fails; terminal conflict cannot downgrade success. Test wrong role/context/ID, multiple simultaneous transfers, concurrent same-content sends by one originator to different receivers
with distinct IDs, attempted duplicate local allocation across contexts,
independent originators using the same ID under distinct contexts and
collision of local roles.
* Repeat full transfer with a different simulated transport midstream, keeping same context. No restart or duplicate acceptance. Demonstrate one message budget invariant; incompatible smaller transport must be handled externally or paused, not resized.
* Stress duplicate bitmap requests: bounded pending flags/bitmap, no per-request unbounded queue; duplicate DATA never overwrites validated bytes. Test output pulling one frame at a time, pacing and fairness across transfers, interrupted hashing jobs and bounded memory. Re-raise MANIFEST before
each pull with DATA continuously pending, and keep each ready control type
pending under sustained DATA and control re-requests. Verify progress within
the implementation's documented service bound. Test sender retry without pending DATA; it only reoffers. On receiver retry with no prior requests, the default selects current holes. Custom subset selection remains application-controlled.

## 5. Exceptional recovery

Use the supplied equal-length, same-CRC fixture pair. Verify the frame CRC also remains equal when only the chunk bytes change. Ordinary chunk verification MUST pass; final SHA MUST fail; no output/COMPLETE. Request recovery; deliver full valid list; clear precisely mismatched V bits; request replacement; verify SHA and CRC; final SHA matches, success. Test multiple mismatches, loss/dup/reorder of recovery request/list, duplicate old collision DATA regardless of request history (must fail stronger check), recovery response before WAIT_RECOVERY ignored, recovery list conflict, SHA match with inconsistent ordinary CRC, all per-chunk SHA match but final digest mismatch, repeat final failure (terminal, no new recovery), data changed during scan prohibited. Storage corruption after durable write should trigger recovery if readable; fatal IO must not masquerade as a digest mismatch. Verify repair does not reset to ordinary on restore. Run recovery with sender and receiver hashing concurrently if implementation supports incremental jobs. Corruption fixture intentionally exercises accidental CRC collision, not a security claim.

## 6. Persistence and terminal lifecycle

For persistent adapter inject crash/kill before and after every externally observable durable boundary in STORAGE_AND_PERSISTENCE, especially: sender manifest commit/offer, receiver admission, chunk write/barrier/bit commit, final verification/status/COMPLETE, recovery list/scan invalidation, sender COMPLETE/tombstone/ACK/source release, receiver ACK/status, timeout/cancel/tombstone and purge. Simulate restart of each side and both sides. After restore retry to completion where source and storage remain available. Verify no validated bit before bytes are durable; orphan writes may retransmit; no source release before sender terminal success or explicit abandonment; no successful output before receiver commit. Test source mutation/short read/storage full/write or barrier failure, malformed persistent record, missing destination, sealed output ownership transfer. Test storage against the documented adapter failure model.
With a non-isolating adapter that has no known write-impact range, inject
torn-neighbor writes in ordinary receive and repair. Verify readback of all
V-set chunks, a durable conservative checkpoint before processing resumes,
and replacement using the governing checks. Exercise VERIFY_NORMAL and
VERIFY_REPAIR, WAIT_RECOVERY and SCAN_RECOVERY with holes. Interrupt
revalidation and its checkpoint. On ordered scan invalidation, crash
between clear batches and before the repair phase commit; restore
SCAN_RECOVERY and resume without accepting DATA until the phase commits.
Distinguish process restart from physical storage durability evidence.

Test exact pending-offer races, phase-bound output at handoff, resource reductions on restart, write isolation across neighboring chunks and replay-safe storage cleanup. Test lost COMPLETE, lost ACK after source deletion, sender restart with terminal record, receiver restart after verified but before ACK, duplicate MANIFEST in VERIFIED, VERIFIED_UNCONFIRMED_EXPIRED and CONFIRMED, late wrong digest, expiry of active transfer, expiration of confirmation only, late ACK during retained expiration, local cancellation and late frames, explicit purge and documented lost recognition. Retention and timeouts driven by fake app clock; no internal wall clock. Invalid messages do not extend deadlines. App retry and timeout independently testable. Permanent loss results in bounded local abandonment, not false success. No exactly-once external side-effect claim.

## 7. Fault and resource testing

Fuzz codec with arbitrary bounded byte arrays, valid CRC with malicious field values, corrupt persisted metadata, huge declared lengths, high concurrency, repeated offer and requests. Assert no panic/uncaught memory error, uncontrolled allocation, integer wrap, out-of-range IO, or unbounded response. Measure peak memory relative to B and metadata/IO budgets (not full L), bounded outgoing queue and file storage quotas; test at just below/at/above each configured limit. Inject storage faults and ensure progress remains honest. Verify no source/destination range escapes. Run property tests with mixed losses, reorder, dup, pauses, corruption and restarts; maintain fairness and finite eventual successful delivery after fault period. Suggested minimum 1,000 reproducible small randomized runs per implementation; report seeds and failures. This count is guidance, not a substitute for directed coverage.

## 8. Interoperability and performance gate

At least two independently developed implementations in different languages MUST use the exact checked-in encoding vectors and interoperate over wire frames in both directions; include empty, odd C, partial tail, receiver subsets, loss/restart, recovery collision, terminal ACK loss and distinct local storage mechanisms. Compare output bytes independently and final SHA. Use the general-purpose baseline and document any narrower constrained profile. Exchange real frames, not shared internal state or translated objects. Test one external adapter per intended application separately; do not infer transport suitability from simulated tests.

Benchmark on intended lower-end platform (Galaxy S7 or equivalent if available): normal CRC, whole SHA, per-chunk SHA, file-backed IO, peak RAM, elapsed CPU/wall time, battery/thermal effects if practical. Use 100 MiB, 1 GiB and 4 GiB if storage and policy permit; for sizes outside current configured profile benchmark generic functions independently. Force same-CRC wrong bytes to exercise rare path; random bit flips only test ordinary path. Compare normal/recovery cost and report actual device/configuration. Benchmarking is not a wire-conformance requirement and no throughput target is mandated.

## 9. Freeze criteria

Specification freeze requires independent review, compliance with the
normative requirements, passing directed and randomized qualification,
persistent restart and durability evidence for claimed adapters, verified
fixtures for the final draft, and bidirectional interoperability between
at least two independent implementations in different languages. Document
actual implementation limits and the scope of the adapter evidence.
