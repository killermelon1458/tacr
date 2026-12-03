package tacr.sim

import tacr.Fixtures
import tacr.core.ChunkBitmap
import tacr.core.Sha256
import tacr.store.MemoryStateStore
import tacr.store.StateStore
import tacr.v1.*

/** Fixture limits: the fixtures' 2^32-1 cap is represented by the JVM array ceiling (all fixture frames are tiny). */
val FIXTURE_LIMITS = EngineLimits(maxFrameBytes = Int.MAX_VALUE - 8L)

/**
 * One endpoint (engine + durable store + simulated storage) with crash
 * injection. A "restart" discards the engine and unsynced storage writes
 * and reopens from the durable store.
 */
class Endpoint(
    var limits: EngineLimits = FIXTURE_LIMITS,
    val store: StateStore = MemoryStateStore(),
    val storage: SimStorage = SimStorage(),
    val context: String = "ctx",
) {
    var cutAt: CutPoint? = null
    var cutFilter: (String) -> Boolean = { true }
    var crashed = false
    /** Counts every fault-hook invocation; crash when it reaches [crashAtCount]. */
    var hookCount = 0
    var crashAtCount = -1
    val hookLog = ArrayList<String>()
    val hook = FaultHook { point, _, detail ->
        hookCount++
        if (hookCount == crashAtCount) {
            crashAtCount = -1
            crashed = true
            hookLog.add("$point $detail")
            throw SimulatedCrash("#$hookCount $point $detail")
        }
        if (point == cutAt && cutFilter(detail)) {
            cutAt = null
            crashed = true
            throw SimulatedCrash("$point $detail")
        }
    }
    var engine: TacrEngine = TacrEngine.open(store, storage, limits, hook)

    fun restart(newLimits: EngineLimits = limits) {
        limits = newLimits
        storage.crash()
        crashed = false
        engine = TacrEngine.open(store, storage, limits, hook)
    }

    /** Runs work until restore revalidation has finished (one byte per step so later jobs do not start). */
    fun drainRestore() {
        var guard = 0
        while (engine.transfers().any { engine.status(it)?.restoring == true }) {
            engine.work(1)
            check(++guard < 10_000_000)
        }
    }

    fun drainWork(): List<TacrEvent> {
        val ev = ArrayList<TacrEvent>()
        var guard = 0
        while (engine.hasWork()) {
            ev += engine.work().events
            check(++guard < 10_000_000)
        }
        return ev
    }

    /** Runs [block]; a [SimulatedCrash] marks the endpoint crashed instead of propagating. */
    fun <T> guarded(block: () -> T): T? = try {
        block()
    } catch (c: SimulatedCrash) {
        crashed = true
        null
    }

    // -------------------------------------------------------------- setups

    fun setupSender(manifestName: String): TransferKey {
        val m = fixtureManifest(manifestName)
        storage.sources["src"] = Fixtures.sources[manifestName]!!.copyOf()
        val r = engine.send(context, "src", m.chunkSize, m.budget, m.transferId)
        check(r is SendResult.Created) { "send refused: $r" }
        drainWork()
        val out = engine.manifest(r.key)!!.encoded()
        check(out.contentEquals(Fixtures.frame(manifestName))) { "self-built manifest differs from the golden frame" }
        return r.key
    }

    /**
     * Installs a consistent durable receiver record for [phase] (fixture `setup`)
     * and opens a clean engine over it. Validated chunks hold real source bytes.
     */
    fun setupReceiver(manifestName: String, phase: Phase, validated: List<Int>? = null): TransferKey {
        val m = fixtureManifest(manifestName)
        val src = Fixtures.sources[manifestName]!!
        val key = TransferKey(context, m.transferId)
        val n = m.chunkCount
        val ref = destRef(key)
        val full = phase in setOf(Phase.VERIFY_NORMAL, Phase.WAIT_RECOVERY, Phase.SCAN_RECOVERY, Phase.VERIFY_REPAIR) || phase.isVerified
        val v = ChunkBitmap.of(n, validated ?: if (full) (0 until n).toList() else emptyList())
        storage.createDestination(ref, m.length)
        val disk = storage.disks[ref]!!
        for (i in 0 until n) if (v[i] || phase.isVerified) {
            val off = m.layout.offsetLong(i).toInt(); val len = m.layout.chunkLengthInt(i)
            System.arraycopy(src, off, disk.durable, off, len)
        }
        val sk = Keys.storeKey(key)
        val active = phase.isActive
        val needsList = phase == Phase.SCAN_RECOVERY || phase == Phase.REPAIR || phase == Phase.VERIFY_REPAIR
        var mb: ByteArray? = null
        var rb: ByteArray? = null
        if (active) {
            store.write(sk, "m", m.encoded()); mb = Sha256.of(m.encoded())
        }
        if (needsList) {
            val list = ByteArray(32 * n)
            for (i in 0 until n) System.arraycopy(Sha256.of(src, m.layout.offsetLong(i).toInt(), m.layout.chunkLengthInt(i)), 0, list, 32 * i, 32)
            store.write(sk, "r", list); rb = Sha256.of(list)
        }
        val rec = StateRecord(
            Role.RECEIVER, phase, null, context, m.transferId, ref, "", m.length, m.chunkSize, m.budget,
            m.tag(), if (phase.isVerified) m.wholeSha256() else null, mb, rb, if (active) v else null,
        )
        store.write(sk, "s", rec.encode())
        reopenClean()
        if (phase == Phase.VERIFIED) engine.retry(key)
        return key
    }

    fun reopenClean() {
        engine.close()
        engine = TacrEngine.open(store, storage, limits, hook)
    }

    fun destRef(key: TransferKey) = "dest-${key.transferId}"

    fun accept(offer: PendingOffer, requestMissing: Boolean = false) = engine.accept(offer, destRef(offer.key), requestMissing)

    companion object {
        fun fixtureManifest(name: String): Manifest = fixtureManifestFrom(Fixtures.frame(name))

        fun fixtureManifestFrom(bytes: ByteArray): Manifest {
            val f = (Wire.decode(bytes, Wire.MAX_WIRE_FRAME) as Wire.Result.Ok).frame
            return (Manifest.parse(f) as Manifest.ParseResult.Ok).manifest
        }
    }
}
