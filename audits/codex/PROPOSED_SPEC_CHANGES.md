# Proposed TACR V1 specification changes

These proposals are for maintainer review. The required set below assumes the existing start/count fields are retained. Apply any accepted wire changes as a coordinated provisional draft revision and regenerate the fixtures.

## Mandatory corrections before declaring implementation readiness

### Bind terminal assertions to the transfer (TACR-001)

Replace WIRE_FORMAT §3.7’s digest equality rule.

> For COMPLETE and COMPLETE_ACK, construct the canonical 28-octet header with this frame’s type, transfer ID and P=32. The payload MUST equal SHA-256 of exactly that header followed by the 32-octet whole-object SHA-256 from the accepted manifest. The frame CRC is unchanged. Validate by recomputing the expected payload from the retained digest and canonical received header before changing state. Terminal records MUST retain the whole-object digest and B.
>
> The terminal check detects accidental changes to the assertion and its transfer binding. It provides no authentication. The application supplies context; it is not hashed or encoded. A received MANIFEST’s integrity assumption covers its complete canonical content and binding to the intended context and ID. Application authenticity and replay duties remain external.

Message sizes and retry rules stay the same. Old and new draft encodings must be qualified separately.

### Verify the recovery list before committing it (TACR-002)

Replace WIRE_FORMAT §§3.6 and 4’s list-validation rules.

> RECOVERY_MANIFEST payload consists of start u32=0, count u32=N, N ordered raw SHA-256 chunk digests, and a 32-octet recovery check. P=40+32N. The check MUST equal SHA-256 of the exact 28-octet canonical header followed by start/count and the digest list. The check and frame CRC are excluded from its input. The receiver MUST validate the frame CRC, shape, budget, state and applicable authorization, then verify the strong check before list commitment or conflict classification. Invalid checks MUST have no transfer side effects. A different list passing all checks remains a conflict in the existing repair phases.

Use `72+32N` in admission and sizes, `floor((B-72)/32)` in Ncap and `floor((C-36)/32)` in the tight profile. B≥92 still suffices for empty transfer. One chunk first fits at B=104 (tight C=68), and the recovery frame dominates ordinary manifest size for positive N. The minimum-C method still uses Ncap. Plan size with `max(92+4N,72+32N,36+C,32+ceil(N/8),64)`. Update all boundary cases and keep authoritative whole-object verification before publication.

### Bind admission decisions to the reviewed offer (TACR-003)

> The engine MUST assign each surfaced offer an opaque handle for one context, ID and exact canonical manifest. Accept and reject MUST identify that offer. A superseded, expired, purged or consumed handle MUST return stale without committing an alternative. Copies of the identical manifest MAY reuse a live handle. Different bytes MUST NOT replace the manifest behind a notified handle. Serialize accept per key, revalidate the exact selected payload and current effective limits, then reserve and durably commit. A colliding role or a second accepted manifest for that key MUST NOT replace existing state.

A bounded implementation may pin one pending candidate and discard alternatives until resolution. The guide should show `accept_offer(handle, destination)`. Pending offers may be volatile.

### Define the same-key MANIFEST validity predicate (TACR-004)

> At an active accepted receiver a same-key MANIFEST is eligible for conflict classification if its actual size is within the local/global input cap and it passes structural and arithmetic validation under its own declared B. Matching retained B is not a precondition. Canonical equality is idempotent. A validated difference fails the active receiver. Do not allocate candidate metadata lists or destination to compare. Other known-transfer types MUST satisfy retained B. Terminal records cannot be downgraded.

Alternatively keep a universal retained cap and explicitly exclude over-cap frames from conflict eligibility. Apply exactly one predicate across WIRE_FORMAT and STATE_MACHINE.

### Specify application selection, fairness and handoff (TACR-005, TACR-008, TACR-009, TACR-011)

> The receiver MUST expose a bounded means to query missing indexes or run an app-provided selection policy. Expose a queryable needs-selection condition when missing data has no authorized bits to replay. Derive it after restore from committed phase and V/A, so a lost event cannot hide it. Retry without selection may replay authorized missing bits only. The app must eventually select each required index, including renewed selection after invalidation.
>
> At handoff recheck pending work against current phase and record incarnation. REQUEST_DATA includes only still-missing eligible selected indexes, and no request is emitted if none remain. Persist A before handoff. Termination, confirmation and expiry MUST clear stale work and frames, except output explicitly eligible in that state. CONFIRMED may schedule fresh COMPLETE on its specified duplicate-MANIFEST path. Output the app already pulled is not revoked.
>
> Fairly service continuously pending indexes and control/work classes when the app continues pulling and stepping. A cyclic index cursor suffices. Liveness requires successful delivery for each required initiation and resulting response, finite interruption of storage/work, fresh selection, service on both endpoints, and enough active/confirmation/retention time. The app retains pacing and deadline ownership.
>
> State the cap on accepted bytes per frame, frames per call and bytes/IO per bulk work step. One frame operation MAY process up to the cap. Preparation, verification, scan and recovery generation MUST expose schedulable bounded work or explicit caller-run jobs with equivalent pacing and cancellable publication. Document possible IO blocking.

### Define checkpoint, cleanup and policy restoration (TACR-006, TACR-007, TACR-012, TACR-013)

> Recoverably publish phase transitions with their required metadata, progress and authorization in one checkpoint or replayable sequence. Restore a full older or newer checkpoint before taking new input. V-set requires durable exact bytes. WAIT_RECOVERY may have its authorization flag clear or set; SCAN requires the accepted list; REPAIR requires the list and committed V/A invalidation; either VERIFY requires full V. VERIFIED requires durable sealed state or a durable handoff record.
>
> A generic storage checkpoint MAY accept opaque caller metadata to compose atomic updates. It MUST NOT apply wire phases, caps or lifecycle policy. A memory-backed harness and documented persistent adapter are required for resumable qualification. File, database and flash backing technologies are optional.
>
> If optional restore revalidation in REPAIR or VERIFY_REPAIR detects a mismatched committed chunk, durably return to REPAIR with the affected V/A cleared, retain the list and expose new selection work. A SHA-matching CRC discrepancy uses the existing terminal inconsistency rule; short reads use the IO error path. A verified terminal record does not reopen content verification. Loss of handed-off output is distinct from historical success.
>
> Every allocation has a cleanup owner. Before dropping the last reference to an engine-owned allocation, persist the identity and pending release intent. Use a non-reassignable allocation ID, generation or equivalent binding safe against reused paths. Release only after the required durable terminal transition, including explicit FAIL or ABANDON for local cleanup. Replay releases idempotently. Purge MUST NOT delete published receiver output or lose unfinished release intent.
>
> Restore MUST validate format and original transfer constraints before current capacity policy. If current capacity is insufficient, report policy pause or explicit local failure. Do not silently delete history or mutate B. Bound restored metadata with lazy loading if needed.

No common on-disk format is required. Destination bytes may use an ordered durability barrier followed by a single metadata commit.

### Bound repeated recovery work (TACR-010)

> Sender admission reserves bounded capacity for one complete recovery list. Generate it upon the first valid request and retain it until the active sender incarnation ends. Coalesce pending responses and reuse the retained list after drop or handoff. A restored incarnation MAY generate the list once more. Backing may be persistent or temporary within quotas.

The rate-limited alternative in the finding requires explicit paused/credit semantics. A durable cache is optional.

### Align prose and verifier checks (TACR-014, TACR-015)

Describe sender-proposed immutable geometry and receiver-selected requested indexes. Require an independent verifier to reject nonempty-mask, retained-budget and canonical per-type shape violations, including mutations with recomputed CRC. Verify targeted negatives by the intended predicate and keep persistence/context-level checks in separate qualification. [Test gaps](TEST_GAPS.md)

## Optional before wire freeze

**TACR-016.** Consider dropping the fixed start/count pairs. With both mandatory wire changes above, omission gives ordinary size `84+4N`, recovery size `64+32N`, B≥84 for empty and B≥96 for one chunk. Use P=`32+32N` in the recovery strong-check header and omit start/count from its preimage. Recompute all thresholds and vectors together. Neither choice introduces V1 pagination.
