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
