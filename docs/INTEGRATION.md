# Integrating TACR into an application

TACR reliably reconstructs an arbitrary binary object on a peer, byte for
byte, over **messages your application already moves**. TACR never opens a
socket, starts a thread, reads a clock or encrypts anything. Your
application gives it incoming frames, takes outgoing frames from it, and
decides when to retry or give up.

| Library | Version | Language guide | Runnable examples |
| --- | --- | --- | --- |
| Python | `0.1.0a2` (wheel `tacr-0.1.0a2-py3-none-any.whl`) | [Python README](../implementations/python/README.md) | [`in_memory.py`](../implementations/python/examples/in_memory.py), [`persistent_exchange.py`](../implementations/python/examples/persistent_exchange.py) |
| Kotlin/JVM | `0.1.0-alpha.2` (`tacr:tacr-kotlin`) | [Kotlin integration guide](../implementations/kotlin/docs/INTEGRATION_KOTLIN.md) | [`examples/integration`](../implementations/kotlin/examples/integration) |

Both libraries implement the same **TACR V1 Draft 2** wire protocol
([specification](../spec/v1/README.md), normative revision `cbd975a`; the
M6 clarifications there changed no frame bytes) and interoperate (M6 qualification,
[report](../implementations/interop/QUALIFICATION.md)). Library versions are
independent of the wire version. **The wire specification is not frozen**:
a later draft may change frame bytes, so peers must run compatible library
builds. These are development prereleases for experimental integration,
not stable public releases. TACR is licensed under the
[Apache License 2.0](../LICENSE).

## 1. Mental model

```
 sender application                         receiver application
 +----------------+    opaque frames via    +----------------+
 |  TACR engine   | ----------------------> |  TACR engine   |
 |  (source)      | <---------------------- |  (destination) |
 +----------------+    YOUR transport       +----------------+
```

* A **frame** is one complete TACR message (`bytes` / `ByteArray`). Deliver
  each frame as one unit; TACR does not need ordering, reliability or a
  continuous connection. Loss, duplication, reordering, delay and accidental
  corruption are tolerated.
* A **context** is a stable string you choose that names the peer or
  channel (for example a peer ID). Pass the same context with every frame
  from that peer, on every path. TACR keys transfers by (context, 16-byte
  transfer ID).
* Transmission is **receiver-driven**: the sender offers a manifest; the
  receiver explicitly accepts and then requests chunks with bitmaps; the
  sender answers only what was requested.

## 2. Choosing sizes and limits

* **B (budget)** is the largest encoded TACR frame your transport can carry
  *after* subtracting any envelope you add (encryption overhead, headers).
  Pick it from the transport: e.g. B = 4096 for a small-message channel,
  B = 65,536 for a local socket or file drop.
* **C (chunk size)** is the raw data per chunk, any integer from 1 to
  B − 36. C = B − 36 is the most efficient. The manifest must also fit in
  one frame, so B bounds the object size: for B = 4096, C = 4060 an object
  may have at most 126 chunks (511,560 bytes); for B = 65,536, C = 65,500
  at most 2,046 chunks (134,013,000 bytes). Larger objects need a larger B
  (the V1 limit is not a library quota; see
  [RESOURCE_LIMITS](../spec/v1/RESOURCE_LIMITS.md)) or application-level
  splitting.
* **Limits** (`Limits` / `EngineLimits`) are local resource policy: frame
  cap, object size, chunk count, number of active and pending transfers,
  storage and metadata. A receiver refuses offers whose B exceeds its
  frame cap. Lowering the frame cap while a transfer is active pauses that
  transfer for resources instead of silently wasting traffic; resume it
  after restoring the limit.

## 3. The integration loop

Both libraries expose the same operations (names differ slightly):

| Step | Python | Kotlin |
| --- | --- | --- |
| Start a transfer (sender) | `create_send(ctx, source, C, B)` | `send(ctx, sourceRef, C, B)` |
| Do bounded local work (hashing, verification, restore checks) | `step()` until `None` | `work(maxBytes)` while `hasWork()` |
| Take one outgoing frame | `pull()` → `(ctx, frame)` or `None` | `poll()` → `Outgoing` or `null` |
| Supply one incoming frame | `receive(ctx, frame)` | `receive(ctx, frame)` |
| See a new offer (receiver) | `result.offer`, or `offers()` | `TacrEvent.OfferReceived` in the result |
| Admit / refuse an offer | `accept(offer)` / `reject(offer)`, then `retry` to request chunks | `accept(offer, destRef)` / `reject(offer)`; requests missing chunks immediately by default (`requestMissing = false` defers to `retry`) |
| Request missing chunks / re-offer / resend completion | `retry(ctx, id, selection=None)` | `retry(key, selection)` |
| List missing chunks | `missing(ctx, id)` | `missing(key)` |
| Observe progress and outcome | `status(ctx, id)` | `status(key)` |
| Read the verified object | `verified_output(ctx, id)` | `openVerifiedOutput(key)` |
| Give up | `cancel(...)`, `expire(...)` | `cancel(key)`, `expire(key)` |
| Release storage and free terminal records | `release_output(...)` (receiver output), `purge(...)` | `releaseSource(key)` (sender); receiver output is application-owned once `releaseEligible`; `purge(key)` |

A minimal pump that each side runs whenever it has a chance to communicate:

```python
def pump(engine, transport):
    while engine.step() is not None:        # bounded local work
        pass
    for frame in transport.received():       # whatever arrived since last time
        result = engine.receive(CTX, frame)
        if result.offer is not None and my_policy_accepts(result.offer):
            engine.accept(result.offer)
    while (item := engine.pull()) is not None:
        ctx, frame = item
        transport.send(ctx, frame)
```

Retries are **yours**. On whatever schedule suits the transport (seconds
for a socket, hours for store-and-forward), call `retry` on each live
transfer: on the sender before the receiver has answered (re-offers the
manifest), on the receiver while chunks are missing (requests them),
after verification until acknowledged (resends COMPLETE). Invalid frames,
duplicates and retries never count as progress, so an inactivity deadline
based on the status progress counter (`progress` / `progressSequence`)
cannot be kept alive by junk traffic. When your deadline passes, call
`expire` or `cancel`.

## 4. Completion and release

1. The receiver writes each chunk durably before marking it valid, checks
   CRC-32C per chunk and SHA-256 over the whole object, and commits
   **VERIFIED** only when the full object matches. If CRC-valid chunks
   still produce a wrong whole-object digest (a CRC collision or silent
   corruption), the exceptional recovery path requests per-chunk SHA-256
   digests and repairs only the bad chunks automatically.
2. The receiver then sends COMPLETE; the sender commits **SENT_COMPLETE**
   (its status becomes release-eligible) and answers COMPLETE_ACK; the
   receiver commits **CONFIRMED**.
3. **Only report success to your application on VERIFIED / CONFIRMED.**
   Read the object through the verified-output view, copy or hand it off
   idempotently (completion may be observed more than once after restarts),
   then release the output.
4. The sender may delete or modify its source **only** once the status says
   release-eligible (or after you cancel/expire). Until then the source must
   stay byte-for-byte immutable; a detected change fails the transfer as
   SOURCE_CHANGED rather than corrupting the receiver.
5. Terminal records are kept so late duplicates are recognized. Purge them
   with your own retention policy (e.g. days). After purge, an old offer of
   the same ID would look new.

## 5. Persistence and restart

Use the file-backed stores for anything that must survive a restart:
Python `SQLiteStore(path)`; Kotlin `FileStateStore(dir)` with
`DirectoryStorage`. Keep each store private to one engine.

After a crash or restart, open the same store and construct a new engine.
Active receivers re-check (Python always; Kotlin after an unclean stop)
every chunk previously marked valid before accepting new input. While a
transfer is restoring or paused, frames for it are silently dropped
(a resource-paused receiver may still detect a conflicting offer and fail
the transfer). Then
**your application must** reapply its deadlines and call `retry` on live
transfers. Pending (not yet accepted) offers are not persisted; the sender's
re-offer recreates them. The durability contract: a chunk is never recorded
valid before its bytes are durable, and success is never reported before a
durable VERIFIED. Crash recovery may redo work but never skips it.

## 6. Security and transport layering

TACR provides **integrity against accidental corruption, not
authentication**. CRC-32C and SHA-256 are unkeyed; a malicious peer can
forge valid frames, and transfer IDs are not secrets. If peers are not
trusted or the channel is not private:

* wrap each frame in your own authenticated encryption (AEAD) or signature
  layer *outside* TACR, and subtract its overhead when choosing B;
* authenticate the peer and map it to the context string yourself;
* decide admission (`accept` / `reject`) from your own authorization policy,
  looking at the offered object size and budget;
* keep resource limits finite; they bound what an untrusted peer can make
  you store or compute.

TACR treats all input as untrusted for memory safety and resource bounds:
malformed frames are rejected before allocation, with no reply.

## 7. What TACR guarantees and what it does not

Guaranteed (by the specification and exercised by both implementations):
byte-exact reconstruction or an explicit failure, never false success;
recovery from loss, duplication, reordering, delay, corruption, process
restarts and transport changes as long as the application keeps retrying
and messages eventually get through; bounded memory independent of object
size; explicit terminal outcomes and cleanup.

Not provided: completion under permanent communication failure;
authentication, encryption, peer identity or authorization; compression;
exactly-once external side effects (make your hand-off idempotent);
automatic timers, pacing or congestion control.

## 8. Platform status of the 0.1.0 prereleases

| Item | Status |
| --- | --- |
| Python | CPython 3.11+; tested 3.12.3 on x86-64 Linux, SQLite 3.45.1. No dependencies. POSIX required for the SQLite store. |
| Kotlin/JVM | Java 8 bytecode, kotlin-stdlib only; tested OpenJDK 21 on x86-64 Linux. POSIX rename semantics required for the file store (not Windows). |
| Android | **Not verified.** Assumptions and gaps are listed in the Kotlin guide. Use an application integration to qualify a device before claiming support. |
| Durability | Process kill and restart qualified on ext4. Physical power loss is **not** qualified. |
| Wire format | V1 Draft 2, **unfrozen**. |
