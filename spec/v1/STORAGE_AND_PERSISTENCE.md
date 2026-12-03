# Storage and persistence (normative)

## 1. Adapter contract

Use checked bounded ranges over an exact logical length and support
incremental I/O. A view must enforce translated bounds, ownership and
isolation even if it shares a backing object. Unwritten bytes are not
validated progress. Sender source is pinned, snapshotted or contractually
immutable throughout active work and must reopen with the same identity
after restart. Receiver destination is private until sealed. External
writes during receive or verification violate the adapter contract.

An adapter MUST document whether interrupted or failed writes can affect
other committed ranges under its stated failure model. Following a failed
write or an unclean restart, the receiver MUST apply the restore procedure
in §4 whenever the integrity of a previously validated range is uncertain.
An adapter may establish integrity through write isolation or recovery of
the original bytes. Otherwise the receiver can clear known affected bits or
revalidate stored bytes. The procedure does not require a write-intent
record. Report post-verification storage loss separately from historical
completion.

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
   and SCAN_RECOVERY MUST publish together. Scan invalidations and the
   successor phase may publish atomically. Alternatively, durably clear
   all invalidated bits before committing REPAIR or VERIFY_REPAIR.
   A crash between clear batches leaves SCAN_RECOVERY read-only and
   restartable. The scan MUST skip already cleared bits. Repair MUST NOT
   commit before all required clears are durable.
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
metadata, and reopen exact storage as applicable. Malformed local records
fail closed. Resume verification or scanning when their result lacks a
checkpoint.

### Recovering active receiver progress

After a failed write or unclean restart, finish or quiesce any pending writes
before using the destination. Revalidation MUST read from a recoverably
durable state, so a dirty cache cannot hide an interrupted write. For each
V-set chunk whose bytes may have changed and were not restored by the adapter, the receiver MUST clear V
or revalidate the bytes. If the adapter cannot bound the affected ranges,
the receiver MUST revalidate every V-set chunk. Keep the transfer
unavailable for active wire processing, validated progress reporting,
request handoff and completion until this check finishes and the
conservative progress checkpoint is durable. Progress status may indicate
that restore is in progress. Read and verification work MAY run in bounded
steps. Retryable read or durability I/O pauses the check. Fatal failure to
read or commit fails the transfer safely.

While a transfer is unavailable for restore revalidation or is paused,
frames addressed to it MUST NOT change its validated chunk state, hand off
requests, emit replies or count as progress. The receiver MAY discard
them. Liveness then relies on the peer's retransmission after the
application retries; no wire message announces unavailability. One
exception applies to an active receiver paused for resources: it MAY
classify a known-key MANIFEST as Resource limits describes for accepted
receivers. An identical MANIFEST then has no effect, and a different valid
MANIFEST fails the transfer as MANIFEST_CONFLICT (State machine,
Duplicate offers). Alternatively it MAY discard the MANIFEST, and a
conflict is then classified when the transfer is next available. A
MANIFEST for a transfer that is restoring or paused for I/O is discarded.

Revalidate exact logical chunk bytes against CRC-32C in RECEIVING,
VERIFY_NORMAL and WAIT_RECOVERY. In SCAN_RECOVERY, REPAIR and VERIFY_REPAIR
use the retained recovery SHA-256 and ordinary CRC-32C. Clear mismatches as
in the recovery scan, including failure on SHA match with CRC mismatch.
A V-clear chunk stays clear. Durably publish any clears with a resumable
phase before returning to active processing. New holes in VERIFY_NORMAL
return to RECEIVING. New holes in VERIFY_REPAIR return to REPAIR. In
WAIT_RECOVERY and SCAN_RECOVERY keep the phase and any applicable list.
Optional revalidation under a stronger local policy follows the same rules.

Revalidation does not replace the durability barrier before setting V,
the recoverable checkpoint for metadata, or the final whole-object SHA-256
and seal before VERIFIED. It establishes conservative progress after an
interruption. Verified outcome remains queryable after handoff without
asserting current output availability. The application must provide fresh
admission for offers that were pending before restart and reschedule outstanding work after
restart as appropriate.

### Ownership

The application owns any source or destination it supplies as
application-owned. The engine releases references or emits cleanup
eligibility and must not delete those objects. Engine-owned staging and
output have durable ownership until release or documented durable handoff.
Record engine-owned cleanup before deletion, make it replayable and
idempotent, and disambiguate storage incarnation so repeated deletion
cannot target a replacement. Reconcile unfinished staging allocations on
restore. Neither ACK nor expiration alone deletes verified output.
Quota and retention policy must account for pending cleanup.
