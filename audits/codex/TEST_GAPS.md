# Test gaps and proposed conformance cases

The supplied qualification document has broad requirements. These gaps distinguish absent checked-in evidence from contracts that need a precise case and expected outcome. Rows tagged with a finding should target the corrected rule once adopted. The audit fixtures preserve Draft 1 bytes for comparison.

| Test | Requirement exercised | Expected result |
|---|---|---|
| T01 Same digest, distinct IDs, one context, terminal ID corruption at same CRC | Assertion and type binding, TACR-001 | Unaltered A messages operate on A; altered COMPLETE cannot release B’s source and altered ACK cannot confirm B. |
| T02 Poisoned RECOVERY_MANIFEST with identical CRC, then valid retry | Recovery integrity, TACR-002 | No bad list or invalidation persists. Correct list accepted, only actual collision chunk re-requested. |
| T03 Offer change or eviction before app admission | Exact scoped admission, TACR-003 | Accept the reviewed offer or return stale. Reject wrong context/role and duplicate acceptance. |
| T04 Conflicting manifest own B vs retained B, at local cap and cap+1 | Validity and terminal conflict, TACR-004 | Apply one specified predicate across decoders. Malformed/over-local frames ignored; terminal success unchanged. |
| T05 Crash before first request and after repair V/A invalidation | Durable A and selection, TACR-005 | Retry with no selection reports fresh work. After app selection, valid DATA commits and old colliding DATA fails SHA. |
| T06 Mixed checkpoint generations and partial journal replay | Phase and byte durability, TACR-006 | Restore a canonical checkpoint or report corruption. No phase downgrade or premature success. |
| T07 Resume cleanup, purge, path reuse and snapshot ownership | Release and handoff, TACR-007 | Release original allocation only; ACK possible after deleting source; published receiver bytes survive purge. |
| T08 Index and control-job starvation | Fairness and retained windows, TACR-008 | Higher indexes receive service despite duplicate low retries; correct local expiry when windows close. |
| T09 Delayed pull, cancelled work and purged incarnation | Scheduling and handoff, TACR-009 | Now-valid index omitted; stale queued frames dropped; already handed-off frames processed according to current state. |
| T10 Duplicate REQUEST_RECOVERY across handoffs and restart | Full-source work limit, TACR-010 | One successful list generation per active incarnation if cache rule adopted; later requests coalesce or reuse. |
| T11 Work-step quota, maximum frame and IO blocking | Processing bounds, TACR-011 | Work yields at documented units and cancels safely; oversized input excluded before untrusted allocation. |
| T12 Restart with smaller engine B cap or aggregate quota | Local policy vs retained B, TACR-012 | Visible policy pause or failure; no resize, silent eviction or indefinitely stalled active status. |
| T13 Flash or other non-filesystem adapter | Abstract storage, TACR-013 | Positional bounds, barrier, restart and publication checks pass under equivalent guarantees. |
| T14 Sender layout and receiver request selection | Immutable C, TACR-014 | C exists before first offer and cannot be rewritten by receiver acceptance. |
| T15 Substitute all-zero mask into positive wire fixture with recomputed CRC | Verifier semantics, TACR-015 | Positive checker rejects; targeted negative tests check exact failure reason. |
| T16 Remove reserved fields in a new provisional profile, if adopted | Canonical wire, TACR-016 | New profile accepts only its own exact layout, with all caps recalculated. |

## Additional qualification needed

- **Exact boundaries.** Exercise N=0,1,7,8,9 and maximum admissible, B=95/96/103/104 draft transitions, actual versus nominal tail sizes, signed overflow, max C/L/P and one byte below recovery capacity. Validate partitions, no gaps/overlap, and generic layouts past V1 caps without proportional allocations. Include storage offsets, base+offset overflow and short IO.
- **Malformed frames.** Truncate every type across each field and append bytes, including valid-CRC shape mutations. Cover final-byte padding, all-zero requests, distinct IDs, same ID in distinct contexts, legal zero ID, unknown type/version/reserved and inappropriate phase. Assert no durable mutation, automatic reply, quota leak or timer extension. Include declared vs retained B and malformed restored state.
- **Recovery matrix.** Inject list before authorization, repeated identical and valid conflicting list, several mismatches, SHA-match/CRC inconsistency, storage corruption on repair restore, collision DATA before and after reauthorization. Matching per-chunk SHA with mismatched whole SHA must fail after one final verification. No malformed or duplicate list starts a second phase.
- **Crash injection.** Cut at prepare/checkpoint, staging/acceptance, selection/A/handoff, partial write/barrier/V, hash/seal/status/output, recovery flag/list/scan/V-A, repair commit/hash, COMPLETE/tombstone/release/ACK, ACK/confirmation, cancellation/expiry and purge/cleanup. Use process and device fault boundaries on every claimed persistent adapter. Assert premature success is impossible and retries resume under the intact contract.
- **Retry and transport.** Drop, duplicate and delay individual types in both directions; combine randomized restarts, work pauses and reordering. Include lost first MANIFEST, loss after handoff, overlapping bitmap subsets and delivery of each needed response. Change paths with the same context and frame budget; an undersized path pauses or frames externally.
- **Quotas.** Run repeated offers, unknown IDs, valid recovery repeats, simultaneous opposite transfers, deployment cap changes, metadata/cache/staging exhaustion and transient storage failure. Assert quotas bound work, reservations and memory, refuse new work safely and recover releases after cleanup.
- **Terminal.** Lose COMPLETE and ACK independently; retry after source deletion and both sides restart, expire confirmation, exercise optional late ACK and duplicate offers, then purge and deliver old frames. Verified status stays true; no recognition is promised after purge. Test duplicate or stale terminal input to wrong transfer/role.
- **Independent freeze gate.** Exchange real canonical frames in both directions between two independent implementations, with different storage mechanisms and exact byte comparison. Run directed, randomized, fault injection and adapter evidence separately. Report a common profile and independent per-platform capacity limits.

The executable audit models supply selected structural and ordering evidence, while the above cases require a qualifying implementation and adapter harness.
