package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.Fixtures
import tacr.core.ChunkLayout
import tacr.core.Crc32c
import tacr.core.FatalStorageException
import tacr.core.Sha256
import tacr.sim.*
import java.util.Random

/** Exceptional SHA-256 recovery driven by genuine CRC-32C collisions. */
class RecoveryTest {
    private fun idx(frame: ByteArray) = Wire.u32(frame, 28).toInt()

    /** Replaces chunk bytes of the first DATA emission of each index in [targets] with a same-CRC variant. */
    private fun collider(targets: Set<Int>, rnd: Random): (ByteArray, MessageType) -> ByteArray {
        val done = HashSet<Int>()
        return { f, t ->
            if (t == MessageType.DATA && idx(f) in targets && done.add(idx(f))) {
                val chunk = f.copyOfRange(32, f.size - 4)
                val bad = CrcForge.collide(chunk, rnd)
                val g = f.copyOf()
                System.arraycopy(bad, 0, g, 32, bad.size)
                assertEquals(Crc32c.of(f, 0, f.size - 4), Crc32c.of(g, 0, g.size - 4), "frame CRC unchanged by same-CRC chunk change")
                g
            } else f
        }
    }

    private fun run(seed: Long, size: Int, c: Long, targets: Set<Int>, ab: Faults = Faults.NONE, ba: Faults = Faults.NONE): Pair<TransferSimTest.Pair2, TransferKey> {
        val sim = TransferSimTest()
        val p = sim.pair(seed, ab, ba)
        p.ab.mutator = collider(targets, Random(seed))
        p.s.retryInterval = 7; p.r.retryInterval = 7
        val data = ByteArray(size).also { Random(seed * 31).nextBytes(it) }
        val rk = sim.transfer(p, data, c, Capacity.minimumBudget(size.toLong(), c)!! + 64)
        assertEquals(1, p.s.engine.status(TransferKey("toR", rk.transferId))!!.completedRecoveryPasses, "recovery exercised")
        return p to rk
    }

    @Test
    fun fixtureCollisionPairAndFrameCrc() {
        val d0 = Fixtures.frame("data_0")
        val c0 = Fixtures.frame("collision_data_0")
        assertEquals(Crc32c.of(d0, 32, 9), Crc32c.of(c0, 32, 9))
        assertArrayEquals(d0.copyOfRange(d0.size - 4, d0.size), c0.copyOfRange(c0.size - 4, c0.size), "frame CRC equal")
        assertFalse(Sha256.of(d0, 32, 9).contentEquals(Sha256.of(c0, 32, 9)))
    }

    @Test
    fun fixtureCollisionEndToEndAgainstRealSender() {
        // The real Kotlin sender serves the fixture object; the link substitutes the fixture's collision bytes for chunk 0.
        val sim = TransferSimTest()
        val p = sim.pair(42)
        val collision = Fixtures.frame("collision_data_0")
        var first = true
        p.ab.mutator = { f, t ->
            if (t == MessageType.DATA && idx(f) == 0 && first) { first = false; val g = f.copyOf(); System.arraycopy(collision, 32, g, 32, 9); g } else f
        }
        p.r.retryInterval = 5; p.s.retryInterval = 5
        val data = Fixtures.sources["manifest"]!!
        val rk = sim.transfer(p, data, 9, 192)
        val sk = TransferKey("toR", rk.transferId)
        assertEquals(1, p.s.engine.status(sk)!!.completedRecoveryPasses, "one recovery pass")
        assertTrue(p.r.violations.isEmpty() || p.r.violations.keys.all { it == Violation.PHASE || it == Violation.CHUNK_SHA }, "${p.r.violations}")
    }

    @Test
    fun singleAndMultipleCollisions() {
        run(1, 50 * 100 + 37, 100, setOf(3))
        run(2, 50 * 100 + 37, 100, setOf(0, 7, 19, 50))
        run(3, 4000, 400, (0 until 10).toSet())
    }

    @Test
    fun recoveryControlFramesUnderFaults() {
        val rec = setOf(MessageType.REQUEST_RECOVERY, MessageType.RECOVERY_MANIFEST)
        var seed = 300L
        for (f in listOf(Faults(dropFirst = 2, types = rec), Faults(dup = 0.9, types = rec), Faults(reorder = 0.9, dup = 0.5, types = rec),
            Faults(corruptFirst = 2, types = rec), Faults(loss = 0.3, dup = 0.3, reorder = 0.3, corrupt = 0.1))) {
            run(seed++, 3000, 97, setOf(1, 5), f, f)
        }
    }

    @Test
    fun concurrentHashingBothDirections() {
        val net = Network(77)
        val a = net.node("A", Endpoint(context = "a")).also { it.workPerTick = 64 }
        val b = net.node("B", Endpoint(context = "b")).also { it.workPerTick = 64 }
        val (ab, ba) = net.connect(a, "toB", b, "fromA")
        ab.mutator = collider(setOf(2, 9), Random(1))
        ba.mutator = collider(setOf(4), Random(2))
        val d1 = ByteArray(5000) { (it * 7).toByte() }
        val d2 = ByteArray(6000) { (it * 11).toByte() }
        a.ep.storage.sources["x"] = d1
        b.ep.storage.sources["y"] = d2
        val k1 = (a.engine.send("toB", "x", 250, 2000) as SendResult.Created).key
        val k2 = (b.engine.send("fromA", "y", 300, 2000) as SendResult.Created).key
        b.expectedOutputs[TransferKey("fromA", k1.transferId)] = d1
        a.expectedOutputs[TransferKey("toB", k2.transferId)] = d2
        a.retryInterval = 9; b.retryInterval = 9
        assertTrue(net.runUntil(50000) {
            b.engine.status(TransferKey("fromA", k1.transferId))?.phase == Phase.CONFIRMED &&
                a.engine.status(TransferKey("toB", k2.transferId))?.phase == Phase.CONFIRMED
        })
        assertEquals(1, a.engine.status(k1)!!.completedRecoveryPasses)
        assertEquals(1, b.engine.status(k2)!!.completedRecoveryPasses)
    }

    // ---------------------------------------------------- directed, fake sender

    /** A hand-driven receiver fed by test-built frames (no sender engine). */
    private class Rx(val l: Int, val c: Long, val data: ByteArray, crcOverride: Map<Int, Int> = emptyMap(), digest: ByteArray? = null) {
        val ep = Endpoint()
        val id = TransferId(ByteArray(16) { 7 })
        val layout = ChunkLayout.of(l.toLong(), c)
        val n = layout.chunkCountInt()
        val crcs = IntArray(n) { crcOverride[it] ?: Crc32c.of(data, layout.offsetLong(it).toInt(), layout.chunkLengthInt(it)) }
        val b = Capacity.minimumBudget(l.toLong(), c)!!
        val manifest = Wire.encodeManifest(id, l.toLong(), c, b, digest ?: Sha256.of(data), crcs)
        val m = Endpoint.fixtureManifestFrom(manifest)
        val key = TransferKey(ep.context, id)

        init {
            assertNull(ep.engine.receive(ep.context, manifest).violation)
            assertTrue(ep.accept(ep.engine.pendingOffers().single()) is AcceptResult.Accepted)
        }

        fun chunk(i: Int, bytes: ByteArray = data): ByteArray {
            val off = layout.offsetLong(i).toInt(); val len = layout.chunkLengthInt(i)
            return Wire.encodeData(id, i, len) { f, o -> System.arraycopy(bytes, off, f, o, len) }
        }
        fun recovery(src: ByteArray): ByteArray {
            val d = ByteArray(32 * n)
            for (i in 0 until n) System.arraycopy(Sha256.of(src, layout.offsetLong(i).toInt(), layout.chunkLengthInt(i)), 0, d, 32 * i, 32)
            return Wire.encodeRecovery(id, m.tag(), d)
        }
        fun rx(f: ByteArray) = ep.engine.receive(ep.context, f).violation
        fun phase() = ep.engine.status(key)!!.phase
        fun work() = ep.drainWork()
    }

    @Test
    fun finalDigestMismatchWithAllChunkShaMatchingIsTerminal() {
        val data = ByteArray(100) { it.toByte() }
        val r = Rx(100, 30, data, digest = ByteArray(32) { 1 })
        for (i in 0 until r.n) assertNull(r.rx(r.chunk(i)))
        assertEquals(Phase.VERIFY_NORMAL, r.phase())
        r.work()
        assertEquals(Phase.WAIT_RECOVERY, r.phase())
        assertFalse(r.ep.engine.status(r.key)!!.verified)
        assertEquals(MessageType.REQUEST_RECOVERY, r.ep.engine.poll()!!.type)
        // recovery response cannot be accepted before WAIT_RECOVERY in another transfer; here it is eligible
        assertNull(r.rx(r.recovery(data)))
        r.work()
        assertEquals(Phase.FAILED, r.phase())
        assertEquals(Reason.INTEGRITY_INCONSISTENCY, r.ep.engine.status(r.key)!!.reason)
        assertNull(r.ep.engine.poll(), "no new recovery and no COMPLETE")
        assertFalse(r.ep.engine.retry(r.key))
    }

    @Test
    fun shaMatchWithCrcMismatchFailsAsInconsistent() {
        // Manifest CRC of chunk 0 describes X, the whole digest and recovery list describe Y.
        val rnd = Random(5)
        val y = ByteArray(60).also { rnd.nextBytes(it) }
        val x = y.copyOf().also { it[0] = (it[0] + 1).toByte() }
        val r = Rx(60, 20, x, digest = Sha256.of(y))
        for (i in 0 until r.n) assertNull(r.rx(r.chunk(i)))
        r.work()
        assertEquals(Phase.WAIT_RECOVERY, r.phase())
        assertNull(r.rx(r.recovery(y)))
        r.work()
        assertEquals(Phase.REPAIR, r.phase())
        assertEquals(listOf(0), r.ep.engine.missing(r.key).toList())
        // Y's chunk 0 matches the recovery SHA but not the manifest CRC
        assertNull(r.rx(r.chunk(0, y)))
        assertEquals(Phase.FAILED, r.phase())
        assertEquals(Reason.INTEGRITY_INCONSISTENCY, r.ep.engine.status(r.key)!!.reason)
    }

    @Test
    fun scanDetectsShaMatchCrcMismatchInStoredChunk() {
        // Stored chunk passes CRC in RECEIVING, list SHA equals it, but whole digest differs -> scan no invalid -> VERIFY_REPAIR fails.
        // And a list whose SHA equals stored bytes while manifest CRC differs cannot arise without a CRC mismatch at store time.
        val data = ByteArray(90) { (it * 3).toByte() }
        val r = Rx(90, 30, data)
        for (i in 0 until r.n) assertNull(r.rx(r.chunk(i)))
        // corrupt durable storage after the write (same length, readable)
        val ref = r.ep.destRef(r.key)
        r.ep.storage.durable(ref)[45] = (r.ep.storage.durable(ref)[45] + 1).toByte()
        r.work()
        assertEquals(Phase.WAIT_RECOVERY, r.phase(), "storage corruption after durable write triggers recovery")
        // DATA cannot change bytes while waiting or scanning
        assertEquals(Violation.PHASE, r.rx(r.chunk(1)))
        assertNull(r.rx(r.recovery(data)))
        assertEquals(Phase.SCAN_RECOVERY, r.phase())
        assertEquals(Violation.PHASE, r.rx(r.chunk(1)), "no DATA during the scan")
        // identical list ignored, different valid list conflicts later
        assertNull(r.rx(r.recovery(data)))
        r.work()
        assertEquals(Phase.REPAIR, r.phase())
        assertEquals(listOf(1), r.ep.engine.missing(r.key).toList())
        assertNull(r.rx(r.recovery(data)), "identical list in REPAIR is ignored")
        assertEquals(Phase.REPAIR, r.phase())
        assertNull(r.rx(r.chunk(1)))
        r.work()
        assertEquals(Phase.VERIFIED, r.phase())
        assertArrayEquals(data, Node.readAll(r.ep.engine.openVerifiedOutput(r.key)))
    }

    @Test
    fun differentValidRecoveryListConflicts() {
        val data = ByteArray(90) { (it * 3).toByte() }
        val r = Rx(90, 30, data)
        val bad = data.copyOf().also { it[0] = (it[0] + 1).toByte() }
        // store a same-CRC collision for chunk 1
        val chunk1 = data.copyOfRange(30, 60)
        val col = CrcForge.collide(chunk1, Random(9))
        val withCol = data.copyOf().also { System.arraycopy(col, 0, it, 30, 30) }
        assertNull(r.rx(r.chunk(0)))
        assertNull(r.rx(r.chunk(1, withCol)))
        assertNull(r.rx(r.chunk(2)))
        r.work()
        assertEquals(Phase.WAIT_RECOVERY, r.phase())
        assertNull(r.rx(r.recovery(data)))
        r.work()
        assertEquals(Phase.REPAIR, r.phase())
        // duplicate old collision DATA fails the stronger check regardless of request history
        assertEquals(Violation.CHUNK_SHA, r.rx(r.chunk(1, withCol)))
        assertEquals(Phase.REPAIR, r.phase())
        assertNull(r.rx(r.recovery(bad)))
        assertEquals(Phase.FAILED, r.phase())
        assertEquals(Reason.RECOVERY_CONFLICT, r.ep.engine.status(r.key)!!.reason)
    }

    @Test
    fun fatalIoDuringVerifyIsNotADigestMismatch() {
        val data = ByteArray(90) { (it * 5).toByte() }
        val r = Rx(90, 30, data)
        for (i in 0 until r.n) assertNull(r.rx(r.chunk(i)))
        r.ep.storage.disks.remove(r.ep.destRef(r.key)) // destination vanishes: reads fail
        r.work()
        assertEquals(Phase.FAILED, r.phase())
        assertEquals(Reason.FATAL_IO, r.ep.engine.status(r.key)!!.reason)
    }

    @Test
    fun recoveryBeforeWaitRecoveryIgnoredAndSenderListMatchesFixture() {
        val ep = Endpoint()
        val sk = ep.setupSender("manifest")
        ep.engine.poll()
        ep.engine.receive("ctx", Fixtures.frame("request_recovery"))
        ep.drainWork()
        assertArrayEquals(Fixtures.frame("recovery_manifest"), ep.engine.poll()!!.frame)
        // the empty object recovery shape is codec-only: an empty transfer never enters recovery
        val e = Endpoint()
        e.engine.receive("ctx", Fixtures.frame("empty_manifest"))
        val k = (e.accept(e.engine.pendingOffers().single()) as AcceptResult.Accepted).key
        e.drainWork()
        assertEquals(Phase.VERIFIED, e.engine.status(k)!!.phase)
        assertEquals(Violation.PHASE, e.engine.receive("ctx", Fixtures.frame("empty_recovery_shape")).violation)
        assertEquals(1, ep.engine.status(sk)!!.completedRecoveryPasses)
    }
}
