# TACR V1 — normative core specification

## 1. Purpose and scope

An object is a finite, immutable, ordered byte sequence, including an empty sequence. A transfer is one sender's attempt to deliver one object to one receiver in an application-selected context. The receiver reconstructs exactly those bytes or does not report verified completion. The same content may be transferred under different transfer identifiers. Multiple independent transfers and both directions MUST be supported subject to quotas (a minimal embedded configuration MAY permit one active transfer).

The engine MUST accept complete incoming protocol messages and expose complete outgoing messages to the application. It MUST NOT open connections, resolve addresses, discover devices, select transports, authenticate peers, encrypt, compress, synchronize files, manage remote filenames, estimate bandwidth, or own a scheduler, clock, or network retry loop. No mandatory runtime, wire serialization framework or shared native library is specified. No network or security library is required by the protocol.

The application provides logical routing context, admission, source/destination storage, scheduling, message delivery, a compatible maximum message budget, and any required authentication/confidentiality. It MUST supply the engine with one message boundary per input. Stream framing, transport fragmentation, external encryption overhead and delivery batching are outside V1. A message may be delayed, duplicated, reordered, corrupted, lost or delivered via a different transport. Eventual bidirectional delivery of repeated valid messages, adequate resources, immutable available source, functioning storage and continued application scheduling are necessary for eventual progress. No upper latency, guaranteed delivery under permanent loss, or exactly-once application side effect is promised.

## 2. Selected model

* Fixed byte chunk length per transfer, arbitrary positive integer length, final chunk may be shorter. Empty object has zero chunks.
* The immutable manifest lists ordered CRC-32C values and whole-object SHA-256. All frames use CRC-32C. Both manifest types and both completion messages also use transfer-bound SHA-256 tags.
* The receiver must explicitly accept the exact offered manifest before receiving DATA. The sender emits DATA only in response to requests. Receiver can request one, several or all missing chunks with a bitmap. Empty accepted object requires no DATA request. These rules belong to V1, not the generic byte reconstruction layer.
* Normal success requires SHA-256 of the complete stored object to equal the manifest digest. Chunk CRCs alone never establish completion.
* On initial whole-object mismatch, request a single complete SHA-256 chunk manifest, compare stored chunks and replace identified mismatches. One recovery phase is permitted, with repeat requests inside that phase. Repaired object requires another whole-object verification. An unrecoverable mismatch is terminal failure, not indefinite restart.
* Both ordinary and recovery manifests MUST each fit in one encoded message within the agreed transfer budget. Fixed logical chunks are indivisible V1 data messages. No pagination, hierarchy or sub-chunk segmentation is implemented.
* Receiver success and sender knowledge of that success are distinct; completion/acknowledgment records survive restart. No EOF message is necessary: manifest length and derived chunk count specify the complete object.

## 3. Identity and security boundary

A transfer ID is 16 bytes. A sender MUST choose a fresh ID for each transfer
it originates across all its contexts, including simultaneous transfers of
identical objects to different receivers and transfers after restart or
purge. Sender-side allocation MUST prevent collisions with its live and
retained originated transfers across contexts, including concurrent
allocations. Use a collision-resistant random source (128 random bits
recommended) or an application-supplied scheme with equivalent uniqueness.
A content-only ID does not meet this requirement. The all-zero value is
legal on wire. No UUID layout is required.

Key state by `(application context, transfer ID)` and enforce a single
local role for that key. On a role collision, reject without replacing
existing state. Context is an opaque local routing and isolation handle.
The application MUST route every message for a transfer to its assigned
context on every transport. Transfer IDs may coincide across independent
originators. Context is local and is excluded from wire tags. If a frame
is misrouted between independent transfers with identical IDs and identical
manifests, their wire tags cannot distinguish them.

No ID, checksum, digest, message, or completion assertion authenticates anyone. An adversary who can change both content and expected digests or forge completion can defeat these guarantees. Integrity guarantees assume the intended manifest and completion assertion are trustworthy and the source is immutable. CRC is for accidental error detection; SHA-256 matching is computational assurance, not an absolute proof. Applications with adversarial channels MUST provide external authenticity/replay protection if they need protection against such attacks. Decoder safety and finite resource limits are required even on unauthenticated inputs.

## 4. Terms and observable guarantees

* **Offered:** sender has a durable source/manifest; receiver has not necessarily accepted.
* **Accepted:** receiver has admitted the manifest and reserved a durable destination and state.
* **Validated chunk:** exact expected length and CRC; in repair, also expected SHA-256. A received bit means the checked bytes were durably committed. Restore or interrupted-write recovery can invalidate that bit before returning the transfer to active service.
* **Verified receiver completion:** all required bytes exist durably, final SHA-256 matches, and completion status is committed. Only now may bytes be made available as successful output. A verified object MUST be sealed against engine writes.
* **Sender completion:** sender accepted a matching COMPLETE, durably recorded it, and may release source. This is knowledge of a receiver assertion, not proof of identity or application consumption.
* **Receiver confirmation:** verified receiver accepted matching COMPLETE_ACK. ACK confirms sender's recorded completion, not that an application consumed the bytes.
* **Failure/abandonment:** local terminal status with reason. No failure/remote cancellation message is defined. Timeout cannot prove that the other side failed; a locally verified object stays verified even if acknowledgment never arrives.

The application MUST NOT be told an incomplete or unverified object completed. A library MUST expose status and progress (at least count of durable valid chunks, total count, and verified/confirmed state). During recovery, progress may decrease as previously accepted chunks are invalidated. Progress does not imply final verification. A receiver MUST expose a stable transfer ID for completion delivery; an application must make its own external side effects idempotent.

## 5. Interface-level responsibilities

Normative semantics, not exact names: create sender transfer; inspect/admit/reject manifest offer; process incoming frame; enumerate all missing indexes and choose/request a subset; pull outgoing frames with bounded work; signal retry; query state/progress; get verified output; locally abandon/expire; restore from durable state; purge retained state explicitly. A durable storage adapter MUST be available for a conforming resumable implementation. Memory-only adapters MAY exist for testing or nonpersistent use but MUST NOT claim crash persistence. The engine MUST serialize transitions for each transfer key and prevent concurrent writes during verification. Application may run multiple independent transfers concurrently.

## 6. Versioning and exclusions

Draft 2 specifies eight V1 message types. Draft 1 and Draft 2 have incompatible encodings under the provisional version octet. Applications testing drafts MUST arrange matching revisions out of band. Unknown versions, types and nonzero reserved fields MUST be rejected without acting on them. No negotiation, optional algorithms, remote cancellation, push mode, fragmentation, page delivery, hierarchy, adaptive boundaries, FEC, deduplication or remote path management. Future versions can change wire behavior without changing generic chunk math and storage. Version 1 peers are not required to understand newer versions. Compatibility with CFDP, BitTorrent or any other protocol is not claimed.
