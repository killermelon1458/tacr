package tacrbench

import tacr.core.ByteDestination
import tacr.core.ByteSource
import tacr.core.FatalStorageException
import tacr.core.MemoryDestination
import tacr.core.MemorySource
import tacr.store.DirectoryStorage
import tacr.store.FileStateStore
import tacr.store.MemoryStateStore
import tacr.v1.AcceptResult
import tacr.v1.EngineLimits
import tacr.v1.Phase
import tacr.v1.SendResult
import tacr.v1.StorageResolver
import tacr.v1.TacrEngine
import tacr.v1.TacrEvent
import tacr.v1.TransferKey
import java.io.File
import java.io.FileNotFoundException

const val CONTEXT = "bench"

/** Application-side in-memory storage resolver (the library ships MemorySource/MemoryDestination). */
class MemResolver(private val sources: Map<String, ByteArray>) : StorageResolver {
    private val dests = HashMap<String, MemoryDestination>()
    override fun openSource(ref: String): ByteSource = MemorySource(sources[ref] ?: throw FileNotFoundException(ref))
    override fun createDestination(ref: String, length: Long): ByteDestination {
        require(length <= Int.MAX_VALUE - 8) { "memory destination too large" }
        return MemoryDestination(length.toInt()).also { dests[ref] = it }
    }
    override fun openDestination(ref: String, length: Long): ByteDestination =
        dests[ref] ?: throw FatalStorageException("destination $ref missing")
}

/** Application resource policy sized for one transfer (local policy only, never a wire limit). */
fun limitsFor(l: Long, c: Long, b: Long): EngineLimits {
    val n = Geometry.chunkCount(l, c)
    val d = EngineLimits()
    return EngineLimits(
        maxFrameBytes = maxOf(d.maxFrameBytes, b).coerceAtMost((Int.MAX_VALUE - 8).toLong()),
        maxObjectLength = maxOf(d.maxObjectLength, l),
        maxChunks = maxOf(d.maxChunks.toLong(), n).toInt(),
        maxReceiveStorageBytes = maxOf(d.maxReceiveStorageBytes, 2 * l),
        maxMetadataBytes = maxOf(d.maxMetadataBytes, 96 * n + (8L shl 20)),
    )
}

abstract class KEndpoint(val storage: String, val work: File) {
    abstract val engine: TacrEngine
    var key: TransferKey? = null

    fun poll(): ByteArray? = engine.poll()?.frame
    fun workAll(): Int {
        var n = 0
        while (engine.hasWork()) { engine.work(); n++ }
        return n
    }
    fun phase(): Phase = engine.status(key!!)!!.phase
    fun retry() { engine.retry(key!!) }
    open fun close() { engine.close() }
}

class KSender(storage: String, work: File, dataDir: File, val l: Long, val c: Long, val b: Long, limits: EngineLimits,
              cache: String = "warm") : KEndpoint(storage, work) {
    init { if (storage == "durable" && cache == "cold") Objects.evict(Objects.path(dataDir, l)) }
    val expected: String = Objects.expectedSha(dataDir, l)
    private val ref = Objects.path(dataDir, l).name
    override val engine: TacrEngine = if (storage == "durable") {
        TacrEngine.open(FileStateStore(File(work, "state")), DirectoryStorage(Objects.path(dataDir, l).parentFile, File(work, "out")), limits)
    } else {
        TacrEngine.open(MemoryStateStore(), MemResolver(mapOf(ref to Objects.load(dataDir, l))), limits)
    }

    fun prepare() {
        val r = engine.send(CONTEXT, ref, c, b)
        key = (r as? SendResult.Created ?: error("send refused: $r")).key
        workAll()
        check(phase() == Phase.OFFERED) { "sender phase ${phase()}" }
    }

    fun receive(f: ByteArray) { engine.receive(CONTEXT, f) }
}

class KReceiver(storage: String, work: File, limits: EngineLimits, private val expect: LongArray?) : KEndpoint(storage, work) {
    override val engine: TacrEngine = if (storage == "durable") {
        TacrEngine.open(FileStateStore(File(work, "state")), DirectoryStorage(File(work, "in"), File(work, "out")), limits)
    } else {
        TacrEngine.open(MemoryStateStore(), MemResolver(emptyMap()), limits)
    }
    var chunks = 0
    var offeredAt = 0L
    var acceptedAt = 0L
    var allValidAt = 0L
    var verifiedAt = 0L
    var confirmedAt = 0L

    /** Supplies one frame; accepts the first offer (requesting all chunks); records phase times from events. */
    fun receive(f: ByteArray) {
        val res = engine.receive(CONTEXT, f)
        for (e in res.events) handle(e)
    }

    fun handle(e: TacrEvent) {
        when (e) {
            is TacrEvent.OfferReceived -> if (key == null) {
                offeredAt = now()
                val m = e.offer.manifest
                if (expect != null) check(m.length == expect[0] && m.chunkSize == expect[1] && m.budget == expect[2]) { "unexpected offer geometry" }
                val r = engine.accept(e.offer, "out.bin")
                check(r is AcceptResult.Accepted) { "accept refused: $r" }
                key = e.offer.key
                chunks = m.chunkCount
                acceptedAt = now()
            }
            is TacrEvent.PhaseChanged -> {
                val t = now()
                when (e.phase) {
                    Phase.VERIFY_NORMAL -> if (allValidAt == 0L) allValidAt = t
                    Phase.VERIFIED -> if (verifiedAt == 0L) verifiedAt = t
                    Phase.CONFIRMED -> { if (verifiedAt == 0L) verifiedAt = t; confirmedAt = t }
                    else -> {}
                }
            }
            else -> {}
        }
    }

    fun workAllEvents(): Int {
        var n = 0
        while (engine.hasWork()) { engine.work().events.forEach { handle(it) }; n++ }
        return n
    }

    fun outputSha(): String = engine.openVerifiedOutput(key!!).use { Hex.sha256(it) }
}
