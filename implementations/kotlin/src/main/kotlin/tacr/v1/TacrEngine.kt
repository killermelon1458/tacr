package tacr.v1

import tacr.core.ByteDestination
import tacr.core.ByteSource
import tacr.core.Bytes
import tacr.core.ChunkBitmap
import tacr.core.ChunkExpectation
import tacr.core.ChunkOutcome
import tacr.core.ChunkPass
import tacr.core.FatalStorageException
import tacr.core.ProgressPublisher
import tacr.core.Reconstructor
import tacr.core.Sha256
import tacr.core.ShortReadException
import tacr.store.StateStore
import java.io.IOException
import java.security.SecureRandom
import java.util.TreeMap

/**
 * TACR V1 protocol engine for both roles.
 *
 * The engine owns no thread, timer, socket or clock. The application:
 *  - supplies each incoming frame with its context ([receive]),
 *  - pulls outgoing frames one at a time ([poll]),
 *  - runs bounded local work ([work]) for hashing, verification and scans,
 *  - decides admission ([accept] / [reject]), retries ([retry]), deadlines
 *    ([expire] / [cancel]) and retention ([purge]).
 *
 * All public methods are serialized on one lock, which satisfies per-key
 * serialization. Calls may block on storage I/O for at most one frame or one
 * work step; run the engine on a worker thread if that matters.
 */
public class TacrEngine private constructor(
    private val store: StateStore,
    private val resolver: StorageResolver,
    limits: EngineLimits,
    private val hook: FaultHook?,
    private val random: SecureRandom,
) {
    private val lock = Any()

    /** Current local limits. Changing them never changes retained geometry. */
    public var limits: EngineLimits = limits
        private set

    private val transfers = HashMap<TransferKey, Transfer>()
    private val bySerial = TreeMap<Long, Transfer>()
    private val pending = LinkedHashMap<TransferKey, PendingOffer>()
    private val quarantine = LinkedHashMap<String, String>()
    private val quarantinedKeys = HashSet<TransferKey>()
    private val originated = HashSet<TransferId>()
    private var serial = 0L
    private var pollCursor = Long.MIN_VALUE
    private var workCursor = Long.MIN_VALUE
    private var buffer = ByteArray(limits.workStepBytes)
    private var closed = false
    private val diagnostics = IntArray(Violation.values().size)

    /** Events produced while restoring persisted records in [open]. */
    public var restoreEvents: List<TacrEvent> = emptyList()
        private set

    /** Whether the previous session ended cleanly (no restore revalidation needed). */
    public var previousSessionClean: Boolean = true
        private set

    // ===================================================================== state

    private inner class Transfer(val key: TransferKey, val role: Role) {
        val storeKey: String = Keys.storeKey(key)
        val serialNo: Long = ++serial
        var phase: Phase = Phase.PREPARING
        var reason: Reason? = null
        var storageRef: String = ""
        var policyTag: String = ""
        var length = 0L
        var chunkSize = 0L
        var budget = 0L
        var manifest: Manifest? = null
        var tag: ByteArray? = null
        var wholeDigest: ByteArray? = null
        var manifestBinding: ByteArray? = null
        var recoveryList: ByteArray? = null
        var recoveryBinding: ByteArray? = null
        var validated: ChunkBitmap? = null

        // volatile, per incarnation
        var source: ByteSource? = null
        var dest: ByteDestination? = null
        var pendingData: ChunkBitmap? = null
        var dataCursor = -1
        var manifestPending = false
        var recoveryPending = false
        var recoveryFrame: ByteArray? = null
        var ackPending = false
        var completePending = false
        var selection: ChunkBitmap? = null
        var classCursor = 0
        var job: Job? = null
        var paused: PauseCause? = null
        var restoring = false
        /** Application retry received while restoring; applied when revalidation completes (volatile). */
        var retryAfterRestore = false
        var retryAfterRestoreSelection: Collection<Int>? = null
        var needsRevalidation = false
        var progressSeq = 0L
        var recoveryPasses = 0
        var releaseEligible = false

        val chunkCount: Int
            get() = manifest?.chunkCount ?: if (chunkSize > 0) Capacity.chunkCount(length, chunkSize).toInt() else 0

        fun record(
            phase: Phase = this.phase,
            reason: Reason? = this.reason,
            validated: ChunkBitmap? = this.validated,
            manifestBinding: ByteArray? = this.manifestBinding,
            recoveryBinding: ByteArray? = this.recoveryBinding,
            wholeDigest: ByteArray? = this.wholeDigest,
        ) = StateRecord(
            role, phase, reason, key.context, key.transferId, storageRef, policyTag, length, chunkSize, budget,
            tag, wholeDigest, manifestBinding, recoveryBinding, validated,
        )
    }

    private class Job(val kind: Kind, val pass: ChunkPass, val onDone: (MutableList<TacrEvent>) -> Unit) {
        enum class Kind { PREPARE, RECOVERY, VERIFY, SCAN, REVALIDATE }
    }

    /** Aborts a job with a terminal reason. */
    private class JobAbort(val reason: Reason) : Exception(reason.name, null, false, false)

    // ================================================================ lifecycle

    public companion object {
        /**
         * Opens an engine over [store], restoring every persisted record.
         * Pending offers do not survive restart. If the previous session did not
         * end with [close], active receivers are revalidated before they resume.
         */
        @JvmStatic
        @JvmOverloads
        @Throws(IOException::class)
        public fun open(
            store: StateStore,
            resolver: StorageResolver,
            limits: EngineLimits = EngineLimits(),
            hook: FaultHook? = null,
            random: SecureRandom = SecureRandom(),
        ): TacrEngine {
            val e = TacrEngine(store, resolver, limits, hook, random)
            e.restoreAll()
            return e
        }
    }

    private fun restoreAll() {
        val clean = store.beginSession()
        previousSessionClean = clean
        val events = ArrayList<TacrEvent>()
        for (sk in store.keys()) safeLoad(sk, !clean, events)
        restoreEvents = events
    }

    /**
     * Orderly shutdown. Marks the session clean only if no transfer has
     * uncertain stored bytes, so the next [open] can skip revalidation.
     */
    @Throws(IOException::class)
    public fun close(): Unit = synchronized(lock) {
        if (closed) return
        var uncertain = transfers.values.any { it.needsRevalidation }
        for (t in transfers.values) {
            // A failed final barrier leaves stored bytes uncertain: keep the session unclean.
            t.dest?.let { if (runCatching { it.sync() }.isFailure) uncertain = true }
            closeHandles(t)
        }
        closed = true
        if (!uncertain) store.endSession()
    }

    /**
     * Replaces local limits. Retained B and chunk geometry are unchanged. As on
     * restore, an active receiver whose retained B now exceeds the frame cap is
     * paused for resources (returned as [TacrEvent.Paused]); it continues only
     * via [resume] once compatible limits are back, or is abandoned.
     */
    public fun updateLimits(newLimits: EngineLimits): List<TacrEvent> = synchronized(lock) {
        limits = newLimits
        if (buffer.size != newLimits.workStepBytes && transfers.values.none { it.job != null }) {
            buffer = ByteArray(newLimits.workStepBytes)
        }
        val events = ArrayList<TacrEvent>()
        for (t in bySerial.values) {
            if (t.phase.isActive && t.paused == null && exceedsLimits(t, newLimits)) {
                pause(t, PauseCause.RESOURCES, null, events)
            }
        }
        events
    }

    /**
     * RESOURCE_LIMITS (restore under decreased quotas, K-01): an active record that
     * the current limits cannot service is paused for resources, never failed,
     * shrunk or quarantined. Receivers also need the hard input cap to cover B.
     */
    private fun exceedsLimits(t: Transfer, l: EngineLimits): Boolean =
        t.length > l.maxObjectLength || t.chunkCount > l.maxChunks ||
            (t.role == Role.RECEIVER && t.budget > l.maxFrameBytes)

    // ================================================================== sender

    /**
     * Creates a sender transfer for the immutable source at [sourceRef].
     * Preparation (CRC list and whole SHA-256) runs in [work] steps; the
     * MANIFEST is scheduled once the manifest and source binding are durable.
     * A fresh random 128-bit ID is allocated unless [transferId] is given; either
     * way it is checked against every live and retained originated ID.
     */
    @JvmOverloads
    public fun send(
        context: String,
        sourceRef: String,
        chunkSize: Long,
        budget: Long,
        transferId: TransferId? = null,
        policyTag: String = "",
    ): SendResult = synchronized(lock) {
        checkOpen()
        if (!Keys.valid(context)) return SendResult.Refused(Reason.INVALID_ARGUMENT, "context")
        if (!refOk(sourceRef) || !refOk(policyTag)) return SendResult.Refused(Reason.INVALID_ARGUMENT, "reference length")
        if (!Capacity.validBudgetAndChunk(budget, chunkSize)) return SendResult.Refused(Reason.INVALID_ARGUMENT, "B/C")
        if (budget > limits.maxFrameBytes) return SendResult.Refused(Reason.RESOURCES, "B exceeds local frame cap")
        quotaRefusal(context)?.let { return SendResult.Refused(Reason.RESOURCES, it) }
        val source = try {
            resolver.openSource(sourceRef)
        } catch (e: IOException) {
            return SendResult.Refused(if (e is FatalStorageException) Reason.FATAL_IO else Reason.IO, e.message ?: "source")
        }
        val length = source.length
        val refusal = when {
            !Capacity.fits(length, chunkSize, budget) -> Reason.INVALID_ARGUMENT to "layout does not fit B"
            length > limits.maxObjectLength -> Reason.RESOURCES to "object length"
            Capacity.chunkCount(length, chunkSize) > limits.maxChunks -> Reason.RESOURCES to "chunk count"
            metadataInUse() + metadataCost(Capacity.chunkCount(length, chunkSize).toInt()) > limits.maxMetadataBytes ->
                Reason.RESOURCES to "metadata budget"
            else -> null
        }
        if (refusal != null) {
            source.close()
            return SendResult.Refused(refusal.first, refusal.second)
        }
        val id = if (transferId != null) {
            if (!keyFree(TransferKey(context, transferId)) || transferId in originated) {
                source.close()
                return SendResult.Refused(Reason.ID_COLLISION, "transfer ID already used")
            }
            transferId
        } else {
            allocateId(context) ?: run {
                source.close()
                return SendResult.Refused(Reason.RESOURCES, "ID allocation")
            }
        }
        val t = Transfer(TransferKey(context, id), Role.SENDER)
        t.storageRef = sourceRef
        t.policyTag = policyTag
        t.length = length
        t.chunkSize = chunkSize
        t.budget = budget
        t.phase = Phase.PREPARING
        try {
            put(t, "s", t.record().encode())
        } catch (e: IOException) {
            source.close()
            return SendResult.Refused(Reason.IO, e.message ?: "state store")
        }
        t.source = source
        register(t)
        originated.add(id)
        startPrepare(t)
        SendResult.Created(t.key)
    }

    private fun allocateId(context: String): TransferId? {
        repeat(16) {
            val raw = ByteArray(16)
            random.nextBytes(raw)
            val id = TransferId(raw)
            if (id !in originated && keyFree(TransferKey(context, id))) return id
        }
        return null
    }

    private fun keyFree(key: TransferKey) = key !in transfers && key !in pending && key !in quarantinedKeys

    private fun startPrepare(t: Transfer) {
        val n = t.chunkCount
        val crcs = IntArray(n)
        val layout = tacr.core.ChunkLayout.of(t.length, t.chunkSize)
        val pass = ChunkPass(t.source!!, layout, null, true, false, true, buffer) { i, crc, _ -> crcs[i] = crc }
        t.job = Job(Job.Kind.PREPARE, pass) { events ->
            val frame = Wire.encodeManifest(t.key.transferId, t.length, t.chunkSize, t.budget, pass.wholeDigest(), crcs)
            val m = checkNotNull(Manifest.fromRetained(frame)) { "self-encoded manifest invalid" }
            val binding = Sha256.of(frame)
            put(t, "m", frame)
            t.tag = m.tag()
            commit(t, Phase.OFFERED, manifestBinding = binding)
            t.manifest = m
            t.manifestBinding = binding
            t.pendingData = ChunkBitmap(m.chunkCount)
            t.manifestPending = true
            events.add(TacrEvent.PhaseChanged(t.key, Phase.OFFERED, null))
        }
    }

    private fun startRecoveryGeneration(t: Transfer) {
        val m = t.manifest!!
        val frame = Wire.recoveryFrame(t.key.transferId, m.chunkCount)
        val pass = ChunkPass(t.source!!, m.layout, null, true, true, true, buffer) { i, crc, sha ->
            if (crc != m.crc(i)) throw JobAbort(Reason.SOURCE_CHANGED)
            System.arraycopy(sha!!, 0, frame, Wire.HEADER + 32 * i, 32)
        }
        t.job = Job(Job.Kind.RECOVERY, pass) {
            if (!pass.wholeDigest().contentEquals(m.digestRef)) throw JobAbort(Reason.SOURCE_CHANGED)
            t.recoveryFrame = Wire.sealRecovery(frame, m.tagRef)
            t.recoveryPasses++
        }
    }

    private fun senderInput(t: Transfer, frame: Frame, events: MutableList<TacrEvent>): Violation? {
        when (t.phase) {
            Phase.OFFERED -> when (frame.type) {
                MessageType.REQUEST_MANIFEST -> {
                    Wire.checkControl(frame)
                    t.manifestPending = true
                }
                MessageType.REQUEST_DATA -> t.pendingData!!.or(Wire.checkRequest(frame, t.chunkCount))
                MessageType.REQUEST_RECOVERY -> {
                    Wire.checkControl(frame)
                    t.recoveryPending = true
                    if (t.recoveryFrame == null && t.job == null) startRecoveryGeneration(t)
                }
                MessageType.COMPLETE -> {
                    Wire.checkCompletion(frame, t.tag!!)
                    try {
                        commit(t, Phase.SENT_COMPLETE, manifestBinding = null)
                    } catch (e: IOException) {
                        pause(t, PauseCause.IO, e, events)
                        return null
                    }
                    t.manifestBinding = null
                    dropActive(t)
                    t.ackPending = true
                    deleteQuietly(t, "m")
                    events.add(TacrEvent.PhaseChanged(t.key, Phase.SENT_COMPLETE, null))
                }
                else -> return Violation.DIRECTION
            }
            Phase.SENT_COMPLETE -> {
                if (frame.type != MessageType.COMPLETE) return Violation.PHASE
                Wire.checkCompletion(frame, t.tag!!)
                t.ackPending = true
            }
            else -> return Violation.PHASE
        }
        return null
    }

    // ================================================================ receiver

    /** All live pending offers. */
    public fun pendingOffers(): List<PendingOffer> = synchronized(lock) { pending.values.toList() }

    /** Returns the live offer at [key], if any. */
    public fun pendingOffer(key: TransferKey): PendingOffer? = synchronized(lock) { pending[key] }

    /**
     * Accepts exactly the live [offer]: rechecks policy and resources, reserves
     * the destination at [destinationRef], and commits manifest, destination and
     * a zeroed validated bitmap before acceptance becomes observable. A retired,
     * superseded or missing handle fails as [Reason.STALE_OFFER]. With
     * [requestMissing] the default selection (all missing chunks) is scheduled.
     */
    @JvmOverloads
    public fun accept(offer: PendingOffer, destinationRef: String, requestMissing: Boolean = true, policyTag: String = ""): AcceptResult =
        synchronized(lock) {
            checkOpen()
            if (pending[offer.key] !== offer) return AcceptResult.Refused(Reason.STALE_OFFER, "offer handle is not live")
            if (!refOk(destinationRef) || !refOk(policyTag)) return AcceptResult.Refused(Reason.INVALID_ARGUMENT, "reference length")
            val m = offer.manifest
            if (m.budget > limits.maxFrameBytes) return AcceptResult.Refused(Reason.RESOURCES, "declared B exceeds hard input cap")
            if (m.length > limits.maxObjectLength || m.chunkCount > limits.maxChunks) return AcceptResult.Refused(Reason.RESOURCES, "size limits")
            quotaRefusal(offer.key.context)?.let { return AcceptResult.Refused(Reason.RESOURCES, it) }
            if (receiveStorageInUse() + m.length > limits.maxReceiveStorageBytes) return AcceptResult.Refused(Reason.RESOURCES, "receive storage")
            if (metadataInUse() - m.frameSize + metadataCost(m.chunkCount) > limits.maxMetadataBytes) {
                return AcceptResult.Refused(Reason.RESOURCES, "metadata budget")
            }
            val dest = try {
                resolver.createDestination(destinationRef, m.length)
            } catch (e: IOException) {
                return AcceptResult.Refused(if (e is FatalStorageException) Reason.FATAL_IO else Reason.IO, e.message ?: "destination")
            }
            if (dest.length != m.length) {
                dest.close()
                return AcceptResult.Refused(Reason.INVALID_ARGUMENT, "destination length")
            }
            val t = Transfer(offer.key, Role.RECEIVER)
            t.storageRef = destinationRef
            t.policyTag = policyTag
            t.length = m.length
            t.chunkSize = m.chunkSize
            t.budget = m.budget
            t.manifest = m
            t.tag = m.tag()
            t.validated = ChunkBitmap(m.chunkCount)
            val initial = if (m.chunkCount == 0) Phase.VERIFY_NORMAL else Phase.RECEIVING
            val binding = Sha256.of(m.frameRef)
            try {
                put(t, "m", m.frameRef)
                t.phase = initial
                put(t, "s", t.record(manifestBinding = binding).encode())
            } catch (e: IOException) {
                dest.close()
                return AcceptResult.Refused(Reason.IO, e.message ?: "state store")
            }
            t.manifestBinding = binding
            t.dest = dest
            pending.remove(offer.key)
            register(t)
            if (initial == Phase.VERIFY_NORMAL) startVerify(t)
            else if (requestMissing) t.selection = t.validated!!.complement()
            AcceptResult.Accepted(t.key)
        }

    /** Rejects (retires) a live offer. Returns false if the handle was not live. */
    public fun reject(offer: PendingOffer): Boolean = retire(offer)

    /** Expires (retires) a live offer. Returns false if the handle was not live. */
    public fun expireOffer(offer: PendingOffer): Boolean = retire(offer)

    private fun retire(offer: PendingOffer): Boolean = synchronized(lock) {
        if (pending[offer.key] !== offer) return false
        pending.remove(offer.key)
        true
    }

    /**
     * Builds a REQUEST_MANIFEST for an ID the application already expects.
     * Allocates no transfer state; deliver it like any outgoing frame.
     */
    public fun requestManifest(transferId: TransferId): ByteArray = Wire.encodeEmpty(MessageType.REQUEST_MANIFEST, transferId)

    private fun onManifest(key: TransferKey, t: Transfer?, frame: Frame, events: MutableList<TacrEvent>): Violation? {
        val m = Manifest.parseOrThrow(frame)
        if (t != null) {
            if (t.role == Role.SENDER) return Violation.ROLE_COLLISION
            when {
                t.phase == Phase.FAILED || t.phase == Phase.ABANDONED -> return Violation.TERMINAL
                // Paused for resources: classification needs no storage and uses the actual frame cap
                // (RESOURCE_LIMITS). Restoring or I/O-paused transfers drop input (D2R-11 local choice).
                t.restoring || t.paused == PauseCause.IO -> return Violation.UNAVAILABLE
                t.phase.isVerified -> if (m.hasTag(t.tag!!)) t.completePending = true
                m.hasTag(t.tag!!) -> {}
                else -> fail(t, Reason.MANIFEST_CONFLICT, events)
            }
            return null
        }
        val existing = pending[key]
        if (existing != null) {
            if (!existing.manifest.sameTag(m)) events.add(TacrEvent.OfferConflict(existing, m))
            return null
        }
        if (key in quarantinedKeys) return Violation.UNAVAILABLE
        if (m.budget > limits.maxFrameBytes || m.length > limits.maxObjectLength || m.chunkCount > limits.maxChunks ||
            pending.size >= limits.maxPendingOffers ||
            pending.keys.count { it.context == key.context } >= limits.maxPendingOffersPerContext ||
            metadataInUse() + m.frameSize > limits.maxMetadataBytes
        ) return Violation.ADMISSION
        val offer = PendingOffer(key, m)
        pending[key] = offer
        events.add(TacrEvent.OfferReceived(offer))
        return null
    }

    private fun receiverInput(t: Transfer, frame: Frame, events: MutableList<TacrEvent>): Violation? {
        when (frame.type) {
            MessageType.DATA -> {
                if (t.phase != Phase.RECEIVING && t.phase != Phase.REPAIR) return Violation.PHASE
                return onData(t, frame, events)
            }
            MessageType.RECOVERY_MANIFEST -> when (t.phase) {
                Phase.WAIT_RECOVERY -> {
                    val list = Wire.checkRecovery(frame, t.chunkCount, t.tag!!)
                    val binding = Sha256.of(list)
                    try {
                        put(t, "r", list)
                        commit(t, Phase.SCAN_RECOVERY, recoveryBinding = binding)
                    } catch (e: IOException) {
                        pause(t, PauseCause.IO, e, events)
                        return null
                    }
                    t.recoveryList = list
                    t.recoveryBinding = binding
                    t.recoveryPending = false
                    t.selection = null
                    events.add(TacrEvent.PhaseChanged(t.key, Phase.SCAN_RECOVERY, null))
                    startScan(t)
                }
                Phase.SCAN_RECOVERY, Phase.REPAIR, Phase.VERIFY_REPAIR -> {
                    val list = Wire.checkRecovery(frame, t.chunkCount, t.tag!!)
                    if (!list.contentEquals(t.recoveryList)) fail(t, Reason.RECOVERY_CONFLICT, events)
                }
                else -> return Violation.PHASE
            }
            MessageType.COMPLETE_ACK -> when (t.phase) {
                Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED -> {
                    Wire.checkCompletion(frame, t.tag!!)
                    try {
                        commit(t, Phase.CONFIRMED)
                    } catch (e: IOException) {
                        pause(t, PauseCause.IO, e, events)
                        return null
                    }
                    t.completePending = false
                    events.add(TacrEvent.PhaseChanged(t.key, Phase.CONFIRMED, t.reason))
                }
                Phase.CONFIRMED -> Wire.checkCompletion(frame, t.tag!!)
                else -> return Violation.PHASE
            }
            else -> return Violation.DIRECTION
        }
        return null
    }

    private fun onData(t: Transfer, frame: Frame, events: MutableList<TacrEvent>): Violation? {
        val m = t.manifest!!
        val index = Wire.checkData(frame, m.layout)
        val v = t.validated!!
        if (v[index]) return null
        val repair = t.phase == Phase.REPAIR
        val expected = ChunkExpectation(m.crc(index), if (repair) t.recoveryList!!.copyOfRange(32 * index, 32 * index + 32) else null)
        val rec = Reconstructor(m.layout, t.dest!!, v)
        var committing = false
        val publisher = object : ProgressPublisher {
            override fun afterWrite(index: Int) = cut(CutPoint.CHUNK_WRITTEN, t.key, "chunk $index")
            override fun afterBarrier(index: Int) = cut(CutPoint.CHUNK_DURABLE, t.key, "chunk $index")
            override fun commit(index: Int) {
                committing = true
                val next = v.copy()
                next.set(index)
                val phase = if (!next.isFull) t.phase else if (repair) Phase.VERIFY_REPAIR else Phase.VERIFY_NORMAL
                put(t, "s", t.record(phase = phase, validated = next).encode())
                t.phase = phase
            }
        }
        val outcome = try {
            rec.offer(index, frame.bytes, Wire.HEADER + 4, frame.payloadLength - 4, expected, publisher)
        } catch (e: IOException) {
            if (!committing) t.needsRevalidation = true
            storageFailure(t, e, events)
            return null
        }
        return when (outcome) {
            ChunkOutcome.STORED -> {
                t.progressSeq++
                events.add(TacrEvent.Progress(t.key, v.cardinality, v.size))
                if (t.phase == Phase.VERIFY_NORMAL || t.phase == Phase.VERIFY_REPAIR) {
                    t.selection = null
                    events.add(TacrEvent.PhaseChanged(t.key, t.phase, null))
                    startVerify(t)
                }
                null
            }
            ChunkOutcome.ALREADY_VALID -> null
            ChunkOutcome.LENGTH_MISMATCH -> Violation.DATA_LENGTH
            ChunkOutcome.CRC_MISMATCH -> Violation.CHUNK_CRC
            ChunkOutcome.SHA_MISMATCH -> Violation.CHUNK_SHA
            ChunkOutcome.INCONSISTENT -> {
                fail(t, Reason.INTEGRITY_INCONSISTENCY, events)
                null
            }
        }
    }

    private fun startVerify(t: Transfer) {
        val m = t.manifest!!
        val pass = ChunkPass(t.dest!!, m.layout, null, false, false, true, buffer) { _, _, _ -> }
        t.job = Job(Job.Kind.VERIFY, pass) { events ->
            if (pass.wholeDigest().contentEquals(m.digestRef)) {
                t.dest!!.sync()
                cut(CutPoint.SEALED, t.key, "sealed")
                t.wholeDigest = m.wholeSha256()
                commit(t, Phase.VERIFIED, validated = null, manifestBinding = null, recoveryBinding = null)
                t.validated = null
                t.manifestBinding = null
                t.recoveryBinding = null
                closeHandles(t)
                t.recoveryList = null
                t.selection = null
                t.completePending = true
                deleteQuietly(t, "m")
                deleteQuietly(t, "r")
                events.add(TacrEvent.PhaseChanged(t.key, Phase.VERIFIED, null))
            } else if (t.phase == Phase.VERIFY_NORMAL) {
                commit(t, Phase.WAIT_RECOVERY)
                t.recoveryPending = true
                events.add(TacrEvent.PhaseChanged(t.key, Phase.WAIT_RECOVERY, null))
            } else {
                throw JobAbort(Reason.INTEGRITY_INCONSISTENCY)
            }
        }
    }

    private fun startScan(t: Transfer) {
        val m = t.manifest!!
        val list = t.recoveryList!!
        val invalid = ChunkBitmap(m.chunkCount)
        val pass = ChunkPass(t.dest!!, m.layout, t.validated!!.copy(), true, true, false, buffer) { i, crc, sha ->
            val shaOk = Bytes.equal(sha!!, 0, list, 32 * i, 32)
            if (shaOk && crc != m.crc(i)) throw JobAbort(Reason.INTEGRITY_INCONSISTENCY)
            if (!shaOk) invalid.set(i)
        }
        t.job = Job(Job.Kind.SCAN, pass) { events ->
            cut(CutPoint.SCAN_CHECKPOINT, t.key, "scan complete")
            val next = t.validated!!.copy()
            next.andNot(invalid)
            val phase = if (next.isFull) Phase.VERIFY_REPAIR else Phase.REPAIR
            commit(t, phase, validated = next)
            t.validated = next
            events.add(TacrEvent.PhaseChanged(t.key, phase, null))
            if (phase == Phase.VERIFY_REPAIR) startVerify(t)
        }
    }

    /**
     * Restore-time revalidation of every V-set chunk (CRC; plus recovery SHA in
     * recovery phases). Clears mismatches and publishes a conservative
     * checkpoint before the transfer returns to active processing.
     */
    private fun startRevalidation(t: Transfer) {
        val m = t.manifest!!
        val list = t.recoveryList
        val useSha = list != null
        val clears = ChunkBitmap(m.chunkCount)
        t.restoring = true
        val pass = ChunkPass(t.dest!!, m.layout, t.validated!!.copy(), true, useSha, false, buffer) { i, crc, sha ->
            val crcOk = crc == m.crc(i)
            if (useSha) {
                val shaOk = Bytes.equal(sha!!, 0, list!!, 32 * i, 32)
                if (shaOk && !crcOk) throw JobAbort(Reason.INTEGRITY_INCONSISTENCY)
                if (!shaOk) clears.set(i)
            } else if (!crcOk) {
                clears.set(i)
            }
        }
        t.job = Job(Job.Kind.REVALIDATE, pass) { events ->
            publishClears(t, clears, events)
            t.needsRevalidation = false
            t.restoring = false
            continueActive(t)
            if (t.retryAfterRestore && t.phase.isActive && t.paused == null) {
                t.retryAfterRestore = false
                applyRetry(t, t.retryAfterRestoreSelection)
            }
            t.retryAfterRestoreSelection = null
        }
    }

    /** Durably clears invalidated bits with a resumable successor phase. */
    private fun publishClears(t: Transfer, clears: ChunkBitmap, events: MutableList<TacrEvent>) {
        val v = t.validated!!
        val next = v.copy()
        next.andNot(clears)
        if (next == v) return
        val phase = when {
            next.isFull -> t.phase
            t.phase == Phase.VERIFY_NORMAL -> Phase.RECEIVING
            t.phase == Phase.VERIFY_REPAIR -> Phase.REPAIR
            else -> t.phase
        }
        val before = t.phase
        // Durable invalidation and its backward phase are not forward progress (STATE_MACHINE section 4).
        commit(t, phase, validated = next, progress = false)
        t.validated = next
        if (phase != before) events.add(TacrEvent.PhaseChanged(t.key, phase, null))
    }

    private fun continueActive(t: Transfer) {
        when (t.phase) {
            Phase.VERIFY_NORMAL, Phase.VERIFY_REPAIR -> startVerify(t)
            Phase.SCAN_RECOVERY -> startScan(t)
            Phase.PREPARING -> startPrepare(t)
            else -> {}
        }
    }

    // ============================================================ frame input

    /**
     * Supplies one complete incoming frame for [context]. Invalid, ineligible or
     * unknown non-offer frames cause no durable mutation, no reply and no
     * progress; the returned [ReceiveResult.violation] says why.
     */
    public fun receive(context: String, bytes: ByteArray): ReceiveResult = synchronized(lock) {
        checkOpen()
        val events = ArrayList<TacrEvent>()
        if (!Keys.valid(context)) return reject(Violation.CONTEXT, null, events)
        val frame = when (val r = Wire.decode(bytes, limits.maxFrameBytes)) {
            is Wire.Result.Ok -> r.frame
            is Wire.Result.Rejected -> return reject(r.violation, null, events)
        }
        val key = TransferKey(context, frame.transferId)
        val v = try {
            dispatch(key, frame, events)
        } catch (e: WireException) {
            e.violation
        }
        if (v != null) diagnostics[v.ordinal]++
        ReceiveResult(v, key, events)
    }

    private fun reject(v: Violation, key: TransferKey?, events: List<TacrEvent>): ReceiveResult {
        diagnostics[v.ordinal]++
        return ReceiveResult(v, key, events)
    }

    private fun dispatch(key: TransferKey, frame: Frame, events: MutableList<TacrEvent>): Violation? {
        val t = transfers[key]
        if (frame.type == MessageType.MANIFEST) return onManifest(key, t, frame, events)
        if (t == null) {
            val p = pending[key] ?: return Violation.UNKNOWN
            return if (frame.size > p.manifest.budget) Violation.TRANSFER_BUDGET else Violation.PHASE
        }
        if ((t.role == Role.RECEIVER) != frame.type.senderToReceiver) return Violation.DIRECTION
        if (frame.size > t.budget) return Violation.TRANSFER_BUDGET
        if (t.phase == Phase.FAILED || t.phase == Phase.ABANDONED) return Violation.TERMINAL
        if (t.paused != null || t.restoring) return Violation.UNAVAILABLE
        return if (t.role == Role.SENDER) senderInput(t, frame, events) else receiverInput(t, frame, events)
    }

    /** Count of rejected frames per [Violation] since open (bounded diagnostics). */
    public fun rejectionCounts(): Map<Violation, Int> = synchronized(lock) {
        Violation.values().filter { diagnostics[it.ordinal] > 0 }.associateWith { diagnostics[it.ordinal] }
    }

    // =========================================================== frame output

    /**
     * Returns the next outgoing frame, or null. One frame per call; nothing is
     * queued ahead of time. Transfers are served round-robin; within a sender,
     * MANIFEST, RECOVERY_MANIFEST and DATA classes rotate; DATA indexes rotate
     * with a cursor. Service bound: with T transfers having output, a ready
     * class of a transfer is handed off within 3·T eligible pulls, and a
     * continuously pending DATA index within 3·T·N pulls.
     */
    @JvmOverloads
    public fun poll(context: String? = null): Outgoing? = synchronized(lock) {
        checkOpen()
        if (bySerial.isEmpty()) return null
        val order = ArrayList<Transfer>(bySerial.size)
        order.addAll(bySerial.tailMap(pollCursor, false).values)
        order.addAll(bySerial.headMap(pollCursor, true).values)
        for (t in order) {
            if (context != null && t.key.context != context) continue
            if (t.paused != null || t.restoring) continue
            val out = nextOutput(t) ?: continue
            pollCursor = t.serialNo
            return out
        }
        null
    }

    private fun nextOutput(t: Transfer): Outgoing? {
        if (t.role == Role.SENDER) {
            when (t.phase) {
                Phase.OFFERED -> {
                    for (k in 1..3) {
                        val c = (t.classCursor + k) % 3
                        val out = when (c) {
                            0 -> if (t.manifestPending) {
                                t.manifestPending = false
                                Outgoing(t.key, MessageType.MANIFEST, t.manifest!!.encoded())
                            } else null
                            1 -> if (t.recoveryPending && t.recoveryFrame != null) {
                                t.recoveryPending = false
                                Outgoing(t.key, MessageType.RECOVERY_MANIFEST, t.recoveryFrame!!.copyOf())
                            } else null
                            else -> nextData(t)
                        }
                        if (t.phase != Phase.OFFERED) return null
                        if (out != null) {
                            t.classCursor = c
                            return out
                        }
                    }
                }
                Phase.SENT_COMPLETE -> if (t.ackPending) {
                    t.ackPending = false
                    return Outgoing(t.key, MessageType.COMPLETE_ACK, Wire.encodeCompletion(MessageType.COMPLETE_ACK, t.key.transferId, t.tag!!))
                }
                else -> {}
            }
            return null
        }
        when (t.phase) {
            Phase.RECEIVING, Phase.REPAIR -> {
                val sel = t.selection ?: return null
                t.selection = null
                sel.andNot(t.validated!!)
                if (sel.isEmpty) return null
                return Outgoing(t.key, MessageType.REQUEST_DATA, Wire.encodeRequestData(t.key.transferId, sel))
            }
            Phase.WAIT_RECOVERY -> if (t.recoveryPending) {
                t.recoveryPending = false
                return Outgoing(t.key, MessageType.REQUEST_RECOVERY, Wire.encodeEmpty(MessageType.REQUEST_RECOVERY, t.key.transferId))
            }
            Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED, Phase.CONFIRMED -> if (t.completePending) {
                t.completePending = false
                return Outgoing(t.key, MessageType.COMPLETE, Wire.encodeCompletion(MessageType.COMPLETE, t.key.transferId, t.tag!!))
            }
            else -> {}
        }
        return null
    }

    /** Hands off one pending DATA chunk after re-verifying source length and CRC. */
    private fun nextData(t: Transfer): Outgoing? {
        val pd = t.pendingData ?: return null
        if (pd.isEmpty) return null
        var i = pd.nextSet(t.dataCursor + 1)
        if (i < 0) i = pd.nextSet(0)
        val m = t.manifest!!
        val len = m.layout.chunkLengthInt(i)
        val events = ArrayList<TacrEvent>()
        return try {
            val src = t.source!!
            if (src.length != m.length) throw ShortReadException("source length changed")
            val frame = Wire.encodeData(t.key.transferId, i, len) { f, o -> src.readFully(m.layout.offsetLong(i), f, o, len) }
            if (tacr.core.Crc32c.of(frame, Wire.HEADER + 4, len) != m.crc(i)) {
                fail(t, Reason.SOURCE_CHANGED, events)
                return null
            }
            pd.clear(i)
            t.dataCursor = i
            Outgoing(t.key, MessageType.DATA, frame)
        } catch (e: ShortReadException) {
            fail(t, Reason.SOURCE_CHANGED, events)
            null
        } catch (e: IOException) {
            storageFailure(t, e, events)
            null
        }
    }

    // ================================================================== work

    /** Whether any bounded local job is runnable. */
    public fun hasWork(): Boolean = synchronized(lock) { bySerial.values.any { runnable(it) } }

    private fun runnable(t: Transfer) = t.job != null && t.paused == null

    /**
     * Runs bounded local work (preparation, recovery-list generation,
     * verification, scans, restore revalidation) round-robin across transfers,
     * reading at most about [maxBytes] bytes (at least one step). Returns after
     * the first job that completes, so each call commits at most one local transition.
     */
    @JvmOverloads
    public fun work(maxBytes: Long = limits.workStepBytes.toLong()): WorkResult = synchronized(lock) {
        checkOpen()
        val events = ArrayList<TacrEvent>()
        var remaining = maxOf(1L, maxBytes)
        var processed = 0L
        while (remaining > 0) {
            val t = nextJob() ?: break
            val job = t.job!!
            workCursor = t.serialNo
            val before = job.pass.bytesRead
            try {
                val done = job.pass.step(minOf(remaining, limits.workStepBytes.toLong()))
                val used = maxOf(1L, job.pass.bytesRead - before)
                remaining -= used
                processed += job.pass.bytesRead - before
                if (done) {
                    t.job = null
                    job.onDone(events)
                    // At most one job completion (one committed transition) per call, so the
                    // application observes each local phase, e.g. a restored SCAN_RECOVERY.
                    break
                }
            } catch (e: JobAbort) {
                t.job = null
                fail(t, e.reason, events)
            } catch (e: IOException) {
                t.job = null
                storageFailure(t, e, events)
            }
        }
        WorkResult(events, processed, bySerial.values.any { runnable(it) })
    }

    private fun nextJob(): Transfer? {
        bySerial.tailMap(workCursor, false).values.firstOrNull { runnable(it) }?.let { return it }
        return bySerial.headMap(workCursor, true).values.firstOrNull { runnable(it) }
    }

    // ==================================================== application control

    /**
     * Explicit application retry (STATE_MACHINE §4): reoffer in OFFERED; request
     * the [selection] (default: all current holes) in RECEIVING / REPAIR; resend
     * REQUEST_RECOVERY in WAIT_RECOVERY; resend COMPLETE in VERIFIED; resume
     * bounded local work in PREPARING / VERIFY_* / SCAN_RECOVERY. During restore
     * revalidation the retry is remembered and applied when revalidation
     * completes (the selection is then checked against the revalidated V).
     * Returns false when nothing applies. A paused transfer needs [resume].
     */
    @JvmOverloads
    public fun retry(key: TransferKey, selection: Collection<Int>? = null): Boolean = synchronized(lock) {
        checkOpen()
        val t = transfers[key] ?: return false
        if (t.paused != null || !t.phase.isActive && t.phase != Phase.VERIFIED) return false
        if (selection != null) {
            val n = t.chunkCount
            require(selection.all { it in 0 until n }) { "selection index out of range" }
        }
        if (t.restoring) {
            t.retryAfterRestore = true
            t.retryAfterRestoreSelection = selection?.toList()
            return true
        }
        applyRetry(t, selection)
    }

    private fun applyRetry(t: Transfer, selection: Collection<Int>?): Boolean {
        when (t.phase) {
            Phase.OFFERED -> t.manifestPending = true
            Phase.RECEIVING, Phase.REPAIR -> {
                val n = t.chunkCount
                t.selection = if (selection == null) t.validated!!.complement() else ChunkBitmap.of(n, selection)
            }
            Phase.WAIT_RECOVERY -> t.recoveryPending = true
            Phase.VERIFIED -> t.completePending = true
            Phase.PREPARING, Phase.VERIFY_NORMAL, Phase.SCAN_RECOVERY, Phase.VERIFY_REPAIR -> {
                if (t.job == null) continueActive(t)
            }
            else -> return false
        }
        return true
    }

    /** Selects missing chunks to request (custom selection policy). Same as [retry] with a selection. */
    public fun request(key: TransferKey, indexes: Collection<Int>): Boolean = retry(key, indexes)

    /** Missing indexes (complement of durable V) in RECEIVING / REPAIR, starting at [from], at most [max]. */
    @JvmOverloads
    public fun missing(key: TransferKey, from: Int = 0, max: Int = Int.MAX_VALUE): IntArray = synchronized(lock) {
        val t = transfers[key] ?: return IntArray(0)
        if (t.role != Role.RECEIVER || t.restoring || !t.phase.isActive) return IntArray(0)
        val v = t.validated ?: return IntArray(0)
        val out = ArrayList<Int>()
        var i = v.nextClear(maxOf(0, from))
        while (i >= 0 && out.size < max) {
            out.add(i)
            i = v.nextClear(i + 1)
        }
        out.toIntArray()
    }

    /** Local expiry (TIMEOUT). See [abandon]. */
    public fun expire(key: TransferKey): Boolean = abandon(key, Reason.TIMEOUT)

    /** Local cancellation (CANCELLED). See [abandon]. */
    public fun cancel(key: TransferKey): Boolean = abandon(key, Reason.CANCELLED)

    /**
     * Ends active work with [reason] (ABANDONED), retires a pending offer, or
     * moves VERIFIED to VERIFIED_UNCONFIRMED_EXPIRED. Success states are
     * unchanged. No wire message is sent.
     */
    public fun abandon(key: TransferKey, reason: Reason): Boolean = synchronized(lock) {
        checkOpen()
        val t = transfers[key]
        if (t == null) {
            return pending.remove(key) != null
        }
        val events = ArrayList<TacrEvent>()
        when {
            t.phase.isActive -> terminate(t, Phase.ABANDONED, reason, events)
            t.phase == Phase.VERIFIED -> try {
                commit(t, Phase.VERIFIED_UNCONFIRMED_EXPIRED, reason = reason)
                t.completePending = false
            } catch (e: IOException) {
                return false
            }
            else -> return false
        }
        true
    }

    /**
     * Resumes a paused transfer: reloads its durable record, reopens storage,
     * revalidates if stored bytes may be uncertain, and rechecks resources.
     */
    public fun resume(key: TransferKey): Boolean = synchronized(lock) {
        checkOpen()
        val t = transfers[key] ?: return false
        if (t.paused == null) return false
        val intents = if (t.role == Role.SENDER && t.phase == Phase.OFFERED) Triple(t.pendingData, t.manifestPending, t.recoveryPending) else null
        closeHandles(t)
        unregister(t)
        val events = ArrayList<TacrEvent>()
        val nt = safeLoad(t.storeKey, t.needsRevalidation, events) ?: return false
        if (intents != null && nt.phase == Phase.OFFERED && nt.paused == null) {
            intents.first?.let { if (it.size == nt.chunkCount) nt.pendingData = it }
            nt.manifestPending = intents.second
            nt.recoveryPending = intents.third
            if (nt.recoveryPending && nt.job == null) startRecoveryGeneration(nt)
        }
        nt.paused == null
    }

    /**
     * Removes a retained terminal record (or a quarantined malformed one) and
     * its recognition. An old MANIFEST can then be a fresh offer.
     */
    public fun purge(key: TransferKey): Boolean = synchronized(lock) {
        checkOpen()
        val t = transfers[key]
        val sk = Keys.storeKey(key)
        if (t == null) {
            if (key !in quarantinedKeys && sk !in quarantine) return false
            purgeBlobs(sk)
            quarantinedKeys.remove(key)
            quarantine.remove(sk)
            return true
        }
        if (!t.phase.isPurgeable) return false
        try {
            purgeBlobs(t.storeKey, t.key)
        } catch (e: IOException) {
            return false
        }
        closeHandles(t)
        unregister(t)
        if (t.role == Role.SENDER) originated.remove(t.key.transferId)
        true
    }

    private fun purgeBlobs(sk: String, key: TransferKey? = null) {
        // State first: once it is gone the remaining blobs are unbound orphans.
        val names = store.names(sk)
        val order = names.sortedBy { if (it == "s") 0 else 1 }
        for (n in order) {
            key?.let { cut(CutPoint.STATE_WRITE_BEFORE, it, "delete $n") }
            store.delete(sk, n)
            key?.let { cut(CutPoint.STATE_WRITE_AFTER, it, "delete $n") }
        }
        store.deleteKey(sk)
    }

    /** Read-only access to verified output (no assertion that it is still present). */
    @Throws(IOException::class)
    public fun openVerifiedOutput(key: TransferKey): ByteSource = synchronized(lock) {
        val t = transfers[key] ?: throw IllegalStateException("unknown transfer")
        check(t.role == Role.RECEIVER && t.phase.isVerified) { "not verified" }
        resolver.openOutput(t.storageRef, t.length)
    }

    public fun status(key: TransferKey): TransferStatus? = synchronized(lock) {
        val t = transfers[key] ?: return null
        TransferStatus(
            key = t.key, role = t.role, phase = t.phase, reason = t.reason,
            length = t.length, chunkSize = t.chunkSize, budget = t.budget, chunkCount = t.chunkCount,
            validatedCount = if (t.restoring) 0 else t.validated?.cardinality ?: (if (t.phase.isVerified) t.chunkCount else 0),
            verified = t.phase.isVerified, confirmed = t.phase == Phase.CONFIRMED,
            paused = t.paused, restoring = t.restoring, releaseEligible = t.releaseEligible,
            sourceOpen = t.source != null, progressSequence = t.progressSeq,
            completedRecoveryPasses = t.recoveryPasses, storageRef = t.storageRef, policyTag = t.policyTag,
        )
    }

    /** Validated chunk indexes (receiver, active phases); empty while restoring. */
    public fun validated(key: TransferKey): IntArray = synchronized(lock) {
        val t = transfers[key] ?: return IntArray(0)
        val v = t.validated ?: return IntArray(0)
        if (t.restoring) return IntArray(0)
        val out = ArrayList<Int>()
        var i = v.nextSet(0)
        while (i >= 0) { out.add(i); i = v.nextSet(i + 1) }
        out.toIntArray()
    }

    /** Pending DATA indexes owed by a sender (volatile scheduling state). */
    public fun pendingData(key: TransferKey): IntArray = synchronized(lock) {
        val pd = transfers[key]?.pendingData ?: return IntArray(0)
        val out = ArrayList<Int>()
        var i = pd.nextSet(0)
        while (i >= 0) { out.add(i); i = pd.nextSet(i + 1) }
        out.toIntArray()
    }

    public fun transfers(): List<TransferKey> = synchronized(lock) { bySerial.values.map { it.key } }

    /** The immutable accepted or offered manifest of an active transfer (null for prep or terminal records). */
    public fun manifest(key: TransferKey): Manifest? = synchronized(lock) { transfers[key]?.manifest }

    /** The retained ordinary manifest tag M, if known. */
    public fun manifestTag(key: TransferKey): ByteArray? = synchronized(lock) { transfers[key]?.tag?.copyOf() }

    /** Malformed persisted records that failed closed: store key -> reason. */
    public fun quarantined(): Map<String, String> = synchronized(lock) { LinkedHashMap(quarantine) }

    /** Storage references bound by retained records (for application orphan reconciliation). */
    public fun referencedStorage(): Set<String> = synchronized(lock) { transfers.values.map { it.storageRef }.toSet() }

    /** Releases the engine's source handle of a sender that no longer needs it (terminal or SENT_COMPLETE). */
    public fun releaseSource(key: TransferKey): Boolean = synchronized(lock) {
        val t = transfers[key] ?: return false
        if (t.phase.isActive) return false
        t.source?.let { runCatching { it.close() } }
        t.source = null
        true
    }

    // =============================================================== internals

    private fun register(t: Transfer) {
        transfers[t.key] = t
        bySerial[t.serialNo] = t
    }

    private fun unregister(t: Transfer) {
        transfers.remove(t.key)
        bySerial.remove(t.serialNo)
    }

    private fun checkOpen() = check(!closed) { "engine closed" }

    private fun refOk(s: String) = s.toByteArray(Charsets.UTF_8).size <= StateRecord.MAX_STRING

    private fun cut(point: CutPoint, key: TransferKey, detail: String) {
        hook?.at(point, key, detail)
    }

    private fun put(t: Transfer, name: String, data: ByteArray) {
        cut(CutPoint.STATE_WRITE_BEFORE, t.key, "write $name")
        store.write(t.storeKey, name, data)
        cut(CutPoint.STATE_WRITE_AFTER, t.key, "write $name")
    }

    private fun deleteQuietly(t: Transfer, name: String) {
        try {
            cut(CutPoint.STATE_WRITE_BEFORE, t.key, "delete $name")
            store.delete(t.storeKey, name)
            cut(CutPoint.STATE_WRITE_AFTER, t.key, "delete $name")
        } catch (e: IOException) {
            // An unbound blob is an orphan; restore removes it.
        }
    }

    /** Durably publishes the state record with the given changes, then applies phase/reason in memory. */
    private fun commit(
        t: Transfer,
        phase: Phase,
        reason: Reason? = t.reason,
        validated: ChunkBitmap? = t.validated,
        manifestBinding: ByteArray? = t.manifestBinding,
        recoveryBinding: ByteArray? = t.recoveryBinding,
        progress: Boolean = true,
    ) {
        put(t, "s", t.record(phase, reason, validated, manifestBinding, recoveryBinding).encode())
        if (progress && (phase != t.phase || reason != t.reason)) t.progressSeq++
        t.phase = phase
        t.reason = reason
    }

    private fun dropActive(t: Transfer) {
        t.job = null
        t.pendingData = null
        t.manifestPending = false
        t.recoveryPending = false
        t.recoveryFrame = null
        t.selection = null
        t.completePending = false
        t.ackPending = false
        closeHandles(t)
        t.releaseEligible = true
    }

    private fun closeHandles(t: Transfer) {
        t.source?.let { runCatching { it.close() } }
        t.source = null
        t.dest?.let { runCatching { it.close() } }
        t.dest = null
    }

    /** Terminal failure (FAILED) with [reason]. */
    private fun fail(t: Transfer, reason: Reason, events: MutableList<TacrEvent>) = terminate(t, Phase.FAILED, reason, events)

    /** Commits FAILED/ABANDONED before releasing active storage; pauses if the commit itself fails. */
    private fun terminate(t: Transfer, phase: Phase, reason: Reason, events: MutableList<TacrEvent>) {
        if (!t.phase.isActive) return
        try {
            commit(t, phase, reason, validated = null, manifestBinding = null, recoveryBinding = null)
        } catch (e: IOException) {
            pause(t, PauseCause.IO, e, events)
            return
        }
        t.validated = null
        t.manifestBinding = null
        t.recoveryBinding = null
        t.recoveryList = null
        t.restoring = false
        dropActive(t)
        deleteQuietly(t, "m")
        deleteQuietly(t, "r")
        events.add(TacrEvent.PhaseChanged(t.key, phase, reason))
    }

    private fun pause(t: Transfer, cause: PauseCause, e: Throwable?, events: MutableList<TacrEvent>) {
        t.paused = cause
        t.job = null
        events.add(TacrEvent.Paused(t.key, cause, e?.message ?: cause.name))
    }

    private fun storageFailure(t: Transfer, e: IOException, events: MutableList<TacrEvent>) {
        when {
            e is ShortReadException && t.role == Role.SENDER -> fail(t, Reason.SOURCE_CHANGED, events)
            e is ShortReadException || e is FatalStorageException -> fail(t, Reason.FATAL_IO, events)
            else -> pause(t, PauseCause.IO, e, events)
        }
    }

    private fun quotaRefusal(context: String): String? {
        val active = transfers.values.filter { it.phase.isActive }
        return when {
            active.size >= limits.maxActiveTransfers -> "active transfer limit"
            active.count { it.key.context == context } >= limits.maxActivePerContext -> "per-context active limit"
            transfers.size - active.size >= limits.maxRetainedRecords -> "retained record limit"
            else -> null
        }
    }

    /** Metadata reservation for an active transfer: both manifest frames (incl. recovery cache) and three bitmaps. */
    private fun metadataCost(n: Int): Long =
        Capacity.manifestFrameSize(n.toLong()) + Capacity.recoveryFrameSize(n.toLong()) + 3L * ChunkBitmap.byteCount(n)

    private fun metadataInUse(): Long =
        pending.values.sumOf { it.manifest.frameSize.toLong() } +
            transfers.values.filter { it.phase.isActive }.sumOf { metadataCost(it.chunkCount) }

    private fun receiveStorageInUse(): Long =
        transfers.values.filter { it.role == Role.RECEIVER && it.phase.isActive }.sumOf { it.length }

    // ================================================================= restore

    private fun quarantine(sk: String, why: String, key: TransferKey?): Transfer? {
        quarantine[sk] = why
        (key ?: Keys.parse(sk))?.let { quarantinedKeys.add(it) }
        return null
    }

    /**
     * Loads and validates one persisted record, reopens storage as applicable
     * and schedules restore work. Malformed records fail closed (quarantine).
     */
    /**
     * [load] with a fail-closed backstop: an unexpected runtime exception while
     * restoring one record (malformed but CRC-valid local metadata) quarantines
     * that record instead of aborting [open]; other records are unaffected.
     */
    private fun safeLoad(sk: String, uncertain: Boolean, events: MutableList<TacrEvent>): Transfer? = try {
        load(sk, uncertain, events)
    } catch (e: RuntimeException) {
        val key = Keys.parse(sk)
        key?.let { k -> transfers[k]?.let { closeHandles(it); unregister(it) } }
        quarantine(sk, "restore error: $e", key)
    }

    private fun load(sk: String, uncertain: Boolean, events: MutableList<TacrEvent>): Transfer? {
        val names = try { store.names(sk) } catch (e: IOException) { return quarantine(sk, "unreadable: ${e.message}", null) }
        val sBytes = try { store.read(sk, "s", StateRecord.MAX_V1_ENCODED) } catch (e: IOException) { return quarantine(sk, "unreadable: ${e.message}", null) }
        if (sBytes == null) {
            // Staging that never became observable: reconcile by removal.
            try {
                for (n in names) store.delete(sk, n)
                store.deleteKey(sk)
            } catch (e: IOException) {
                return quarantine(sk, "orphan cleanup failed", null)
            }
            return null
        }
        val rec = StateRecord.decode(sBytes) ?: return quarantine(sk, "malformed state record", null)
        val key = rec.key
        if (!Keys.valid(rec.context) || Keys.storeKey(key) != sk) return quarantine(sk, "key mismatch", null)
        // Validate the persisted layout before any size arithmetic derived from it (N, 112 + 4N, 32N).
        if (!Capacity.fits(rec.length, rec.chunkSize, rec.budget)) return quarantine(sk, "persisted geometry invalid", key)
        val t = Transfer(key, rec.role)
        t.phase = rec.phase
        t.reason = rec.reason
        t.storageRef = rec.storageRef
        t.policyTag = rec.policyTag
        t.length = rec.length
        t.chunkSize = rec.chunkSize
        t.budget = rec.budget
        t.tag = rec.tag
        t.wholeDigest = rec.wholeDigest
        t.validated = rec.validated
        try {
            if (rec.manifestBinding != null) {
                // A retained manifest is exactly 112 + 4N octets for the persisted geometry.
                val n = if (rec.chunkSize > 0 && rec.length >= 0) Capacity.chunkCount(rec.length, rec.chunkSize) else -1L
                if (n < 0 || 112 + 4 * n > minOf(rec.budget, Int.MAX_VALUE - 8L)) return quarantine(sk, "manifest geometry", key)
                val mb = store.read(sk, "m", (112 + 4 * n).toInt())
                    ?: return quarantine(sk, "missing manifest blob", key)
                if (!Sha256.of(mb).contentEquals(rec.manifestBinding)) return quarantine(sk, "manifest binding mismatch", key)
                val m = Manifest.fromRetained(mb) ?: return quarantine(sk, "invalid retained manifest", key)
                if (m.transferId != key.transferId || m.length != rec.length || m.chunkSize != rec.chunkSize ||
                    m.budget != rec.budget || rec.tag == null || !m.hasTag(rec.tag)
                ) return quarantine(sk, "manifest does not match record", key)
                t.manifest = m
                t.manifestBinding = rec.manifestBinding
            } else if ("m" in names) store.delete(sk, "m")
            if (rec.recoveryBinding != null) {
                // The recovery list is exactly 32 octets per chunk.
                val n = if (rec.chunkSize > 0 && rec.length >= 0) Capacity.chunkCount(rec.length, rec.chunkSize) else -1L
                if (n < 0 || 32 * n > Int.MAX_VALUE - 8) return quarantine(sk, "recovery list size", key)
                val rb = store.read(sk, "r", (32 * n).toInt()) ?: return quarantine(sk, "missing recovery blob", key)
                if (!Sha256.of(rb).contentEquals(rec.recoveryBinding)) return quarantine(sk, "recovery binding mismatch", key)
                t.recoveryList = rb
                t.recoveryBinding = rec.recoveryBinding
            } else if ("r" in names) store.delete(sk, "r")
        } catch (e: IOException) {
            return quarantine(sk, "unreadable blob: ${e.message}", key)
        }
        consistencyError(t)?.let { return quarantine(sk, it, key) }
        register(t)
        if (t.role == Role.SENDER) originated.add(key.transferId)
        if (t.phase.isActive) activate(t, uncertain, events) else t.releaseEligible = true
        return t
    }

    private fun consistencyError(t: Transfer): String? {
        val n = if (t.chunkSize > 0 && t.length >= 0) Capacity.chunkCount(t.length, t.chunkSize) else -1
        if (t.role == Role.SENDER) {
            return when (t.phase) {
                Phase.PREPARING -> if (!Capacity.fits(t.length, t.chunkSize, t.budget) || n > Int.MAX_VALUE) "bad sender geometry" else null
                Phase.OFFERED -> if (t.manifest == null) "offered without manifest" else null
                Phase.SENT_COMPLETE -> if (t.tag == null || t.budget !in Capacity.MIN_BUDGET..Capacity.MAX_BUDGET) "sender completion without M/B" else null
                Phase.FAILED, Phase.ABANDONED -> if (t.reason == null) "terminal without reason" else null
                else -> "phase invalid for sender"
            }
        }
        return when (t.phase) {
            Phase.RECEIVING, Phase.VERIFY_NORMAL, Phase.WAIT_RECOVERY, Phase.SCAN_RECOVERY, Phase.REPAIR, Phase.VERIFY_REPAIR -> {
                val m = t.manifest ?: return "active receiver without manifest"
                val v = t.validated ?: return "active receiver without V"
                val needsList = t.phase == Phase.SCAN_RECOVERY || t.phase == Phase.REPAIR || t.phase == Phase.VERIFY_REPAIR
                when {
                    v.size != m.chunkCount -> "V size"
                    needsList != (t.recoveryList != null) -> "recovery list presence"
                    t.recoveryList != null && t.recoveryList!!.size.toLong() != 32L * m.chunkCount -> "recovery list size"
                    (t.phase == Phase.VERIFY_NORMAL || t.phase == Phase.VERIFY_REPAIR) && !v.isFull -> "verify phase with holes"
                    else -> null
                }
            }
            Phase.VERIFIED, Phase.VERIFIED_UNCONFIRMED_EXPIRED, Phase.CONFIRMED ->
                if (t.tag == null || t.wholeDigest == null) "verified without M/digest" else null
            Phase.FAILED, Phase.ABANDONED -> if (t.reason == null) "terminal without reason" else null
            else -> "phase invalid for receiver"
        }
    }

    /** Reopens storage for an active record and schedules restore work. */
    private fun activate(t: Transfer, uncertain: Boolean, events: MutableList<TacrEvent>) {
        if (t.role == Role.RECEIVER) t.needsRevalidation = uncertain && !t.validated!!.isEmpty
        if (exceedsLimits(t, limits)) {
            pause(t, PauseCause.RESOURCES, null, events)
            return
        }
        if (t.role == Role.SENDER) {
            val src = try {
                resolver.openSource(t.storageRef)
            } catch (e: IOException) {
                if (e is FatalStorageException) fail(t, Reason.FATAL_IO, events) else pause(t, PauseCause.IO, e, events)
                return
            }
            if (src.length != t.length) {
                src.close()
                fail(t, Reason.SOURCE_CHANGED, events)
                return
            }
            t.source = src
            if (t.phase == Phase.OFFERED) t.pendingData = ChunkBitmap(t.chunkCount)
            if (t.phase == Phase.PREPARING) startPrepare(t)
            return
        }
        val dest = try {
            resolver.openDestination(t.storageRef, t.length)
        } catch (e: IOException) {
            if (e is FatalStorageException) fail(t, Reason.FATAL_IO, events) else pause(t, PauseCause.IO, e, events)
            return
        }
        if (dest.length != t.length) {
            dest.close()
            fail(t, Reason.FATAL_IO, events)
            return
        }
        t.dest = dest
        if (t.needsRevalidation) {
            when (val integrity = resolver.restoreIntegrity(t.storageRef)) {
                is RestoreIntegrity.Intact -> t.needsRevalidation = false
                is RestoreIntegrity.Affected -> {
                    val clears = ChunkBitmap(t.chunkCount)
                    val layout = t.manifest!!.layout
                    for (r in integrity.ranges) {
                        if (r.isEmpty() || t.chunkCount == 0) continue
                        val first = (maxOf(0L, r.first) / t.chunkSize).toInt()
                        val last = (minOf(t.length - 1, r.last) / t.chunkSize).toInt()
                        for (i in first..minOf(last, t.chunkCount - 1)) if (layout.offsetLong(i) <= r.last) clears.set(i)
                    }
                    try {
                        publishClears(t, clears, events)
                    } catch (e: IOException) {
                        pause(t, PauseCause.IO, e, events)
                        return
                    }
                    t.needsRevalidation = false
                }
                is RestoreIntegrity.Unknown -> {
                    startRevalidation(t)
                    return
                }
            }
        }
        continueActive(t)
    }
}
