# Transfer lifecycle (normative)

Serialize transitions by local key (context, transfer ID). A context is
the application's local routing and isolation handle. Handoff means returning
a frame to the application. A terminal record retains recognition after
active work stops. Sealed storage is closed to engine writes.
A job or pending output belongs to its originating local incarnation,
including across expiration and purge. Check that its role, incarnation
and phase still permit the action at handoff or asynchronous commit.
Discard superseded work. Once handed off, a frame may still arrive late.

## 1. Sender

| State | Input/action | Effect |
|---|---|---|
| PREPARING | Local preparation | Read immutable source, compute whole SHA and chunk CRCs. Commit source binding and manifest before OFFERED. Ignore wire input. |
| OFFERED | Entry, explicit retry or valid REQUEST_MANIFEST | Schedule the immutable MANIFEST. |
| OFFERED | Valid REQUEST_DATA | OR requested bits into pending work. No DATA can be handed out except for a pending bit set by a valid request. |
| OFFERED | Pull pending DATA | Select fairly, verify source length and chunk CRC, hand off and clear the bit. A later request may set it again. |
| OFFERED | REQUEST_RECOVERY | Schedule cached RECOVERY_MANIFEST or coalesce with generation. |
| OFFERED | Valid COMPLETE | Commit SENT_COMPLETE, discard active jobs and pending output, schedule ACK and allow source release. |
| SENT_COMPLETE | Valid duplicate COMPLETE | Schedule ACK from retained M and B, without source. |
| FAILED / ABANDONED | Any input | No reply or mutation. |

Other inputs are ignored. Select pending DATA so that every continuously
pending index is handed off within finitely many eligible pulls under
continued service, even if earlier indexes are repeatedly requested.
A cursor starting after the last handed-off index and wrapping over N
satisfies this rule for DATA pulls. Each continuously eligible pending
control type and DATA MUST receive handoff within finitely many eligible
pulls, even when other work is re-raised before every pull. For example,
round-robin service among MANIFEST, cached RECOVERY_MANIFEST and DATA,
skipping empty classes, can be combined with the DATA cursor. Document the
service bound under continued pulls. Pulls and resumable jobs may be
serviced separately. Pending state may be volatile. A handoff does not establish
delivery. No transport receipt callback is required.

Generate recovery hashes in chunk order in one bounded-buffer pass over
the exact source. In that pass MUST compare its length, each chunk CRC and
the whole-object SHA-256 against the original manifest. Detectable source
changes are terminal SOURCE_CHANGED. Publish no partial or inconsistent
list. Cache the completed list or encoded frame until leaving OFFERED.
Repeated requests reuse it and use bounded coalesced output. Cache may
survive restart. Without a cache, regenerate on demand once per resumed
incarnation. A retryable I/O failure pauses the job and only explicit
application resumption can retry it. Wire requests cannot restart a paused
generation. See storage for source lifetime and error semantics.

## 2. Admission

For a valid MANIFEST at an unknown key that passes local offer limits
including the declared B requirement in RESOURCE_LIMITS, keep a bounded,
volatile pending offer containing the exact immutable manifest (or a stable
exact-content reference), with a local handle unique per pending incarnation. Report it
to the application. No other frame creates a transfer. Before acceptance
discard all DATA and completion-related input. If the application knows
an expected ID it MAY explicitly request that manifest with bounded
work. Sender retry recovers a lost offer even if the receiver lacks the ID.

An identical repeated pending offer reuses its handle, creates no second
notification and does not renew its deadline. A different valid manifest
at the same pending key is reported as a local conflict and leaves the
original handle and bytes unchanged. Incoming MANIFEST at a sender key
is a role collision and leaves the sender unchanged. The application may
reject or expire a pending offer. Retire its handle on rejection, expiry,
successful acceptance or restart. An explicit policy may retain a
rejection record to suppress subsequent offers.

Accept MUST take the exact live handle inspected by the application,
recheck policy and resources, reserve a destination and commit accepted
manifest, destination and zeroed validated bitmap V as a single logical
transition. An expired, superseded or missing handle fails as stale,
including if an identical or different offer subsequently appears under
the same ID. It does not install deferred admission. A transient resource
failure may leave the original handle eligible for a later explicit retry.
Auto-admission is an application policy applying this same operation.

## 3. Receiver

### Progress and data

In RECEIVING or REPAIR, expose every missing index (the complement of
durable V within N). The application can select one, several or all.
Default retry selects all missing. An explicitly configured custom policy
must select new holes as needed and must eventually request each index
remaining missing. At handoff, intersect pending selection with the current missing set in
the same receiving phase. Do not add app-unselected bits. An empty selection
emits no frame. Missing work must be observable on acceptance, on restore,
after a committed invalidation, and as the validated set changes.
A query is sufficient. Sending a request needs no durable mutation.

Only RECEIVING and REPAIR accept DATA. Require a valid frame, exact
index and length, and a missing chunk. Validated duplicates never
overwrite bytes. In RECEIVING check expected CRC. In REPAIR require
both expected SHA and CRC. A SHA match with CRC mismatch is a metadata
inconsistency and fails the transfer. Other invalid chunk bytes leave V
unchanged. No individual request authorization is retained or enforced by
the receiver. Delayed DATA for a current missing slot is eligible for the
current phase checks. Sender behavior remains receiver-driven.

Publish V only after stored bytes are durable. When all bits are set
(including N=0), enter VERIFY_NORMAL or VERIFY_REPAIR as appropriate.
Both jobs read exactly L bytes, in order, with writes excluded. On a
matching whole SHA seal storage and commit VERIFIED, then expose output
and schedule COMPLETE. Initial mismatch commits WAIT_RECOVERY and
schedules REQUEST_RECOVERY. Repair mismatch fails with
INTEGRITY_INCONSISTENCY. Incoming DATA cannot change bytes during any
verification, recovery scan, or wait for the recovery list.

### Recovery

WAIT_RECOVERY is sufficient authorization for the first valid
RECOVERY_MANIFEST. On receipt commit its validated contents and SCAN_RECOVERY together. Retry in
WAIT_RECOVERY sends REQUEST_RECOVERY without changing durable state.
During the scan, compare each chunk still marked in V with its expected SHA and CRC. Leave any already invalidated bits clear.
SHA match with CRC mismatch fails as inconsistent metadata. A SHA
mismatch marks the chunk for invalidation irrespective of CRC. Publish the invalidated V bits and the successor phase using the
checkpoint ordering in STORAGE_AND_PERSISTENCE §3. Enter REPAIR if bits
are missing, otherwise enter VERIFY_REPAIR. Repeat the read-only scan after interruption if the new
checkpoint was never committed. A valid identical recovery list in
SCAN_RECOVERY, REPAIR or VERIFY_REPAIR is ignored. A fully valid different
list in these phases fails with RECOVERY_CONFLICT. Ignore the list in all
other phases except WAIT_RECOVERY. At most one recovery phase is allowed.

### Duplicate offers and completion

For an accepted active receiver, compare M for a fully valid MANIFEST
(as defined in WIRE_FORMAT §4). An identical offer preserves phase and
progress. A different valid offer fails as MANIFEST_CONFLICT without
replacing the original. SHA-256 equality is used as canonical content
equality. In VERIFIED or VERIFIED_UNCONFIRMED_EXPIRED, a valid identical
MANIFEST MUST schedule one coalesced COMPLETE. In CONFIRMED, it MAY do so.
Other manifests cannot downgrade a verified record. FAILED and
ABANDONED records drop all wire input.

A valid COMPLETE_ACK in VERIFIED or VERIFIED_UNCONFIRMED_EXPIRED commits
CONFIRMED and discards queued COMPLETE. CONFIRMED ignores duplicate ACK. VERIFIED retries COMPLETE until
confirmation or local expiry. Expired and confirmed records have no active
confirmation retry. Replies to identical offers use retained metadata
without reopening storage or exposing output again. Verified success is historical once
committed, even if confirmation expires or output is moved or lost.

## 4. Scheduling, progress and termination

The application owns pacing, retry timing, finite active lifetime, finite
confirmation wait and finite terminal retention. It may explicitly extend
a window. Restore configured deadlines or explicitly reapply app policy.
For inactivity, expose committed progress (a newly validated chunk or
a forward phase/terminal transition). Invalid input, duplicate traffic,
output handoff and repeated local computation do not count. Applications
may observe progress through status queries or events.

| State | Explicit retry or continuation |
|---|---|
| OFFERED | Reoffer, and continue pending eligible work. |
| RECEIVING / REPAIR | Request current missing work under the active selection policy. |
| WAIT_RECOVERY | Resend REQUEST_RECOVERY. |
| PREPARING / VERIFY_NORMAL / SCAN_RECOVERY / VERIFY_REPAIR | Resume bounded local work. |
| VERIFIED | Resend COMPLETE. |
| Other states | No required retry output. |

Conditional liveness requires the application to service each transfer
and direction fairly, continue pulling pending work and retrying each
outstanding obligation while live, and provide compatible delivery,
resources and adapter availability. Every necessary request and response
must eventually be delivered for its specific outstanding obligation,
including completion and acknowledgment. Each local job must finish between
interruptions or make checkpointed progress. These conditions must hold
before active and confirmation deadlines and while required terminal
records remain retained. Under those assumptions and an immutable
available source, the finite set of holes, one recovery phase and terminal
handshake give eventual progress. Duplicate traffic alone cannot sustain
a transfer indefinitely.

Expire or cancel active preparation, send or receive work by committing
ABANDONED with TIMEOUT or CANCELLED. For a pending offer retire the
handle. For VERIFIED commit VERIFIED_UNCONFIRMED_EXPIRED with the reason
and discard queued active retries. On CONFIRMED or SENT_COMPLETE,
expiration and cancellation leave success unchanged. FAILED and
ABANDONED are already terminal. Purge requires a retained terminal
record and either completed cleanup or an independent durable cleanup
obligation. It removes recognition and pending response work. An old
MANIFEST can then be a fresh candidate. Applications needing replay
recognition after purge must keep their own history. Transfer IDs must
not be intentionally reused.

Local outcomes must distinguish at least resource/policy refusal,
stale offer, manifest/recovery conflict, integrity inconsistency, source
change, fatal I/O, cancel and timeout. Names are local API choices. Timeouts
and failures convey local outcomes only. There is no wire error response.
