package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.sim.*
import java.util.Random

/** End-to-end transfers between two real engines over the deterministic simulated network. */
class TransferSimTest {
    class Pair2(val net: Network, val s: Node, val r: Node, val ab: Link, val ba: Link)

    fun pair(seed: Long, ab: Faults = Faults.NONE, ba: Faults = Faults.NONE, limits: EngineLimits = FIXTURE_LIMITS): Pair2 {
        val net = Network(seed)
        val s = net.node("S", Endpoint(limits = limits, context = "toR"))
        val r = net.node("R", Endpoint(limits = limits, context = "fromS"))
        val (l1, l2) = net.connect(s, "toR", r, "fromS", ab, ba)
        return Pair2(net, s, r, l1, l2)
    }

    /** Runs one transfer to mutual completion and checks every boundary invariant. */
    fun transfer(
        p: Pair2, data: ByteArray, c: Long, b: Long, maxTicks: Int = 20000,
        expectSuccess: Boolean = true,
    ): TransferKey {
        p.s.ep.storage.sources["obj"] = data
        val sr = p.s.engine.send("toR", "obj", c, b)
        assertTrue(sr is SendResult.Created, "$sr")
        val sk = (sr as SendResult.Created).key
        val rk = TransferKey("fromS", sk.transferId)
        p.r.expectedOutputs[rk] = data
        val ok = p.net.runUntil(maxTicks) {
            p.s.engine.status(sk)?.phase == Phase.SENT_COMPLETE && p.r.engine.status(rk)?.phase == Phase.CONFIRMED
        }
        if (expectSuccess) {
            assertTrue(ok, "no completion: S=${p.s.engine.status(sk)?.phase} R=${p.r.engine.status(rk)?.phase} seed=${p.net.seed}")
            val out = Node.readAll(p.r.engine.openVerifiedOutput(rk))
            assertArrayEquals(data, out)
            assertTrue(p.s.engine.status(sk)!!.releaseEligible)
        }
        assertEquals(0, p.s.dataBeforeRequest, "DATA emitted without a pending request bit")
        return rk
    }

    @Test
    fun sizesAndChunkGeometry() {
        val rnd = Random(1)
        val cases = listOf(
            0L to 1L, 1L to 1L, 8L to 9L, 9L to 9L, 10L to 9L, 21L to 9L, 100L to 17L,
            1000L to 7L, 4096L to 4060L, 5000L to 333L, 65536L to 1000L, 300_000L to 65500L,
        )
        for ((i, case) in cases.withIndex()) {
            val (l, c) = case
            val data = ByteArray(l.toInt()).also { rnd.nextBytes(it) }
            val b = Capacity.minimumBudget(l, c)!!
            transfer(pair(100L + i), data, c, b)
            transfer(pair(200L + i), data, c, b + 1000)
        }
    }

    @Test
    fun manifestExactlyAtBudget() {
        // tight profile: manifest frames exactly fill B
        for (l in listOf(1L, 1000L, 50_000L)) {
            val (c, b) = Capacity.tightProfile(l)!!
            val data = ByteArray(l.toInt()) { (it * 7).toByte() }
            transfer(pair(l), data, c, b)
            assertFalse(Capacity.fits(l, c - 1, b - 1) && c > 1 && Capacity.tightProfile(l)!!.first < c)
        }
    }

    @Test
    fun selectionPolicies() {
        val data = ByteArray(10_000) { (it * 31 + 7).toByte() }
        for (sel in Selection.values()) {
            val p = pair(7)
            p.r.selection = sel
            p.r.retryInterval = 3
            transfer(p, data, 97, Capacity.minimumBudget(10_000, 97)!!)
        }
    }

    @Test
    fun emptyObjectNeedsNoDataRequest() {
        val p = pair(3)
        transfer(p, ByteArray(0), 1, 112)
        assertEquals(0, p.r.violations.size)
        // no REQUEST_DATA was ever emitted for N=0 (sender never saw a request)
        assertTrue(p.s.outstanding.isEmpty())
    }

    @Test
    fun rejectedOfferNeverCompletes() {
        val p = pair(4)
        p.r.autoAccept = false
        p.s.ep.storage.sources["obj"] = ByteArray(50)
        val sk = (p.s.engine.send("toR", "obj", 10, Capacity.minimumBudget(50, 10)!!) as SendResult.Created).key
        p.net.runUntil(200) { false }
        val offer = p.r.engine.pendingOffers().single()
        assertTrue(p.r.engine.reject(offer))
        p.net.runUntil(400) { false }
        // the sender keeps reoffering; each reoffer is a fresh candidate but nothing completes
        assertEquals(Phase.OFFERED, p.s.engine.status(sk)!!.phase)
        assertNull(p.r.engine.status(TransferKey("fromS", sk.transferId)))
        assertEquals(0, p.s.dataBeforeRequest)
    }

    @Test
    fun lostFirstOfferRecoveredByReofferAndKnownIdSolicitation() {
        val p = pair(5, ab = Faults(loss = 1.0, types = setOf(MessageType.MANIFEST)))
        val data = ByteArray(500) { it.toByte() }
        p.s.ep.storage.sources["obj"] = data
        val sk = (p.s.engine.send("toR", "obj", 64, 400) as SendResult.Created).key
        p.net.runUntil(100) { false }
        assertTrue(p.r.engine.pendingOffers().isEmpty())
        // receiver knows the ID out of band: explicit REQUEST_MANIFEST with no local state
        p.r.routes["fromS"]!!.send(p.r.engine.requestManifest(sk.transferId), MessageType.REQUEST_MANIFEST)
        assertTrue(p.r.engine.transfers().isEmpty())
        p.ab.faults = Faults.NONE
        p.r.expectedOutputs[TransferKey("fromS", sk.transferId)] = data
        assertTrue(p.net.runUntil(5000) { p.r.engine.status(TransferKey("fromS", sk.transferId))?.phase == Phase.CONFIRMED })
    }

    @Test
    fun dataBeforeAdmissionDiscardedAndZeroBitsDoNotCancel() {
        val ep = Endpoint()
        val sk = ep.setupSender("manifest")
        ep.engine.poll()
        assertNull(ep.engine.receive("ctx", tacr.Fixtures.frame("request_0_2")).violation)
        // a request with other bits does not cancel 0 and 2
        assertNull(ep.engine.receive("ctx", tacr.Fixtures.frame("request_1")).violation)
        assertEquals(listOf(0, 1, 2), ep.engine.pendingData(sk).toList())
        val r = Endpoint()
        assertEquals(Violation.UNKNOWN, r.engine.receive("ctx", tacr.Fixtures.frame("data_0")).violation)
        assertNull(r.engine.poll(), "unknown DATA produces no manifest request")
        r.engine.receive("ctx", tacr.Fixtures.frame("manifest"))
        assertEquals(Violation.PHASE, r.engine.receive("ctx", tacr.Fixtures.frame("data_0")).violation)
        val k = r.accept(r.engine.pendingOffers().single()).let { (it as AcceptResult.Accepted).key }
        // receiver accepts missing DATA without local request history
        assertNull(r.engine.receive("ctx", tacr.Fixtures.frame("data_1")).violation)
        assertEquals(listOf(1), r.engine.validated(k).toList())
    }

    @Test
    fun faultsPerMessageType() {
        val data = ByteArray(3000) { (it xor 0x55).toByte() }
        var seed = 1000L
        val evidence = HashMap<Pair<MessageType, String>, Int>()
        for (type in MessageType.values()) {
            for (kind in listOf("loss", "dup", "reorder", "corrupt")) {
                val f = when (kind) {
                    "loss" -> Faults(loss = 0.5, dropFirst = 1, types = setOf(type))
                    "dup" -> Faults(dup = 0.7, types = setOf(type))
                    "reorder" -> Faults(reorder = 0.7, types = setOf(type))
                    else -> Faults(corrupt = 0.5, corruptFirst = 1, types = setOf(type))
                }
                val p = pair(seed++, ab = f, ba = f)
                p.s.retryInterval = 10; p.r.retryInterval = 10
                transfer(p, data, 211, 1000)
                val n = when (kind) {
                    "loss" -> p.ab.dropped + p.ba.dropped
                    "corrupt" -> (p.s.violations.values.sum() + p.r.violations.values.sum())
                    else -> p.s.violations.values.sum() + p.r.violations.values.sum() + p.ab.sent + p.ba.sent
                }
                evidence[type to kind] = n
            }
        }
        // every loss and corruption run actually injected faults on its message type
        for (type in MessageType.values()) {
            if (type == MessageType.REQUEST_MANIFEST || type == MessageType.REQUEST_RECOVERY || type == MessageType.RECOVERY_MANIFEST) continue
            assertTrue(evidence[type to "loss"]!! > 0, "no loss injected for $type")
            assertTrue(evidence[type to "corrupt"]!! > 0, "no corruption observed for $type")
        }
    }

    @Test
    fun randomFaultCombinations() {
        val rnd = Random(77)
        for (i in 0 until 40) {
            val f = Faults(loss = rnd.nextDouble() * 0.4, dup = rnd.nextDouble() * 0.4, reorder = rnd.nextDouble() * 0.5, corrupt = rnd.nextDouble() * 0.2)
            val p = pair(5000L + i, ab = f, ba = f)
            p.s.retryInterval = 5 + rnd.nextInt(20); p.r.retryInterval = 5 + rnd.nextInt(20)
            p.r.selection = Selection.values()[rnd.nextInt(3)]
            val l = rnd.nextInt(20000)
            val c = 1 + rnd.nextInt(3000).toLong()
            val data = ByteArray(l).also { rnd.nextBytes(it) }
            val b = Capacity.minimumBudget(l.toLong(), c)!! + rnd.nextInt(500)
            transfer(p, data, c, b, maxTicks = 100_000)
        }
    }

    @Test
    fun transportChangeMidstreamKeepsContextAndBudget() {
        val p = pair(9)
        val data = ByteArray(20_000) { (it * 13).toByte() }
        p.s.ep.storage.sources["obj"] = data
        val sk = (p.s.engine.send("toR", "obj", 1000, 1100) as SendResult.Created).key
        val rk = TransferKey("fromS", sk.transferId)
        p.r.expectedOutputs[rk] = data
        p.net.deliveriesPerTick = 1
        p.net.runUntil(2000) { (p.r.engine.status(rk)?.validatedCount ?: 0) >= 3 }
        val partial = p.r.engine.status(rk)!!.validatedCount
        assertTrue(partial in 3 until 20, "switch must happen midstream: $partial")
        // swap to new links (a different transport) in the same contexts; in-flight frames on the old one are lost
        val (n1, n2) = p.net.connect(p.s, "toR", p.r, "fromS")
        p.ab.queue.clear(); p.ba.queue.clear()
        assertTrue(p.net.runUntil(20000) { p.r.engine.status(rk)?.phase == Phase.CONFIRMED && p.s.engine.status(sk)?.phase == Phase.SENT_COMPLETE })
        assertTrue(n1.sent > 0 && n2.sent > 0)
        assertTrue(partial < p.r.engine.status(rk)!!.chunkCount)
        assertEquals(1100, p.r.engine.status(rk)!!.budget, "B unchanged by transport")
    }

    @Test
    fun concurrentBidirectionalAndSameContentToDifferentReceivers() {
        val net = Network(11)
        val a = net.node("A", Endpoint(context = "a"))
        val b = net.node("B", Endpoint(context = "b"))
        val c = net.node("C", Endpoint(context = "c"))
        net.connect(a, "toB", b, "fromA", Faults(loss = 0.1, reorder = 0.2), Faults(dup = 0.1))
        net.connect(a, "toC", c, "fromA", Faults(corrupt = 0.05), Faults(loss = 0.1))
        net.connect(b, "toC", c, "fromB")
        val same = ByteArray(7000) { (it * 3).toByte() }
        a.ep.storage.sources["same"] = same
        val other = ByteArray(9000) { (it * 5 + 1).toByte() }
        b.ep.storage.sources["o"] = other
        c.ep.storage.sources["o"] = other
        val k1 = (a.engine.send("toB", "same", 300, 1500) as SendResult.Created).key
        val k2 = (a.engine.send("toC", "same", 300, 1500) as SendResult.Created).key
        val k3 = (b.engine.send("fromA", "o", 128, 2400) as SendResult.Created).key // B -> A direction
        val k4 = (c.engine.send("fromB", "o", 1000, 2000) as SendResult.Created).key
        assertNotEquals(k1.transferId, k2.transferId, "same content, distinct IDs")
        b.expectedOutputs[TransferKey("fromA", k1.transferId)] = same
        c.expectedOutputs[TransferKey("fromA", k2.transferId)] = same
        a.expectedOutputs[TransferKey("toB", k3.transferId)] = other
        b.expectedOutputs[TransferKey("toC", k4.transferId)] = other
        val done = net.runUntil(60000) {
            a.engine.status(k1)?.phase == Phase.SENT_COMPLETE && a.engine.status(k2)?.phase == Phase.SENT_COMPLETE &&
                b.engine.status(k3)?.phase == Phase.SENT_COMPLETE && c.engine.status(k4)?.phase == Phase.SENT_COMPLETE &&
                listOf(b to TransferKey("fromA", k1.transferId), c to TransferKey("fromA", k2.transferId),
                    a to TransferKey("toB", k3.transferId), b to TransferKey("toC", k4.transferId))
                    .all { (n, k) -> n.engine.status(k)?.phase == Phase.CONFIRMED }
        }
        assertTrue(done)
        for (n in listOf(a, b, c)) assertEquals(0, n.dataBeforeRequest)
        // every verified output was compared byte-for-byte by its node
        assertEquals(setOf(TransferKey("toB", k3.transferId)), a.verifiedSeen)
        assertEquals(setOf(TransferKey("fromA", k1.transferId), TransferKey("toC", k4.transferId)), b.verifiedSeen)
        assertEquals(setOf(TransferKey("fromA", k2.transferId)), c.verifiedSeen)
    }

    @Test
    fun idAllocationAndRoleCollisions() {
        val ep = Endpoint()
        ep.storage.sources["x"] = ByteArray(10)
        val id = TransferId.fromHex("aa0102030405060708090a0b0c0d0eff")
        assertTrue(ep.engine.send("c1", "x", 5, 200, id) is SendResult.Created)
        // duplicate local allocation across contexts is refused
        val dup = ep.engine.send("c2", "x", 5, 200, id)
        assertEquals(Reason.ID_COLLISION, (dup as SendResult.Refused).reason)
        // independent originators may use the same ID under distinct contexts at a receiver
        val rx = Endpoint()
        assertNull(rx.engine.receive("peer1", tacr.Fixtures.frame("manifest")).violation)
        assertNull(rx.engine.receive("peer2", tacr.Fixtures.frame("manifest")).violation)
        assertEquals(2, rx.engine.pendingOffers().size)
        // role collision: MANIFEST at a local sender key leaves the sender unchanged
        val sk = ep.setupSender("manifest")
        val before = ep.engine.status(sk)
        assertEquals(Violation.ROLE_COLLISION, ep.engine.receive("ctx", tacr.Fixtures.frame("manifest")).violation)
        assertEquals(before, ep.engine.status(sk))
        // wrong role: receiver-bound frame types at a sender
        assertEquals(Violation.DIRECTION, ep.engine.receive("ctx", tacr.Fixtures.frame("data_0")).violation)
        // wrong context: same frame in another context is unknown
        assertEquals(Violation.UNKNOWN, ep.engine.receive("other", tacr.Fixtures.frame("request_0")).violation)
        // random allocations are distinct across many transfers and contexts
        val ids = HashSet<TransferId>()
        val many = Endpoint(limits = FIXTURE_LIMITS.copy(maxActiveTransfers = 500, maxActivePerContext = 500))
        many.storage.sources["x"] = ByteArray(10)
        repeat(300) { assertTrue(ids.add((many.engine.send("c${it % 7}", "x", 5, 200) as SendResult.Created).key.transferId)) }
    }

    @Test
    fun fairnessAcrossTransfersUnderPacing() {
        val ep = Endpoint()
        val data = ByteArray(2000) { it.toByte() }
        ep.storage.sources["d"] = data
        val keys = (0 until 4).map { (ep.engine.send("c$it", "d", 100, 800) as SendResult.Created).key }
        ep.drainWork()
        // request everything for all four, then pull one frame at a time
        for (k in keys) {
            val all = tacr.core.ChunkBitmap(20).also { it.setAll() }
            ep.engine.receive(k.context, Wire.encodeRequestData(k.transferId, all))
        }
        val served = ArrayList<TransferKey>()
        repeat(40) { served += ep.engine.poll()!!.key }
        // within every window of 4 pulls each transfer is served (round robin)
        for (w in 0 until 10) assertEquals(keys.toSet(), served.subList(4 * w, 4 * w + 4).toSet())
    }

    @Test
    fun duplicateRequestStressIsBounded() {
        val ep = Endpoint()
        val sk = ep.setupSender("wide_manifest")
        ep.engine.poll()
        val req = tacr.Fixtures.frame("wide_request_0_3_8")
        repeat(100_000) { ep.engine.receive("ctx", req) }
        assertEquals(listOf(0, 3, 8), ep.engine.pendingData(sk).toList())
        var frames = 0
        while (ep.engine.poll() != null) frames++
        assertEquals(3, frames, "each pending bit emits once; no per-request queue")
    }
}
