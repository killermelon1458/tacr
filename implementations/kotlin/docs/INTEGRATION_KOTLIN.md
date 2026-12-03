# Integrating TACR V1 in Kotlin/JVM

Library `0.1.0-alpha.1` is a development prerelease. It implements the TACR V1
specification at revision `0afdc1ff9bf2928e71a0708ace9517a31080f35f`. It
also conforms to `cbd975a`, which adds text-only M6 clarifications: live
frame-cap pause (K-01) and input to restoring or paused transfers (D2R-11,
K-02). The specification is a development draft and is **not frozen**. The library version is not the
TACR wire version. No license has been assigned yet.

## Dependency

| Item | Value |
| --- | --- |
| Coordinates | `tacr:tacr-kotlin:0.1.0-alpha.1` |
| Repository | Local only. `./gradlew publish` in `implementations/kotlin` writes a Maven layout to `build/repo`. Nothing is uploaded or published anywhere. |
| Runtime dependency | `org.jetbrains.kotlin:kotlin-stdlib:2.2.10` (which brings `org.jetbrains:annotations:13.0`). Nothing else. |
| Bytecode | Java 8 (class file 52), compiled against the Java 8 API surface (`-Xjdk-release=1.8`). |
| JDK APIs | `MessageDigest` (SHA-256), `SecureRandom`, `RandomAccessFile`/`FileChannel.force`, `java.io.File`. `java.nio.file` appears only in a guarded directory-fsync helper. |
| Tested runtime | OpenJDK 21 on Linux x86-64 (ext4). No other JDK has been tested. |

Gradle:

```kotlin
repositories { maven { url = uri("/path/to/tacr/implementations/kotlin/build/repo") } }
dependencies { implementation("tacr:tacr-kotlin:0.1.0-alpha.1") }
```

The interop test driver (`tacr-interop-driver.jar`) is test tooling. It is
not part of the published library.

A complete runnable application lives in
[`examples/integration`](../examples/integration). It is a separate Gradle
build that consumes the local repository. Run it with
`cd examples/integration && ../../gradlew run`, or from a copy with
`-PtacrRepo=<repo dir>`. The example:
- exchanges frames in memory;
- uses file-backed persistence;
- admits an offer explicitly;
- restarts the receiver once mid-transfer;
- ends with verified output, the acknowledgment, and a purge.

## Responsibilities

**The application owns:**
- transport and message delivery, one frame per message;
- the routing *context* string that identifies the peer or channel;
- admission decisions;
- scheduling and timing: retries, deadlines, retention;
- source and destination objects;
- authentication and encryption, if needed. TACR provides integrity, not
  authenticity.

**The engine owns** protocol state and durability ordering. It starts no
threads or timers and has no clock. All calls serialize on one internal lock.

## API

```kotlin
val engine = TacrEngine.open(
    FileStateStore(File(appDir, "tacr-state")),            // durable protocol records
    DirectoryStorage(sourceDir, File(appDir, "received")),  // application objects, by reference
    EngineLimits(),                                         // local resource policy
)
```

| Purpose | Call | Notes |
| --- | --- | --- |
| Send | `send(context, sourceRef, chunkSize, budget)` → `SendResult.Created(key)` or `Refused(reason)` | `budget` (B) is the largest frame the transport carries; `chunkSize` (C) is any valid value up to B − 36. The source must stay immutable until release. |
| Feed input | `receive(context, frame)` → `ReceiveResult(violation, key, events)` | Pass one complete message per call. Invalid input has no effect and produces no reply; `violation` names the check that failed. |
| Admission | `TacrEvent.OfferReceived(offer)`, then `accept(offer, destinationRef)`; or `reject(offer)` / `expireOffer(offer)` | Admission is always explicit. Offer handles are single-use and do not survive a restart. `accept(..., requestMissing = false)` defers the first data request to `retry`. |
| Output | `poll(context?)` → `Outgoing(key, type, frame)` or null | Returns one frame per call; nothing is queued ahead of time. Deliver `frame` under `key.context`. |
| Local work | `work(maxBytes)`, `hasWork()` | Bounded hashing, verification and restore revalidation. At most one local transition per call. |
| Retry | `retry(key, selection?)`, `request(key, indexes)` | Per state: reoffer (sender), request missing chunks (receiver), resend REQUEST_RECOVERY, or resend COMPLETE. During restore revalidation the retry is deferred, not lost. |
| Status | `status(key)` → `TransferStatus` | Includes `phase`, `reason`, `validatedCount`, `paused`, `restoring`, `progressSequence` and `releaseEligible`. `progressSequence` changes only on committed forward progress; use it for inactivity deadlines. |
| Verified output | `openVerifiedOutput(key)` | Read-only, available once the phase is VERIFIED, VERIFIED_UNCONFIRMED_EXPIRED or CONFIRMED. |
| Completion / ACK | automatic | The receiver sends COMPLETE once VERIFIED is durable. The sender commits SENT_COMPLETE and sends COMPLETE_ACK. The receiver commits CONFIRMED. If the ACK is lost, `retry` on the receiver resends COMPLETE, and the sender answers duplicates from its retained record. |
| Expiry / cancel | `expire(key)`, `cancel(key)`, `abandon(key, reason)` | Commits ABANDONED. A VERIFIED record becomes VERIFIED_UNCONFIRMED_EXPIRED instead; success is never downgraded. |
| Limits | `EngineLimits(...)` at open; `updateLimits(newLimits)` at runtime | If an active transfer no longer fits the limits (B over the frame cap, or object or chunk count over its limit), it is **paused for RESOURCES**: it requests and accepts no data, and its geometry is kept. After limits allow again, continue it with `resume(key)` or abandon it. |
| Resume | `resume(key)` | For transfers paused for I/O or resources. |
| Release | `status(key).releaseEligible`, `releaseSource(key)` | The engine never deletes application objects. It reports when the source (sender) or destination (receiver) is no longer needed. |
| Purge | `purge(key)` | Removes a terminal (or quarantined) record and the engine's recognition of its ID. An old MANIFEST can then arrive as a fresh offer. |
| Inspection | `transfers()`, `missing(key)`, `pendingOffers()`, `quarantined()`, `referencedStorage()`, `rejectionCounts()` | |

## Persistence and restart

**Storage:**
- `FileStateStore(dir)` writes each record atomically: temp file, fsync,
  rename, then directory fsync.
- It requires POSIX rename-over-existing semantics: Linux, Android or macOS.
  It does not support Windows.
- Keep the directory private to one engine instance.

**Durability ordering:**
- Chunk bytes are synced before their validated bit is committed.
- VERIFIED is committed only after the destination is synced.
- A terminal state is committed before any handle is released.

**Restart:**
- Construct a new engine on the same store and resolver with
  `TacrEngine.open`.
- After an **unclean** stop, meaning no `close()`, every chunk previously
  marked validated is read back and checked before that transfer accepts
  input again. A storage adapter can narrow this by implementing
  `StorageResolver.restoreIntegrity`. After an orderly `close()` the check is
  skipped.
- While a transfer is being restored or paused, frames for it are dropped
  without any effect or reply. Your application's retry recovers them.
- After open, reapply your own policy: call `retry` for live transfers and
  restart deadlines. Pending offers are not persisted; the sender's reoffer
  recreates them.

**Damaged records:**
- A record that is damaged or impossible fails closed: it is **quarantined**,
  never trusted, and it blocks new offers under its ID until `purge`.
- Restore reads are bounded before allocation.

Measured cost and evidence are in [QUALIFICATION.md](../QUALIFICATION.md).
That covers simulated crash enumeration, real SIGKILL, and cross-language
runs with process kills. **It does not cover physical power-loss testing.**

## Android

Production Android support is **not claimed**.

**Assumptions the code is built on:**
- The library is Java 8 bytecode and uses only the Java 8 API surface. The
  build enforces this.
- It has no reflection, native code or threads.
- CRC-32C is pure Kotlin, so it does not need `java.util.zip.CRC32C`, which
  requires API 26.
- Directory fsync uses `java.nio.file` (API 26+). On older runtimes the
  `LinkageError` is caught and `FileStateStore.directorySyncSupported`
  becomes false. Rename durability then depends on the filesystem's own
  ordering, which is a weaker guarantee.

**Unverified:**
- whether D8/R8 dexing or shrinking works (no keep rules are provided or
  tested);
- which API levels it runs on;
- behaviour on ART;
- durability on device storage (f2fs, ext4 on eMMC/UFS) and across power
  loss;
- device performance, memory and battery.

No device or emulator has been used.

Before relying on this library on Android, run the test suite, or at least
the examples and a restart test, on the target devices.
