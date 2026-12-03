# Kotlin implementation architecture

This document is non-normative. It describes how this implementation is
organised. The specification remains the source of truth.

## Layers

```
application ── transport, timing, admission, retention, security
   │  receive(ctx, frame) / poll() / work() / retry / expire / purge
tacr.v1.TacrEngine ── V1 lifecycle (both roles), scheduling, durability ordering
   │                      │                        │
tacr.v1.Wire/Manifest   tacr.store.StateStore    tacr.v1.StorageResolver (app-provided;
(codec, tags, capacity) (opaque durable blobs)    tacr.store.DirectoryStorage is one)
   │                                               │
tacr.core ── ChunkLayout, Crc32c, Sha256, ChunkBitmap, ChunkPass, Reconstructor, ByteSource/ByteDestination
```

`tacr.core` has no V1 knowledge: no message types, no capacity limits, no
phases. `Reconstructor.offer` implements this generic durable sequence:

1. Classify the chunk.
2. Write it.
3. Call `afterWrite`.
4. Apply the barrier (`sync`).
5. Call `afterBarrier`.
6. Commit through the caller's `ProgressPublisher`.
7. Set the in-memory bit.

The V1 engine supplies the publisher, which writes the state record.

## Engine model

- **One lock, no threads, no timers.**
  - `receive` handles exactly one frame.
  - `poll` builds exactly one outgoing frame on demand, from pending flags and
    bitmaps. No frame is queued ahead of time.
  - `work(maxBytes)` advances bounded `ChunkPass` jobs: PREPARE, RECOVERY,
    VERIFY, SCAN and REVALIDATE.
- **Pending obligations are idempotent flags and bitmaps.** Duplicates coalesce:
  - sender: `manifestPending`, `recoveryPending`, the `pendingData` bitmap and
    `ackPending`;
  - receiver: `selection`, `recoveryPending` and `completePending`.

  Memory per transfer is O(N/8) plus the manifest and the cached recovery list.
  It does not grow with the number of requests.
- **Fairness.**
  - Transfers are served round-robin by serial number.
  - Within a sender, the MANIFEST, RECOVERY and DATA classes rotate.
  - DATA indexes rotate through a cursor.
  - The documented service bound for T transfers with output is 3·T pulls for a
    ready class and 3·T·N pulls for a continuously pending index.
- **Sender DATA handoff** rereads the chunk from the source and checks the
  source length and the chunk CRC before the frame leaves. A mismatch fails the
  transfer with SOURCE_CHANGED instead of sending bytes that differ from the
  manifest.

## Persistence

Each transfer has a store key `k<hex(context)>-<hex(id)>` holding these blobs:

| Blob | Content |
| --- | --- |
| `s` | State record (`TKS1`, version 1, CRC-32C trailer). It holds role, phase, reason, references, L, C, B, M, the final digest, the SHA-256 bindings of `m` and `r`, and V. |
| `m` | The accepted or offered MANIFEST frame (active phases only). |
| `r` | The recovery list (SCAN_RECOVERY, REPAIR and VERIFY_REPAIR only). |

Rules:

- Each blob write is atomic. `FileStateStore` writes a temp file, fsyncs it,
  renames it into place and fsyncs the directory.
- Restore reads are bounded before allocation: `s` by the largest record for
  the configured chunk limit, `m` by the record's own B, `r` by exactly 32·N.
  An oversized blob is quarantined; an oversized session marker counts as
  unclean. Lowering `maxChunks` below an existing record's N therefore
  quarantines that record on the next open.
- A blob is meaningful only once `s` binds it by hash. Restore deletes unbound
  blobs as orphans.
- A record whose bytes, bindings or cross-field consistency fail to validate is
  quarantined: it fails closed, its key refuses new offers, and only `purge`
  removes it.
- Commits always happen before release:
  - Terminal states are committed before source or destination handles are
    released.
  - VERIFIED is committed only after the destination barrier.
  - A V bit is committed only after its chunk's barrier.

**Unclean restart.**

- The store keeps a session marker. A missing marker beside existing records,
  or a damaged one, counts as unclean.
- After an unclean session, each active receiver asks its adapter for
  `restoreIntegrity`:
  - `Intact`: nothing is done.
  - `Affected(ranges)`: overlapping V bits are cleared durably.
  - `Unknown`: every V-set chunk is revalidated. CRC is used in all phases; the
    recovery SHA is also used in recovery phases.
- Clears are published with a resumable phase (VERIFY_NORMAL→RECEIVING,
  VERIFY_REPAIR→REPAIR) before the transfer accepts input again.
- While restoring or paused, input for that transfer is dropped (D2R-11 local
  choice).

## Local choices for open observations

| ID | Choice |
| --- | --- |
| D2R-11 | While a transfer is restoring or paused, frames for it are dropped with `Violation.UNAVAILABLE`. There is no mutation and no reply. Retransmission recovers them. |
| D2R-12 | The default `Unknown` integrity costs O(validated bytes) of readback after an unclean stop. A clean `close()` skips it. Adapters can return `Intact` or `Affected`. The cost was measured (see QUALIFICATION.md). |
| D2R-13 | IDs are 128-bit `SecureRandom` values. The engine rejects allocation that collides with any live or retained originated ID in any context, and with any live key. After `purge` an ID is no longer remembered. Uniqueness is probabilistic, not absolute. |
| D2R-14 | At a key with a pending offer, identical/conflict classification runs before the admission budget check. A different valid manifest raises `OfferConflict`. This affects local reporting only, not wire behaviour. |
