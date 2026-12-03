# Storage and persistence (normative)

## 1. Adapter contract

Use checked bounded ranges over an exact logical length and support
incremental I/O. A view must enforce translated bounds, ownership and
isolation even if it shares a backing object. Unwritten bytes are not
validated progress. Sender source is pinned, snapshotted or contractually
immutable throughout active work and must reopen with the same identity
after restart. Receiver destination is private until sealed. External
writes during receive or verification violate the adapter contract.

An interrupted or failed write must leave other committed ranges intact,
or the adapter must recover them or identify the entire set of potentially
affected ranges before use. Clear affected progress conservatively in the
same recovered checkpoint and recheck or refill under the governing phase.
In ordinary receive return to RECEIVING if holes are found. In repair return
to REPAIR using the retained recovery list. In WAIT_RECOVERY or SCAN_RECOVERY
clear affected V bits without leaving the recovery phase. The scan skips
already invalidated indexes. An adapter unable to prove isolation or identify
every affected range must provide a recoverable isolation mechanism
or fail the transfer safely. Report post-verification storage loss
separately from historical completion.

Both roles may pause on explicitly retryable I/O or resource unavailability.
Resume only by application action, preserving durable invariants. Fatal I/O
ends active work. Detectable source identity, length or CRC or whole
SHA mismatch during sender checks is SOURCE_CHANGED. An exact-read
failure due to a known shortened source is a length mismatch.
An unavailable source may be restored only with the original binding.

## 2. Persistent records

Sender active records retain key/role, immutable manifest including M,
stable source reference, status and timing metadata or app policy
reference. Pending output, cursors and the recovery cache can be volatile.
Sender terminal success retains key/role, M, B and terminal status/retention.

Receiver active records retain key/role, immutable manifest including M,
stable destination reference, durable validated bitmap V, phase and
timing metadata or policy reference. After list acceptance also retain its
ordered hashes and identity. V has exactly N defined bits with unused high bits zero. Verify
and scan jobs may restart from a prior committed checkpoint. There is no
persisted request authorization. A verified record retains key/role, M, B,
whole digest, sealed destination reference or durable application handoff
record, verified/confirmed and expiration state, and retention policy.
Terminal failure and abandonment retain key/role, reason and retention.
A terminal record also retains any engine-owned cleanup obligation until
completed or transferred to a durable cleanup journal.

## 3. Commit ordering

1. Before an offer or DATA, commit sender manifest and stable source
   binding. Before acceptance becomes observable, commit exact manifest
   and destination reservation with initial phase/progress. Use recoverable
   staging for allocations outside the state transaction.
2. Commit exact bytes and logical length durably before publishing the
   validated bit or publish both atomically. A crash before progress commit
   permits redundant retransmission. A failed durability barrier cannot
   publish V. Batching follows the same order.
3. Publish a recovery transition as a checkpoint of phase, applicable
   integrity metadata and conservative progress. The first recovery list
   and SCAN_RECOVERY publish together. Scan results become visible only
   when recovery phase and invalidations publish together. A crash
   cannot restore repair checks with ordinary-only validated progress.
4. Ensure exact durable object, matching final SHA and durable seal before
   committing VERIFIED or use one atomic seal/status transaction. Do not
   expose successful output or hand off COMPLETE until the commit. A
   seal interrupted before status publication must permit a safe retry
   or recoverable final publication. A separate external publication
   requires a recoverable handoff and idempotent app effects.
5. Commit SENT_COMPLETE before ACK or release of its source binding.
   Commit CONFIRMED before reporting it. Commit local terminal
   cancellation, expiry or failure before releasing active storage.
   Retried completion after restart uses only retained terminal metadata.

The normative contract is recoverable atomic publication, achievable with
transactions, a journal or equivalent replay. An adapter must document its
failure model and barriers. Buffered flush alone may lack durability.
Adapter read validation and checkpoint verification are local, with no
storage-specific wire representation.

## 4. Restore and ownership

Validate record version, key, bounded scalar values, phase, bitmap and hash
metadata, and reopen exact storage as applicable. Check ordered durability
invariants before exposing status or work. Malformed local records fail
closed. Resume verification/scan when their result lacks a checkpoint.
Optional revalidation can clear suspect normal progress or repair progress
using the governing checks. It must preserve the recovery phase and
metadata. Verified outcome remains queryable after handoff without asserting
that output is still available. The application must provide fresh admission
and reschedule outstanding work after restart as appropriate.

The application owns any source or destination it supplies as
application-owned. The engine releases references or emits cleanup
eligibility and must not delete those objects. Engine-owned staging and
output have durable ownership until release or documented durable handoff.
Record engine-owned cleanup before deletion, make it replayable and
idempotent, and disambiguate storage incarnation so repeated deletion
cannot target a replacement. Reconcile unfinished staging allocations on
restore. Neither ACK nor expiration alone deletes verified output.
Quota and retention policy must account for pending cleanup.
