# Draft 2 wire and lifecycle decisions

Status is candidate pending independent review. The
[finding register](FINDING_RESOLUTIONS.md) keeps source-level traceability.

- **Strong binding.** Use SHA-256 over a fixed domain prefix, canonical header
  and immutable manifest context. The type octet separates purposes. The
  ordinary tag is available without computing the recovery list. Binding only
  the object digest would omit geometry and the ordinary CRC list. Committing
  every recovery hash up front would move exceptional work into every offer.
- **Canonical size.** Derive N and omit fixed start/count fields because
  both lists must fit in single frames. The earlier draft used provisional
  version 1. Draft interoperability is arranged out of band.
- **Pending state.** Pin the first live offer to an immutable local handle.
  A different candidate does not acquire that handle. Explicitly retire
  stale handles. Keep the accepted manifest immutable and use fail-stop for
  fully valid active manifest conflicts. A role collision has no shared
  receiver transfer to fail and leaves the incumbent sender alone.
- **Request accounting.** Keep sender scheduling obligations and let the
  receiver validate missing indexes against the applicable phase metadata.
  A durable per-request ledger does not add content assurance. Use phase
  as the recovery list eligibility gate. A query provides existing and new
  holes without requiring another notification state.
- **Fairness and caching.** Require eventual eligible handoff internally
  and application service per obligation externally. A rotating cursor is
  one implementation. Retain recovery results within an active sender
  incarnation and check original metadata during the same source pass.
- **Capacity claims.** The general-purpose baseline covers one transfer up
  to 1 MiB with 64 KiB frames. It exercises several chunks and fits
  incremental adapters. Constrained implementations publish their actual
  limits. Resource reservations and transport budget remain local.
- **Retry and retention.** Keep REQUEST_MANIFEST for callers that know an
  ID before receiving the offer, including when sender retry opportunities
  are sparse. Rely on sender reoffer when the ID is unknown. Retained verified
  records answer duplicate offers after confirmation expiry, with no active
  retries. Purge discards that recognition.
- **Persistence.** Require recoverably atomic phase and progress snapshots,
  and isolate failed writes or identify every affected range. This keeps
  the contract independent of filesystem or database. Bind cleanup to the
  original allocation and do not delete application-owned data.
