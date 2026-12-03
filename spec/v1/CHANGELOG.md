# Draft 1 to Draft 2

- Both manifests carry SHA-256 tags. Completion messages bind the canonical
  ordinary manifest and role-specific message type at the same encoded length.
- Removed fixed page fields and redundant encoded N. Updated frame sizes,
  capacity formulas and admission boundaries. Defined general-purpose and
  constrained capability claims.
- Bound admission to exact local offer handles and clarified known-key conflict
  validation. Retained receiver-driven sending without durable request history.
- Made current holes visible and default retries cover them. Specified fair
  sender work and coalesced recovery hashing with source cross-checks.
- Specified atomic recovery checkpoints, interrupted-write isolation, restore
  under resource changes, storage ownership and restart-safe cleanup.
- Defined application liveness obligations, meaningful progress, queued work
  invalidation, and retained responses after confirmation expiry.
- Updated exact binary, math, malformed-input and lifecycle fixtures.

Draft 1 is preserved at canonical commit `798a369`. Draft encodings are
incompatible. This candidate uses the same provisional version octet.

## D2-REVIEW-01 corrections

- Clarified the adapter requirements for interrupted writes and unclean
  restarts. Unknown write impact requires revalidating all V-set chunks.
  Ordered scan invalidation is an alternative to atomic repair publication.
- Restored normative precedence, requirement terminology and qualification
  gates, including two independent implementations in different languages
  before freeze.
- Defined overflow-safe manifest count validation and the receiver's
  declared-budget admission and restore threshold.
- Required unique IDs across a sender's own transfers in all contexts.
  Clarified control fairness and duplicate offers after completion.
- Added budget, integer, scheduler and storage restart regressions. Existing
  canonical frame bytes are unchanged.

## M6 clarifications

Cross-language M6 qualification found no wire defect. These clarifications
record behaviour both qualified implementations already exhibit. Frame
bytes, fixtures and capacity are unchanged.

- K-01: a live frame-cap reduction below an active receiver's retained B
  pauses the transfer for resources instead of producing requests whose
  DATA replies would always be rejected (Resource limits).
- D2R-11 and K-02: frames for a transfer that is restoring or paused do
  not change validated state, reply or count as progress, and may be
  discarded; retry provides liveness. A resource-paused receiver MAY
  classify a known-key MANIFEST, including failing a conflict as
  MANIFEST_CONFLICT, or MAY discard it (Storage §4, Recovering active
  receiver progress).
