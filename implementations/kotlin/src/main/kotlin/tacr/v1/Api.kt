package tacr.v1

import tacr.core.ByteDestination
import tacr.core.ByteSource
import java.io.IOException

/** Local key: (application context, transfer ID). The context is an opaque local routing handle, never on the wire. */
public data class TransferKey(val context: String, val transferId: TransferId) {
    override fun toString(): String = "$context/$transferId"
}

public enum class Role { SENDER, RECEIVER }

/** Lifecycle phases (STATE_MACHINE). */
public enum class Phase {
    PREPARING, OFFERED, SENT_COMPLETE,
    RECEIVING, VERIFY_NORMAL, WAIT_RECOVERY, SCAN_RECOVERY, REPAIR, VERIFY_REPAIR,
    VERIFIED, VERIFIED_UNCONFIRMED_EXPIRED, CONFIRMED,
    FAILED, ABANDONED;

    /** Receiver phases with retained verified success. */
    public val isVerified: Boolean get() = this == VERIFIED || this == VERIFIED_UNCONFIRMED_EXPIRED || this == CONFIRMED

    /** Phases whose record may be purged. */
    public val isPurgeable: Boolean
        get() = this == SENT_COMPLETE || this == CONFIRMED || this == VERIFIED_UNCONFIRMED_EXPIRED ||
            this == FAILED || this == ABANDONED

    public val isActive: Boolean
        get() = this == PREPARING || this == OFFERED || this == RECEIVING || this == VERIFY_NORMAL ||
            this == WAIT_RECOVERY || this == SCAN_RECOVERY || this == REPAIR || this == VERIFY_REPAIR
}

/** Local outcomes. Names are local API choices; none has a wire representation. */
public enum class Reason {
    /** Local resource limit or policy refused the operation. */
    RESOURCES,
    STALE_OFFER,
    MANIFEST_CONFLICT,
    RECOVERY_CONFLICT,
    INTEGRITY_INCONSISTENCY,
    SOURCE_CHANGED,
    FATAL_IO,
    CANCELLED,
    TIMEOUT,
    /** Retryable I/O failure (operation may be retried by the application). */
    IO,
    /** Key already used by a local role or by a retained originated transfer. */
    ID_COLLISION,
    INVALID_ARGUMENT,
    NOT_FOUND,
    WRONG_STATE,
}

/** Why an active transfer is paused. Only explicit [TacrEngine.resume] continues it. */
public enum class PauseCause {
    /** Hard input frame cap is below the retained B, or other local resources are unavailable. */
    RESOURCES,
    /** Retryable storage I/O failure. */
    IO,
}

/** Point-in-time status of one transfer. */
public data class TransferStatus(
    val key: TransferKey,
    val role: Role,
    val phase: Phase,
    val reason: Reason?,
    val length: Long,
    val chunkSize: Long,
    val budget: Long,
    val chunkCount: Int,
    /** Durably validated chunks (receiver) or 0 (sender). */
    val validatedCount: Int,
    val verified: Boolean,
    val confirmed: Boolean,
    val paused: PauseCause?,
    /** Restore revalidation in progress: no wire processing or progress reporting yet. */
    val restoring: Boolean,
    /** Source (sender) or destination (receiver) may be released by the application. */
    val releaseEligible: Boolean,
    /** Engine currently holds an open handle on the source (sender). */
    val sourceOpen: Boolean,
    /** Increments on committed progress only (validated chunk, forward phase or terminal transition). */
    val progressSequence: Long,
    /** Completed full recovery-list source passes in this incarnation (sender). */
    val completedRecoveryPasses: Int,
    val storageRef: String?,
    val policyTag: String,
)

/** A live, unaccepted offer. Identity of this object is the handle; it is retired on accept/reject/expiry/restart. */
public class PendingOffer internal constructor(
    public val key: TransferKey,
    public val manifest: Manifest,
) {
    override fun toString(): String = "PendingOffer($key, L=${manifest.length}, C=${manifest.chunkSize}, B=${manifest.budget})"
}

/** Application-observable events, returned from the call that caused them. */
public sealed class TacrEvent {
    public abstract val key: TransferKey

    public data class OfferReceived(val offer: PendingOffer) : TacrEvent() {
        override val key: TransferKey get() = offer.key
    }

    /** A different valid MANIFEST arrived at a pending key; the original handle and bytes are unchanged. */
    public data class OfferConflict(val offer: PendingOffer, val candidate: Manifest) : TacrEvent() {
        override val key: TransferKey get() = offer.key
    }

    public data class Progress(override val key: TransferKey, val validated: Int, val total: Int) : TacrEvent()
    public data class PhaseChanged(override val key: TransferKey, val phase: Phase, val reason: Reason?) : TacrEvent()
    public data class Paused(override val key: TransferKey, val cause: PauseCause, val detail: String) : TacrEvent()
}

/** Result of supplying one incoming frame. [violation] is null when the frame was valid and handled. */
public data class ReceiveResult(
    val violation: Violation?,
    val key: TransferKey?,
    val events: List<TacrEvent>,
) {
    val accepted: Boolean get() = violation == null
}

/** One outgoing frame for the application to deliver in [key]'s context. */
public class Outgoing(public val key: TransferKey, public val type: MessageType, public val frame: ByteArray)

public sealed class SendResult {
    public data class Created(val key: TransferKey) : SendResult()
    public data class Refused(val reason: Reason, val detail: String) : SendResult()
}

public sealed class AcceptResult {
    public data class Accepted(val key: TransferKey) : AcceptResult()
    public data class Refused(val reason: Reason, val detail: String) : AcceptResult()
}

/** Result of a bounded [TacrEngine.work] call. */
public data class WorkResult(val events: List<TacrEvent>, val bytesProcessed: Long, val moreWork: Boolean)

/** What an adapter knows about destination integrity after an unclean restart. */
public sealed class RestoreIntegrity {
    /** The adapter guarantees every previously synced range is intact (e.g. isolating or journaled storage). */
    public object Intact : RestoreIntegrity()

    /** Only these byte ranges `[start, endExclusive)` may have been affected. */
    public class Affected(public val ranges: List<LongRange>) : RestoreIntegrity()

    /** The adapter cannot bound affected ranges: every validated chunk is re-read. */
    public object Unknown : RestoreIntegrity()
}

/**
 * Application-owned storage, addressed by stable reference strings that the
 * engine persists. The engine never deletes application objects; it reports
 * release eligibility instead. Throw [tacr.core.FatalStorageException] for
 * non-retryable failures (for example a missing destination) and any other
 * [IOException] for retryable ones.
 */
public interface StorageResolver {
    /** Opens the immutable source. Must reopen with the same identity after restart. */
    @Throws(IOException::class)
    public fun openSource(ref: String): ByteSource

    /** Reserves a new private destination of exactly [length] bytes (explicit acceptance only). */
    @Throws(IOException::class)
    public fun createDestination(ref: String, length: Long): ByteDestination

    /** Reopens an existing destination after restart or resume. */
    @Throws(IOException::class)
    public fun openDestination(ref: String, length: Long): ByteDestination

    /** Integrity knowledge after an unclean restart or failed write. Default: unknown. */
    public fun restoreIntegrity(ref: String): RestoreIntegrity = RestoreIntegrity.Unknown

    /** Read-only access to verified output. */
    @Throws(IOException::class)
    public fun openOutput(ref: String, length: Long): ByteSource = openDestination(ref, length)
}

/**
 * Finite local resource policy. All limits are local; none is a wire limit.
 * See README for the documented general-purpose baseline profile.
 */
public data class EngineLimits(
    /** Hard input frame cap; also the largest B this engine will originate. At most Int.MAX_VALUE - 8 on the JVM. */
    val maxFrameBytes: Long = 1L shl 20,
    val maxObjectLength: Long = 1L shl 33,
    val maxChunks: Int = 1 shl 20,
    val maxPendingOffers: Int = 16,
    val maxPendingOffersPerContext: Int = 8,
    val maxActiveTransfers: Int = 32,
    val maxActivePerContext: Int = 16,
    /** Retained terminal records (all roles). New work is refused at the limit until the application purges. */
    val maxRetainedRecords: Int = 4096,
    /** Sum of L over active receiver destinations. */
    val maxReceiveStorageBytes: Long = 1L shl 34,
    /** Budget for manifests, reserved recovery caches and bitmaps of pending and active work. */
    val maxMetadataBytes: Long = 256L shl 20,
    /** Bytes of I/O per job step and size of the shared I/O buffer. */
    val workStepBytes: Int = 64 * 1024,
) {
    init {
        require(maxFrameBytes in 32..(Int.MAX_VALUE - 8).toLong()) { "maxFrameBytes out of range" }
        require(maxObjectLength >= 0 && maxChunks >= 0 && maxPendingOffers >= 0 && maxPendingOffersPerContext >= 0)
        require(maxActiveTransfers >= 0 && maxActivePerContext >= 0 && maxRetainedRecords >= 0)
        require(maxReceiveStorageBytes >= 0 && maxMetadataBytes >= 0 && workStepBytes >= 64)
    }

    public companion object {
        /** RESOURCE_LIMITS general-purpose baseline: both roles, B ≤ 65536, L ≤ 1 MiB, one active transfer. */
        public val BASELINE: EngineLimits = EngineLimits(
            maxFrameBytes = 65536, maxObjectLength = 1L shl 20, maxChunks = 2046,
            maxPendingOffers = 1, maxPendingOffersPerContext = 1,
            maxActiveTransfers = 2, maxActivePerContext = 2,
            maxRetainedRecords = 16, maxReceiveStorageBytes = 1L shl 20,
            maxMetadataBytes = 1L shl 20, workStepBytes = 16 * 1024,
        )
    }
}

/** Durable boundaries at which a test or process-kill harness may stop execution. */
public enum class CutPoint {
    /** Before an atomic state-store blob write / delete. */
    STATE_WRITE_BEFORE,
    /** After an atomic state-store blob write / delete returned. */
    STATE_WRITE_AFTER,
    /** Receiver chunk bytes written, barrier not yet complete. */
    CHUNK_WRITTEN,
    /** Receiver chunk bytes durable, validated bit not yet committed. */
    CHUNK_DURABLE,
    /** Verified destination sealed (synced), VERIFIED not yet committed. */
    SEALED,
    /** Recovery scan finished; REPAIR / VERIFY_REPAIR checkpoint not yet committed. */
    SCAN_CHECKPOINT,
}

/** Fault-injection hook (tests, process-kill qualification). Must not be used to alter behaviour otherwise. */
public fun interface FaultHook {
    public fun at(point: CutPoint, key: TransferKey, detail: String)
}
