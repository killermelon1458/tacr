# TACR V1 — Kotlin implementation

An independent Kotlin/JVM implementation of TACR V1 (Transport-Agnostic Chunking
and Reconstruction). It was built against specification commit
`0afdc1ff9bf2928e71a0708ace9517a31080f35f` (Draft 2 implementation baseline
`ddd4329`) on branch `impl/kotlin-v1`.

It also conforms to `cbd975a`, which adds text-only M6 clarifications
(K-01, D2R-11, K-02) with no wire, fixture or vector change.

Status: independent qualification (M1–M5) is complete. Cross-language
interoperability testing against the Python implementation (M6) has been
run; see the M6 section of QUALIFICATION.md. The specification is a
development draft and is not frozen. See [QUALIFICATION.md](QUALIFICATION.md)
for the evidence and the limitations.

Licensed under the [Apache License 2.0](LICENSE) (SPDX `Apache-2.0`), like the rest of the
TACR repository. The library and sources jars carry the license in `META-INF/LICENSE`,
and the POM declares it.

## Requirements and dependencies

| Item | Value |
| --- | --- |
| Runtime dependency | `org.jetbrains.kotlin:kotlin-stdlib:2.2.10` (plus `org.jetbrains:annotations:13.0`). Nothing else. |
| Library bytecode | Java 8 (class file 52), compiled with `-Xjdk-release=1.8`, so only the Java 8 API surface can be referenced. |
| JDK APIs used | `java.security.MessageDigest` (SHA-256), `java.security.SecureRandom`, `java.io.RandomAccessFile` / `FileChannel.force`, `java.io.File`. In the main sources, `java.nio.file` is used only by the isolated directory-fsync helper, which is guarded. |
| CRC-32C | Pure Kotlin (slicing-by-8). `java.util.zip.CRC32C` is not used because it needs Java 9 or Android API 26. |
| Build | Gradle 9.4.0 wrapper; Kotlin 2.2.10; any JDK 17+ to run Gradle (tested with OpenJDK 21.0.13). |
| Tests | JUnit 5.14.5, compiled for JVM 21. Tests may use newer JDK APIs for independent cross-checks. |

### JVM and Android compatibility (honest scope)

- **Tested:** OpenJDK 21 on Linux x86-64 (ext4 on a SATA SSD).
- **Not tested:** any Android device or emulator, ART, D8/R8 dexing, or any JDK
  other than 21. Compiling to Java 8 bytecode against the Java 8 API surface is
  a precondition for old Android, not evidence of it. Android compatibility is
  **unverified**.
- Known Android-relevant behaviour:
  - Directory fsync uses `java.nio.file` (Android API 26+). On older runtimes
    the `LinkageError` is caught and `FileStateStore.directorySyncSupported`
    becomes `false`. Rename durability then depends on the filesystem's own
    ordering, which is a weaker, documented guarantee.
  - `FileStateStore` requires POSIX rename-over-existing semantics (Linux,
    Android, macOS). It does not support Windows.
  - The engine never starts threads or timers.

## Build and test

```sh
cd implementations/kotlin
./gradlew test                      # all tests (~1 min; ProcessKillTest spawns child JVMs)
python3 scripts/test-summary.py -v  # per-class counts from build/test-results
./gradlew test --tests 'tacr.v1.PropertyTest'   # one class
./gradlew bench -PbenchArgs="/path/to/scratch 100,1024" -PbenchHeap=64m   # benchmarks (writes 2× each size)
```

The test task reads the shared fixtures from `../../spec/v1/test-vectors` via
the `tacr.spec.dir` system property.

## Packages

| Package | Contents | V1 knowledge |
| --- | --- | --- |
| `tacr.core` | Covers:<ul><li>`ChunkLayout` (checked unsigned chunk math)</li><li>`Crc32c` and `Sha256`</li><li>`ByteSource` / `ByteDestination` with bounded views, plus memory and file adapters</li><li>`ChunkBitmap`</li><li>`ChunkPass` (bounded incremental hashing)</li><li>`Reconstructor` (write → barrier → publish)</li></ul> | none |
| `tacr.v1` | Covers:<ul><li>`Wire` (envelope, the eight message types, tags)</li><li>`Manifest` and `Capacity`</li><li>`TacrEngine`, both roles</li><li>Public API types</li><li>The persisted record codec</li></ul> | all |
| `tacr.store` | Covers:<ul><li>`StateStore` (memory, file)</li><li>`DirectoryStorage` (file-backed `StorageResolver`)</li></ul> | none (opaque blobs) |

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Using the engine

The application owns transport, timing, admission and retention. The engine
owns protocol state and durability ordering.

```kotlin
val engine = TacrEngine.open(
    FileStateStore(File(appDir, "tacr-state")),        // durable protocol records
    DirectoryStorage(outgoingDir, File(appDir, "in")),  // application-owned objects, addressed by reference
    EngineLimits(),                                    // local resource policy
)

// Sender: offer an immutable object; B is the transport's per-message budget.
val key = (engine.send(context = "peer-42", sourceRef = "report.bin", chunkSize = 65_000, budget = 65_536)
    as SendResult.Created).key

// Every frame the transport delivers, under the context identifying the peer or channel:
val r = engine.receive("peer-42", bytes)
for (e in r.events) if (e is TacrEvent.OfferReceived) engine.accept(e.offer, "incoming.bin")   // admission is the app's choice

// The application's loop:
engine.work(1 shl 20)                  // bounded hashing / verification / restore work
engine.poll("peer-42")?.let { transport.send(it.frame) }   // one frame per call, nothing queued ahead
engine.retry(key)                      // app retry policy (reoffer, request holes, resend COMPLETE ...)
engine.expire(key)                     // app inactivity deadline (use status().progressSequence)
engine.purge(key)                      // app retention policy for terminal records
engine.close()                         // orderly shutdown (lets the next open skip revalidation)
```

A complete runnable example is
[`FileTransferExample.kt`](src/test/kotlin/tacr/examples/FileTransferExample.kt).
It runs as part of `./gradlew test`.

### API summary (`tacr.v1.TacrEngine`)

| Call | Purpose |
| --- | --- |
| `open(store, resolver, limits, hook?, random?)` | Restore every persisted record. If the previous session was unclean, active receivers are revalidated before they resume. |
| `send(context, sourceRef, C, B, id?, policyTag)` | Create a sender. Preparation runs in `work()`. The MANIFEST is scheduled only after it has been committed. |
| `receive(context, frame)` | Process one frame. Returns `ReceiveResult(violation?, key, events)`. Invalid input causes no mutation, reply or progress. |
| `poll(context?)` | Next outgoing frame (round-robin across transfers). |
| `work(maxBytes)` / `hasWork()` | Bounded local jobs. |
| `pendingOffers()`, `accept(offer, destRef, requestMissing)`, `reject`, `expireOffer` | Admission. An offer handle is single-use and does not survive restart. |
| `retry(key, selection?)`, `request(key, indexes)` | Application retry, and custom chunk selection. |
| `expire`, `cancel`, `abandon(key, reason)` | Local termination (ABANDONED). VERIFIED becomes VERIFIED_UNCONFIRMED_EXPIRED; success is never downgraded. |
| `resume(key)` | Resume a paused transfer (I/O failure or reduced resources), with revalidation if bytes are uncertain. |
| `purge(key)` | Remove a terminal or quarantined record. Recognition of its ID is lost. |
| `status`, `validated`, `missing`, `pendingData`, `transfers`, `manifest`, `manifestTag`, `quarantined`, `referencedStorage`, `rejectionCounts` | Inspection. |
| `openVerifiedOutput(key)` | Read-only access to verified output. |

### Storage ownership

- Sources and destinations belong to the application and are reached through
  `StorageResolver` by reference string. The engine never deletes them.
- `status().releaseEligible` reports when the engine no longer needs an object.
- `referencedStorage()` supports the application's orphan reconciliation.
- Implement `StorageResolver.restoreIntegrity` to return `Intact` or
  `Affected(ranges)` if your storage can tell what an unclean stop may have
  damaged. The default, `Unknown`, forces a full readback of every validated
  chunk.

### Local limits

`EngineLimits()` defaults:

| Limit | Default |
| --- | --- |
| Frame cap and largest originated B | 1 MiB |
| Largest object L | 8 GiB |
| Chunks per transfer | 2^20 |
| Pending offers | 16 (8 per context) |
| Active transfers | 32 (16 per context) |
| Retained terminal records | 4096 |
| Total active receive storage | 16 GiB |
| Metadata budget | 256 MiB |
| I/O per work step | 64 KiB |

`EngineLimits.BASELINE` is the documented configuration for the
RESOURCE_LIMITS general-purpose baseline: both roles, B ≤ 65536, L ≤ 1 MiB,
one active transfer per role.

### Threading

- All public methods serialize on one internal lock. Calls are safe from
  multiple threads but are not concurrent.
- A call blocks on storage I/O for at most one frame or one work step.
- The engine owns no thread, timer or clock.

## Release 0.1.0-alpha.2 (development prerelease)

- Build the library and publish it to a local Maven repository: `./gradlew publish`. Output goes to `build/repo`; nothing is uploaded.
- Coordinates: `tacr:tacr-kotlin:0.1.0-alpha.2`. The release includes a sources jar. The only runtime dependency is kotlin-stdlib (Apache-2.0).
- `0.1.0-alpha.2` differs from `0.1.0-alpha.1` only in license metadata and version; the library code is unchanged.
- Integration guide: [docs/INTEGRATION_KOTLIN.md](docs/INTEGRATION_KOTLIN.md).
- Standalone example: [examples/integration](examples/integration).
- The interop test driver (`./gradlew interopJar`) is separate and is not published.
