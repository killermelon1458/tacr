# Proposal: configurable persistence policies

**Status: proposal for owner review. Not normative. Nothing here is implemented, and no specification text has been changed.**
Prepared 2026-12-03 against specification `spec/v1` (V1 Draft 2 with the `cbd975a` clarifications; tree
`73208d24…`), the Python library at `9e84376` and the Kotlin library 0.1.0-alpha.2. It answers the owner's
"Configurable Persistence Architecture Proposal" assignment.

## 1. Summary

The specification treats durability as part of what TACR *is*: its definitions of accepted, validated,
verified and sender-complete all say "durable". Yet it also allows memory-only adapters. Both libraries ship
memory adapters that use the same lifecycle, the same status fields and the same COMPLETE message as the durable
adapters. The result is a real gap. A memory-backed receiver tells its sender, on the wire, that the object is
complete, and the sender may then release its source. The receiver's copy can still vanish in a crash, and
nobody is told the guarantee was weaker.

This proposal makes persistence an explicit, per-transfer **receiver policy** with two independent settings:

| Policy | Progress (validated bits) | Completion (VERIFIED and output) | Default |
| --- | --- | --- | --- |
| **P1 Strict** | Durable, one barrier per chunk (current behavior) | Durable | **Yes**, for durable stores |
| **P2 Batched** | Durable, one barrier per batch | Durable | |
| **P3 Volatile progress** | Volatile; restart revalidates or re-requests | Durable | |
| **P4 Volatile** | Volatile | Volatile; COMPLETE gated by the application | Only policy a memory store can offer |

Key conclusions:

1. **No wire change is needed.** Every policy keeps exact reconstruction, the CRC-32C and SHA-256 checks, the
   SHA-256 recovery phase, resource limits and terminal handling. Peers cannot tell policies apart.
2. **COMPLETE keeps a single meaning:** "the receiving side durably holds the verified object". Under P1–P3 the
   engine provides that. Under P4 the receiving *application* must provide it: the engine withholds COMPLETE
   until the application attests that it has durably taken the output, or until it explicitly opts into volatile
   completion, which must be agreed with the sending application out of band. A receiver therefore never
   silently advertises a weaker guarantee. Compatible completion contracts can be set up entirely through
   application-local policy.
3. **P2 is already allowed by the current text** (STORAGE_AND_PERSISTENCE §3.2: "Batching follows the same
   order"), but the text leaves its interactions undefined. P3 and P4 need normative changes (§11).
4. **Expected gain (estimate).** Durable transfers today are limited by syncs per chunk: Python 10–11 fdatasync
   and Kotlin 3–4 fsync, giving 0.6–63 MiB/s on the benchmark SSD. Batching removes most of that cost. The
   expected result is storage-bandwidth-bound throughput, roughly 3–30× higher depending on chunk size (§11).

## 2. Current specification behavior

| Text | Requirement |
| --- | --- |
| SPECIFICATION §4 *Offered* | "sender has a durable source/manifest" |
| SPECIFICATION §4 *Accepted* | "reserved a durable destination and state" |
| SPECIFICATION §4 *Validated chunk* | "A received bit means the checked bytes were durably committed" |
| SPECIFICATION §4 *Verified receiver completion* | "all required bytes exist durably, final SHA-256 matches, and completion status is committed. Only now may bytes be made available as successful output" |
| SPECIFICATION §4 *Sender completion* | "sender accepted a matching COMPLETE, durably recorded it, and may release source" |
| SPECIFICATION §4 (status) | expose "at least count of durable valid chunks" |
| SPECIFICATION §5 | "A durable storage adapter MUST be available for a conforming resumable implementation. Memory-only adapters MAY exist for testing or nonpersistent use but MUST NOT claim crash persistence." |
| STORAGE §3.2 | "Commit exact bytes and logical length durably before publishing the validated bit or publish both atomically … A failed durability barrier cannot publish V. Batching follows the same order." |
| STORAGE §3.4 | durable object, matching SHA and durable seal before VERIFIED; no COMPLETE before that commit |
| STORAGE §3.5 | SENT_COMPLETE committed before ACK or source release |
| STORAGE §4 | restore: revalidate or clear V-set chunks whose bytes may have changed; read from recoverably durable state |
| STATE_MACHINE §3 | missing set is "the complement of durable V"; "Publish V only after stored bytes are durable"; "Validated duplicates never overwrite bytes" |
| STATE_MACHINE §4 | inactivity counts only committed progress |
| TEST_REQUIREMENTS §1, §6 | tests with an in-memory simulator *and* a persistent adapter; crash injection at every durable boundary |
| DESIGN_RATIONALE | "A bit represents durable accepted bytes, not receipt in a socket." |

## 3. Current implementation behavior

| | Python | Kotlin |
| --- | --- | --- |
| Durable adapter | `SQLiteStore`: rollback journal (`journal_mode=DELETE`), `synchronous=EXTRA`; destination bytes in an SQLite BLOB | `FileStateStore` (one atomic file per record: temp write, fsync, rename, directory fsync) + `DirectoryStorage` (`FileChannel.force(true)`) |
| Per accepted chunk | Two transactions: the BLOB write (the barrier), then the progress record. **10.0–11.2 fdatasync per chunk** measured | `dest.write` + `force`, then the **full** state record (including the whole N-bit bitmap) re-encoded, checksummed and atomically rewritten. **3.0–4.1 fsync per chunk**, plus O(N) encoding per chunk (O(N²) per transfer) |
| Sender | O(1) syncs per transfer (≈25) | O(1) (≈15) |
| Memory adapter | `MemoryStore` + `MemoryDestination`; **the default** for `Engine()` | `MemoryStateStore` + memory storage |
| Memory receiver at completion | Commits VERIFIED in memory, exposes output and **schedules COMPLETE** | Same |
| Status | `Status.validated` (count), no durability indication | `TransferStatus.validatedCount`, documented as "Durably validated chunks" **even over `MemoryStateStore`** |
| Generic layer | `Reconstruction.store_verified`: write, `sync()`, `commit(index)`; one barrier per chunk is hard-coded | `Reconstructor.offer` + `ProgressPublisher` (`afterWrite`, `afterBarrier`, `commit`); one barrier per chunk |
| Batching | Not implemented | Not implemented |

Measured cost (alpha.2 baseline, `benchmarks/REPORT.md` §2.2):

- **Kotlin on the obtuse SATA SSD, L = 16 MiB:**
  - 0.6 MiB/s at C = 4 KiB, 8.1 at 64 KiB, 18.3 at 183,893 and 62.6 at 1 MiB.
  - The same configurations in memory run at 283–325 MiB/s.
- **Python:**
  - Durable: 0.27 MiB/s at 4 KiB and 1.2–1.3 MiB/s at 64 KiB and above, under the pure-Python CRC.
  - After CRC-32C acceleration (`benchmarks/CRC32C_REPORT.md`), durable Python is sync-bound: 2.9 MiB/s at
    64 KiB, 6.4 at 183,893 and 13.9 at 1 MiB−36, against 507–624 MiB/s in memory. SQLite `commit` is 65 % of
    profile time; CRC-32C is 0.1 %.

## 4. Identified inconsistencies

| ID | Inconsistency | Consequence |
| --- | --- | --- |
| **I-1** | §4 defines Accepted, Validated, Verified and Sender completion as durable, while §5 permits memory-only adapters. Nothing says what those terms mean, or what a memory transfer may claim, when nothing is durable. | Memory implementations follow the durable lifecycle with silently weaker guarantees; conformance of a memory transfer is undefined. |
| **I-2** | A memory receiver emits COMPLETE. On the wire, COMPLETE asserts verified receiver completion, defined as durable. The sender then commits SENT_COMPLETE and "may release source" (§4, STORAGE §3.5). | **Safety gap.** If the receiving process stops before its application persists the output, the object is lost while the sender believes delivery succeeded. No party is told the guarantee was weaker. Both libraries behave this way today. |
| **I-3** | *Offered* requires a durable source and manifest; a memory sender cannot satisfy it. | Benign for data safety: a volatile sender that restarts forgets the transfer, and the receiver's completion retries end in VERIFIED_UNCONFIRMED_EXPIRED. The definition is still inaccurate. |
| **I-4** | Status must report the "count of durable valid chunks"; memory adapters report volatile counts in the same field. Kotlin documents the field as durable. | Applications cannot observe the guarantee they actually have. |
| **I-5** | "Batching follows the same order" is the only batching text. Undefined: whether DATA for a chunk validated but awaiting its batch barrier is a duplicate; whether such chunks are "missing" and re-requested; when progress counts for inactivity; and that VERIFY must not start with unbarriered bytes. | A conforming batched implementation could re-request (retransmit) chunks it already holds, or accept a second copy over an uncommitted one. |
| **I-6** | STORAGE §4 restore assumes a durable V. For a volatile V nothing defines restart behavior. "Unwritten bytes are not validated progress" (§1) blocks re-establishing progress by content check alone. | P3 restart behavior cannot be specified without a change. |
| **I-7** | TEST_REQUIREMENTS requires crash injection only for "the persistent adapter", and ARCHITECTURE requires "durable progress accounting" of the generic layer. | No test obligation exists for any weaker policy; the generic layer's contract is single-barrier-per-chunk by implication. |
| **I-8** | The owner wants the strongest durable behavior as the default. Python's `Engine()` defaults to the volatile `MemoryStore`. | Default durability is weakest unless the application passes a store (owner decision D-3). |

## 5. Proposed policies and guarantees

### 5.1 Model

A receiver transfer has an **effective persistence policy**. It is fixed at acceptance, recorded with the
transfer when the transfer is durable, and reported by status. Two settings make it up:

- **Progress durability:** STRICT, BATCHED(limits) or VOLATILE.
- **Completion durability:** DURABLE or VOLATILE.

| | Admission record | Validated bits V | Chunk bytes | VERIFIED + seal | Valid combination |
| --- | --- | --- | --- | --- | --- |
| P1 Strict | durable | durable before each publish | durable before bit | durable | STRICT + DURABLE |
| P2 Batched | durable | durable in batches | durable before batch publish | durable | BATCHED + DURABLE |
| P3 Volatile progress | durable | volatile while RECEIVING | written, barrier before verification | durable | VOLATILE + DURABLE |
| P4 Volatile | volatile | volatile | volatile or unsynced | volatile | VOLATILE + VOLATILE |

Durable progress with volatile completion is rejected as meaningless. A store declares the policies it can
honor: a memory store offers only P4, and the SQLite and file stores offer P1–P3. Requesting an unsupported
policy fails at acceptance. That alone fixes I-4: a memory store can no longer report durable progress.

Sender transfers need no new policy. Sender syncs are already O(1) per transfer. A sender on a memory store is a
**volatile sender**: it forgets the transfer on restart. That never endangers receiver data (I-3), and the
sending application keeps the source, because release stays an application action (§8).

### 5.2 Guarantees after an interruption (crash, kill or power loss within the adapter's failure model)

| Policy | Validated bytes and progress | Verified outcome and output | Retransmission after restart |
| --- | --- | --- | --- |
| P1 | Every published bit survives; its bytes are durable | Survive | Only chunks whose publish had not completed (at most 1 per transfer, plus in-flight frames) |
| P2 | Every **committed batch** survives; pending (uncommitted) chunks are lost | Survive | At most the pending batch: ≤ `max_pending_chunks` and ≤ `max_pending_bytes` |
| P3 | Transfer and admission survive; progress is re-established by content revalidation (§7.3) or reset to empty | Survive | Between 0 and L, depending on what revalidation finds intact |
| P4 | Lost | Lost unless the application persisted the output before the interruption | Entire object, if the sender still offers it |

Every policy keeps exact reconstruction, per-chunk CRC-32C validation, SHA-256 repair validation, the
whole-object SHA-256 before VERIFIED, the single recovery phase, resource limits and terminal states. Policies
change *when* state becomes durable, never *what* is checked.

### 5.3 P2 batched durable progress

Each receiver transfer gains a volatile **pending set P**: chunks that passed every check and whose bytes have
been handed to the destination, but whose durability barrier has not completed. Always P ∩ V = ∅.

- **Accept.** A DATA frame for a chunk in V ∪ P is a validated duplicate: it is ignored and never overwrites
  bytes. Otherwise it is checked exactly as today, its bytes are written, and it joins P.
- **Flush** (one batch). Order: (1) one durability barrier covering every pending write; (2) one atomic commit
  of V := V ∪ P together with any phase change; (3) P := ∅. Bytes are durable before bits are published, as
  STORAGE §3.2 requires.
- **Flush triggers:**
  - `|P| ≥ max_pending_chunks`
  - pending bytes ≥ `max_pending_bytes`
  - an explicit application `flush()`, for example on the application's own timer, which gives the maximum
    batch age without the engine reading clocks
  - before handing off any REQUEST_DATA
  - before entering VERIFY_NORMAL or VERIFY_REPAIR, which happens only when V ∪ P covers N
  - before any phase transition, cancellation commit or orderly shutdown
- **No retransmission of pending chunks in ordinary operation.** Requests are handed off only after a flush, so
  at handoff the missing set really is N \ V and never contains a pending chunk. Between flushes the missing set
  an application sees is N \ (V ∪ P), and status reports `committed = |V|` and `pending = |P|` separately.
- **Failed barrier.** P is discarded (the chunks become missing again) and the affected-range rules of STORAGE
  §1 and §4 apply, as for a failed write today. V is unchanged. A retryable failure pauses the transfer as today.
- **Crash between writes and the barrier, or between the barrier and the commit:** V is the last committed
  value. If the adapter cannot bound which committed ranges an interrupted write may have damaged, the existing
  restore revalidation runs. Lost pending chunks are re-requested by the application's normal retry.
- **Inactivity.** Committed progress, meaning a flush that grows V, counts. Pending growth may be reported as
  local activity but does not extend active deadlines. Duplicates and invalid input still never count.
- **Recovery phases.** WAIT_RECOVERY, SCAN_RECOVERY and the scan clears keep their current checkpoint rules.
  REPAIR DATA may be batched like RECEIVING DATA.

**Avoiding full-state serialization.** P2 also removes the per-chunk rewrite of the whole bitmap. Each flush
appends one record to a per-transfer **progress journal**: the newly committed indexes (as ranges or a sparse
bitmap delta), the transfer key and incarnation, a sequence number and a CRC-32C (or the record's SHA-256 tag
where an adapter needs stronger local integrity). The full state record is rewritten only at phase transitions,
or when the journal exceeds a bound such as N/8 bytes or 64 records. Replay applies records in sequence and
fails closed on any malformed record that is not a torn tail. A torn final record is treated as an interrupted
batch: harmless, because its bytes are re-requested. This turns Kotlin's O(N²) commit cost into O(N) and is the
established write-ahead-log-plus-checkpoint pattern. In SQLite the journal is unnecessary: one UPDATE per batch.

### 5.4 P3 volatile intermediate progress, durable final output

- Acceptance commits the admission record durably (manifest, destination reservation, phase RECEIVING), as today.
- While RECEIVING, accepted chunks are written without per-chunk barriers. V is kept only in memory, and missing
  and status report it as `committed = 0` and `volatile = |V|`.
- When V covers N: **one barrier over the whole destination**, then VERIFY_NORMAL reads the object, then the
  durable seal and VERIFIED commit. Output and COMPLETE follow as under P1, so completion is fully durable.
- WAIT_RECOVERY, SCAN_RECOVERY, REPAIR and VERIFY_REPAIR are rare. They use P2 semantics, which keeps the
  recovery state machine and its checkpoint rules unchanged.
- Restart before VERIFIED: see §7.3.

P3 suits large objects where a crash is rare and full retransmission is affordable, and storage where barriers
are very expensive (QLC drives, network filesystems, flash with large erase blocks).

### 5.5 P4 fully volatile reconstruction and completion

- Nothing is durable. A restart loses the transfer; the sender's next MANIFEST appears as a fresh offer.
- On whole-object match the engine commits VERIFIED in memory and exposes the output, but **does not schedule
  COMPLETE** until one of the following:
  - **Attestation (default).** The application calls `attest_output_durable(key)` after it has durably taken the
    output, for example written it to its own database or file. From then on COMPLETE means exactly what it
    means under P1–P3: the receiving side durably holds the object, held by the application rather than the
    engine.
  - **Volatile completion (explicit opt-in).** The transfer was accepted with `complete_on_volatile_verify=True`.
    That suits tests, benchmarks, caches and applications whose sender never releases a unique source. The
    receiving application must have agreed this with the sending application out of band, as it already
    arranges B and the draft revision.
- Status reports `completion = VOLATILE`, and later `APPLICATION_ATTESTED` or `VOLATILE_ANNOUNCED`, so the
  guarantee behind any COMPLETE sent is observable.

## 6. API implications

The names below are illustrative; each library uses its own idiom.

**Python**

```python
from tacr import Persistence

engine = Engine(store=SQLiteStore(path), persistence=Persistence.strict())   # default for durable stores
engine.accept(offer, persistence=Persistence.batched(max_chunks=64, max_bytes=8 << 20))
engine.accept(offer, persistence=Persistence.volatile_progress())
Engine().accept(offer)                                   # MemoryStore -> Persistence.volatile(); COMPLETE gated
engine.accept(offer, persistence=Persistence.volatile(complete_on_verify=True))
engine.flush(context, transfer_id)    # commit pending chunks now; returns committed count
engine.flush_all()
engine.attest_output_durable(context, transfer_id)       # P4: allow COMPLETE
status.committed, status.pending, status.persistence, status.completion   # replaces the ambiguous `validated`
```

**Kotlin**

```kotlin
engine.accept(offer, destinationRef, policy = ReceivePolicy.Batched(maxPendingChunks = 64, maxPendingBytes = 8L shl 20))
engine.flush(key); engine.flushAll()
engine.attestOutputDurable(key)
TransferStatus(..., committedCount, pendingCount, persistence, completion)
StateStore.supportedPolicies  // MemoryStateStore -> setOf(VOLATILE)
```

Rules:

- The policy is fixed for the life of the transfer; it is never weakened after acceptance.
- `flush` is idempotent and bounded (one barrier and one commit).
- Engines never flush on their own initiative except at the protocol points in §5.3. They start no thread or
  timer.

## 7. Storage adapter implications and crash behavior

### 7.1 Destination contract

The existing `Destination.write` and `sync` (Python), and `ByteDestination` plus `force` (Kotlin), already
separate writing from the barrier. Batching therefore needs no new destination primitive. It needs a documented
property: whether *unsynced* writes can damage other committed ranges under the adapter's failure model. STORAGE
§1 already requires that statement. A failed or uncertain barrier is handled as a failed write.

Two buffering strategies, selectable per adapter:

| Strategy | Pending bytes live in | Memory cost | Suits |
| --- | --- | --- | --- |
| **A. Write-through, deferred barrier** (recommended) | The destination (OS page cache) | O(N bits) for P | File and directory destinations (Kotlin `DirectoryStorage`, a future Python file destination) |
| **B. Application-memory buffer** | A bounded engine buffer, written and barriered at flush | ≤ `max_pending_bytes`, reserved at acceptance | Destinations whose writes are themselves commits, such as the current SQLite BLOB adapter |

The whole batch therefore need not stay in RAM; only strategy B holds bytes.

### 7.2 State-store contract

- Durable stores need one atomic **commit-batch** operation that publishes V ∪ P, plus any phase change, as a
  single recoverable publication: one SQLite transaction, or one journal append plus fsync for file stores.
- Stores report `supported_policies`.
- `MemoryStore` and `MemoryStateStore` report only P4.

**SQLite specifics (estimates, to be measured):**

1. **P1 without changing guarantees.** Writing the BLOB and the progress row in *one* transaction is permitted by
   STORAGE §3.2 ("or publish both atomically") and halves syncs from about 10 to about 5 per chunk.
2. **P2 with strategy B.** Flushing K chunks in one transaction gives about 5/K syncs per chunk.
3. **Optional WAL mode** (`journal_mode=WAL`, `synchronous=FULL`) costs about 1 fsync per commit plus amortized
   checkpoints. It needs documenting under the adapter failure model (local filesystem only; shared-memory file).

### 7.3 Crash and restart behavior

| Policy | On restore | Then |
| --- | --- | --- |
| P1 | Unchanged (STORAGE §4) | Request missing chunks |
| P2 | Replay the committed state (and journal); P is empty after restart. Apply the existing affected-range revalidation if the adapter cannot bound interrupted-write damage | Request missing chunks; lost pending chunks are retransmitted once |
| P3 | Barrier the destination (making all completed writes durable), then either reset V to empty, or **content revalidation** (proposed, D-4): CRC-check every chunk against the manifest in bounded steps and commit the matches as a durable checkpoint (switching that transfer to P2 for the rest of its life) | Request the remainder. An accidental CRC match on stale bytes has the same 2⁻³² assurance as ordinary validation and is caught by the whole-object SHA-256 and recovery phase |
| P4 | Nothing to restore | A new offer, if the sender retries |

With the native CRC-32C backend, content revalidation of a 1 GiB destination is bound by disk read time:
seconds on the benchmark SSDs.

**Durable-final-output invariant (all of P1–P3).** VERIFIED is never committed, and output never exposed or
COMPLETE handed off, until the object bytes are durable and the whole SHA-256 matched bytes read after the final
barrier.

## 8. Sender and receiver completion semantics

**Source release.**

- **Today:** SENT_COMPLETE makes the source *eligible* for release; the application releases it (Python
  `release_eligible`, Kotlin `releaseSource`). Engines never delete application-owned sources.
- **Proposed:** that does not change. The sending application decides whether eligibility leads to deletion.

**The completion contract.**

| Receiver policy | COMPLETE handed off when | COMPLETE asserts |
| --- | --- | --- |
| P1, P2, P3 | VERIFIED committed durably | Engine holds the verified object durably |
| P4, default | Application calls `attest_output_durable` | Receiving application holds the verified object durably |
| P4, `complete_on_volatile_verify` | VERIFIED committed in memory | Volatile only: **requires out-of-band agreement with the sending application** |

**Can compatible contracts be established without a wire change? Yes:**

- The default meaning of COMPLETE stays durable for every policy.
- The only weaker COMPLETE requires an explicit receiver-side opt-in, documented as requiring agreement with the
  sender.
- Source release remains an application decision on the sending side.

A receiver can therefore never *silently* advertise a weaker guarantee. A volatile-completion opt-in is as
explicit as the out-of-band agreements V1 already depends on: the frame budget, the draft revision and routing
contexts. A sending application that cannot accept volatile completion simply does not agree to it, and needs no
change: its receivers' COMPLETE keeps the durable meaning.

A self-describing COMPLETE, for example a durability flag in a reserved field, would let a sender *detect* a
volatile completion. It is **not proposed**: it is a wire change, it fixes no correctness gap that the
application-local contract leaves open, and SPECIFICATION §6 requires rejecting nonzero reserved fields. Record it as
a possible V2 extension.

**Receiver confirmation and ACK are unchanged.**

- Under P4, a restart after attestation loses the receiver record. A later duplicate MANIFEST then appears as a
  fresh offer, and the application deduplicates by transfer ID. TACR already disclaims exactly-once side effects.
- Under P3, a restart before VERIFIED never loses an advertised completion, because none was advertised.

## 9. Resource accounting

- **P2 strategy A:**
  - Engine memory: N bits per transfer for P.
  - Dirty page cache: ≤ `max_pending_bytes`. Accounted as *uncommitted bytes*, not engine RAM.
- **P2 strategy B:** `max_pending_bytes` of RAM per transfer, reserved at acceptance against a new
  `Limits.pending_memory` (engine-wide) and refused like any other resource shortfall. When the engine-wide
  total is reached, the engine flushes before accepting more DATA, or treats new DATA as missing.
- **Retransmission bound after a crash:**
  - P2: ≤ `max_pending_bytes` per transfer.
  - P3: ≤ L.
  - P4: L.
- **Choosing a batch size.** The application knows its storage and transport; the engine does not measure
  them. With per-flush barrier cost *s* (measured by the application around `flush()`), chunk arrival interval
  *t* = C / throughput, and an acceptable barrier overhead fraction ε, pick K = `max_pending_chunks` ≥ s / (ε·t).
  Then cap K·C by the memory budget (strategy B) and by the retransmission cost the application will accept
  after a crash.
  - **Example (estimate):** Python SQLite, one transaction ≈ 5 fdatasync ≈ 10 ms on obtuse. At C = 64 KiB and a
    target of 100 MiB/s, t ≈ 0.63 ms. For ε = 10 %, K ≥ 160 chunks, which is 10 MiB pending.
  - **Default suggestion:** `max_pending_chunks = 64` and `max_pending_bytes = 8 MiB`. The application can tune
    these at acceptance; adaptive tuning is out of scope.
- **Prior art for the thresholds.** The count, size and application-timer triggers follow established
  group-commit designs:
  - PostgreSQL `synchronous_commit` and `commit_delay`
  - InnoDB `innodb_flush_log_at_trx_commit` levels 1, 2 and 0
  - Redis AOF `appendfsync always / everysec / no`
  - Kafka `log.flush.interval.messages / .ms`
  - SQLite WAL `synchronous=FULL` versus `NORMAL`
  - ext4 / jbd2 journal commit intervals

  Each offers a strict level plus count- or time-bounded batching, and each keeps the "never publish before
  durable" ordering that STORAGE §3.2 requires. TACR differs only in that time-based flushing is driven by the
  application's clock.

## 10. Interoperability implications

- **No wire change.** Frames, manifests, tags and the eight message types are unchanged, and alpha.2 peers
  interoperate with any policy.
- A sender cannot distinguish receiver policies. The only cross-party effect is the completion contract in §8,
  which is application-local.
- Under P2–P4, a peer sees only timing differences and, after receiver crashes, more retransmission requests.
  V1 already requires tolerating both.
- **Required cross-language evidence:** every receiver policy against the other implementation's sender, in
  both directions, including kills during batches (§12).

## 11. Proposed normative wording changes (drafts, not applied)

1. **SPECIFICATION §4, new term.** "*Persistence policy:* the receiver-local durability of progress and
   completion for one transfer (strict, batched, volatile-progress or volatile), fixed at acceptance and reported
   by status. Terms defined below as durable apply in full to strict, batched and volatile-progress transfers,
   except that volatile-progress transfers keep validated bits volatile while RECEIVING. A volatile transfer
   keeps all state volatile and MUST NOT report it as durable."
2. **SPECIFICATION §4 *Validated chunk*.** Append: "A validated bit is *committed* when published durably and
   *pending* while its bytes await a batch barrier. Pending and committed chunks are both validated for duplicate
   suppression; only committed chunks are reported as durable progress."
3. **SPECIFICATION §4 *Verified receiver completion*.** Append: "For a volatile transfer, verification and
   output are volatile; COMPLETE MUST NOT be handed off until the application attests that it holds the output
   durably, unless the application explicitly configured volatile completion for that transfer. Applications
   MUST arrange volatile completion with the sending application out of band."
4. **SPECIFICATION §5.** Replace the memory-adapter sentence with: "Implementations MUST report each transfer's
   effective persistence policy and MUST NOT report volatile progress or completion as durable. A store that
   cannot provide durability MUST refuse durable policies. A durable adapter supporting the strict policy MUST
   be available for a conforming resumable implementation, and strict MUST be the default for it."
5. **STORAGE §3.2.** Replace "Batching follows the same order." with: "A batch MUST complete one durability
   barrier over all its pending writes before atomically publishing their bits. DATA for a pending chunk is a
   validated duplicate. A receiver MUST complete pending batches before handing off a request, before
   verification, before a phase transition and before a local terminal commit. A failed barrier discards the
   pending set, and the affected-range rules apply."
6. **STORAGE §4.** Add: "For a volatile-progress transfer the receiver, after barriering the destination, MAY
   re-establish progress by checking every chunk's stored bytes against the manifest CRC-32C and durably
   committing matches as a checkpoint." Qualify §1's "Unwritten bytes are not validated progress" with "except
   through this content revalidation".
7. **STATE_MACHINE §3.** The missing set is the complement of validated (committed or pending) chunks; at
   request handoff no chunk is pending. "Publish V only after stored bytes are durable" applies to committed
   bits.
8. **STATE_MACHINE §4.** Committed progress counts for inactivity; pending growth does not.
9. **TEST_REQUIREMENTS §6.** Crash injection for every policy an implementation offers, at the batch boundaries
   in §12; tests showing COMPLETE is withheld under the volatile policy until attestation or opt-in.

These are textual clarifications plus local-policy rules. A changelog entry would classify them as
"local-semantics extension, wire unchanged".

## 12. Required regression and fault-injection tests

**Generic and engine (per implementation, deterministic simulator):**

1. P1 unchanged: the existing suites pass with the policy explicitly set to strict.
2. P2:
   - a duplicate DATA for a pending chunk is ignored and the bytes are unchanged
   - each flush trigger (count, bytes, explicit, before request handoff, before verification, before phase
     change, before cancel or shutdown) fires once
   - a REQUEST_DATA never contains a pending index
   - status reports `committed` and `pending` exactly
   - inactivity counts only flushes that grow V
   - a failed or uncertain barrier discards P and leaves V unchanged
   - a retryable barrier failure pauses the transfer
   - property test: random DATA order, duplicates and flush points always end with V equal to the set of chunks
     whose bytes were durable at commit
3. P3:
   - no barrier before full coverage, then exactly one before verification
   - VERIFIED only after the final barrier
   - restart reset path versus content-revalidation path, including torn chunks, never-written chunks, a chunk
     whose expected content is all zeros, and a forced accidental CRC match (collision fixture) caught by the
     final SHA-256 and repaired through recovery
4. P4:
   - COMPLETE is withheld until `attest_output_durable`
   - `complete_on_volatile_verify` sends it on verification
   - status `completion` is reported correctly
   - a memory store refuses P1–P3
5. Policy is fixed at acceptance and survives restart (P1–P3); an incompatible policy is refused.

**Crash and kill injection** (extend Kotlin `CutPoint` and the Python fault hooks):

- New cut points: `CHUNK_PENDING`, `BATCH_BARRIER_BEGIN`, `BATCH_BARRIER_DONE`, `BATCH_COMMIT_DONE`,
  `JOURNAL_APPEND`, `FINAL_BARRIER_DONE` (P3) and `ATTESTED` (P4).
- After every cut: restore, retry to completion, and assert the following:
  - no committed bit without durable bytes
  - no VERIFIED without the final barrier
  - lost pending chunks are re-requested exactly once by the normal retry
  - no COMPLETE from a volatile transfer without attestation or opt-in
- Torn final journal record: replay fails safe and the batch is retransmitted.
- Corrupted interior journal record: fail closed.

**Cross-language:** the M6 harness and the Kotlin maintainer's `xharness` with every receiver policy in both
directions, process kills during batches, and the CRC-32C collision fixture in REPAIR under P2.

**Physical durability:** power-loss evidence remains a separate, unqualified category, as today.

## 13. Expected performance improvements (estimates)

The estimates below come from the baseline sync model, receiver syncs per chunk × sync latency, which matched
measurements within about 30 % (`benchmarks/REPORT.md` §2.2). None is a measured result of an implemented
change.

| Configuration (obtuse SATA SSD) | Today (measured) | P2, K = 64 (estimate) | P3 (estimate) |
| --- | --- | --- | --- |
| Kotlin, C = 4 KiB, 16 MiB | 0.6 MiB/s | ≈ 15–40 MiB/s (also needs the progress journal to avoid O(N²)) | ≈ memory-mode rate, bounded by one final fsync |
| Kotlin, C = 64 KiB, 16 MiB | 8.1 MiB/s | ≈ 100–250 MiB/s, bound by SSD write bandwidth (86–303 MiB/s measured) | same bound |
| Kotlin, C = 1 MiB, 1 GiB | 45–57 MiB/s | ≈ SSD bandwidth | same |
| Python (native CRC-32C), C = 64 KiB / 183,893, 16 MiB | 2.9 / 6.4 MiB/s | ≈ 5/64 transactions per chunk; then bounded by the SQLite BLOB verification read (≈ 25 MiB/s measured), so ≈ 12–20 MiB/s unless that read path is also improved | similar |
| Kotlin durable over 1 GbE to gateway (QLC), C = 1 MiB | 23.5 MiB/s | ≈ 40–45 MiB/s, the QLC sustained write limit | same |

## 14. Implementation plan

Each step is a separate, reviewable change with its own tests. Nothing starts before owner approval of this
proposal.

| Step | Python | Kotlin | Spec change needed |
| --- | --- | --- | --- |
| 0 | Status reports the effective policy; `MemoryStore` declares P4 only. Fix the "durable" wording on volatile counts | Same; correct the `validatedCount` documentation | Clarification only (I-4) |
| 1 | SQLite P1 single transaction for BLOB and progress (≈ halves syncs, same guarantees) | Progress journal for P1 (removes O(N²)) | None |
| 2 | P2 with strategy B and the commit-batch operation; flush API; new cut points | P2 with strategy A (write-through, one `force` per batch, one journal append) | §11 items 2, 5, 7, 8 (clarifies existing permission) |
| 3 | P4 completion gating and attestation (behavior change for memory users) | Same | §11 items 1, 3, 4 |
| 4 | P3 and content revalidation | Same | §11 item 6 |
| 5 | Cross-language qualification of all policies; benchmark rerun with the existing tooling | | Item 9 |

Each step is qualified against the M6 harness, `xharness`, the existing suites and the benchmark tooling before
the next begins.

## 15. Decisions requested from the owner

| ID | Decision | Recommendation |
| --- | --- | --- |
| D-1 | Adopt the two-setting policy model and the P1–P4 names | Adopt |
| D-2 | For P4, withhold COMPLETE until attestation by default. This changes current memory-store behavior: examples, tests and the benchmark memory mode would need `complete_on_volatile_verify=True` | Adopt; the current behavior is the I-2 safety gap |
| D-3 | Python `Engine()` with no store: keep `MemoryStore` (P4, honestly reported) or require an explicit store | Keep, with P4 reporting and gating; strict remains the default for every durable store |
| D-4 | Permit content revalidation to re-establish progress (P3 restart, STORAGE §1/§4 change) | Adopt; otherwise P3 resets to empty after a restart |
| D-5 | Whether to evaluate SQLite WAL as a P1/P2 option | Evaluate after step 2, with a documented failure model |
| D-6 | When to edit normative text: a Draft 2 clarification, or a Draft 3 label | Draft 2 clarification; the wire is unchanged |

## 16. Out of scope (recorded separately)

Adaptive batching, overlapping whole-object SHA-256 with reception, CRC-combine for frame checksums, other
Kotlin CPU optimizations, and any wire capability for completion durability. See `benchmarks/REPORT.md` §7 and
`benchmarks/CRC32C_REPORT.md`.

## 17. Changes needed if V1 Draft 3 is adopted (added 2026-12-29, not approved)

This proposal was written for Draft 2, where one request can cover the whole object. The
[Draft 3 proposal](../proposals/v1-draft-3/STORAGE_AND_RESOURCES.md#6-progress-records) uses small rolling windows, so a flush
before every request would cancel most of the benefit of batching. If both are adopted, read these sections as follows:

| Section | Change |
| --- | --- |
| §5.3, flush triggers | Remove "before handing off any REQUEST_DATA". Add "before dropping a held checksum page" and "when no more chunks are expected" |
| §5.3, no retransmission of pending chunks | Requests exclude pending chunks: the requested set is a subset of N \ (V ∪ P). No flush is needed to make that true |
| §5.3, journal | The journal records additions only. Clears and phase changes are checkpoints. An invalid record followed by valid ones is reported and leads to the restore procedure |
| §11 item 5 | Remove "before handing off a request" |
| §11 item 7 | Replace "at request handoff no chunk is pending" with "a request never includes a pending chunk" |
| §12, P2 tests | Replace the "before request handoff" trigger test with one showing that a request handed off while chunks are pending excludes them |
| §5.3, replay | Safety must not depend on sequence numbers. If the lifecycle state in the newest checkpoint cannot be read, the transfer stays closed. An older checkpoint is never used |
| §5.3, failed barrier | Discarding P stays right, because its chunks are requested and written again. A repeated barrier alone must not publish them |
| §5.3, unclear commit | Before the destination is written again, settle it with a new checkpoint that excludes the unclear batch. This holds for added progress only: a clear, phase, recovery list, terminal decision or publication step is committed again instead |
| §5.4 and §7.3, P3 | One barrier over the whole destination covers every write since acceptance. If it fails, or its success is not recorded, all of those chunks are uncertain: recheck them and write them again. A barrier after a restart does not make earlier writes durable by itself |
| §7.3, content revalidation (D-4) | Adopted for Draft 3 as the uncertain set U, for every policy. Passing bytes are written again and flushed unless the adapter can read stable storage. This ends when the object is sealed: from PUBLISHING on nothing is rewritten |
| §5.5, attestation | Becomes the application hand-over with a recorded reference. A P4 store can send a true COMPLETE but cannot repeat it after a restart |
| §5.2, durable completion | P1–P3 need adapters and a state store that cover power loss, not only process death |
| §8 and D-2, volatile completion | Draft 3 requires the application hand-over and has no `complete_on_volatile_verify`. Adding it back would be a separate owner decision |

The flush order, bytes before bits, is unchanged.
