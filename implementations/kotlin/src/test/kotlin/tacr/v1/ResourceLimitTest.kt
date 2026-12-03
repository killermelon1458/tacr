package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.Fixtures
import tacr.core.Crc32c
import tacr.core.Sha256
import tacr.sim.*
import java.util.Random

class ResourceLimitTest {
    private val base = FIXTURE_LIMITS

    /** A distinct valid MANIFEST for (id byte, L, C, B). */
    private fun manifest(id: Int, l: Int, c: Long, b: Long): ByteArray {
        val data = ByteArray(l) { (it * 7 + id).toByte() }
        val n = Capacity.chunkCount(l.toLong(), c).toInt()
        val crcs = IntArray(n) { Crc32c.of(data, (it * c).toInt(), minOf(c, l - it * c).toInt()) }
        return Wire.encodeManifest(TransferId(ByteArray(16) { id.toByte() }), l.toLong(), c, b, Sha256.of(data), crcs)
    }

    @Test
    fun pendingOfferLimitsTotalAndPerContext() {
        val ep = Endpoint(limits = base.copy(maxPendingOffers = 3, maxPendingOffersPerContext = 2))
        assertNull(ep.engine.receive("a", manifest(1, 10, 5, 200)).violation)
        assertNull(ep.engine.receive("a", manifest(2, 10, 5, 200)).violation)               // at per-context limit
        assertEquals(Violation.ADMISSION, ep.engine.receive("a", manifest(3, 10, 5, 200)).violation) // above
        assertNull(ep.engine.receive("b", manifest(3, 10, 5, 200)).violation)               // at total limit
        assertEquals(Violation.ADMISSION, ep.engine.receive("c", manifest(4, 10, 5, 200)).violation)
        // identical repeats and conflicts at existing pending keys do not consume quota
        assertNull(ep.engine.receive("a", manifest(1, 10, 5, 200)).violation)
        assertEquals(3, ep.engine.pendingOffers().size)
        // D2R-14 local choice: at a pending key, conflict classification precedes the (exhausted) budget check
        val r = ep.engine.receive("a", manifest(1, 12, 5, 200))
        assertNull(r.violation)
        assertEquals(1, r.events.filterIsInstance<TacrEvent.OfferConflict>().size)
        assertEquals(3, ep.engine.pendingOffers().size)
    }

    @Test
    fun objectAndChunkLimitsAtBoundary() {
        val ep = Endpoint(limits = base.copy(maxObjectLength = 100, maxChunks = 10))
        assertNull(ep.engine.receive("a", manifest(1, 100, 10, 500)).violation)          // L at, N at
        assertEquals(Violation.ADMISSION, ep.engine.receive("a", manifest(2, 101, 11, 500)).violation) // L above
        assertEquals(Violation.ADMISSION, ep.engine.receive("a", manifest(3, 99, 9, 500)).violation)   // N=11 above
        assertNull(ep.engine.receive("a", manifest(4, 99, 10, 500)).violation)
        // sender side uses the same local limits
        ep.storage.sources["big"] = ByteArray(101)
        assertEquals(Reason.RESOURCES, (ep.engine.send("s", "big", 11, 500) as SendResult.Refused).reason)
        ep.storage.sources["ok"] = ByteArray(100)
        assertTrue(ep.engine.send("s", "ok", 10, 500) is SendResult.Created)
    }

    @Test
    fun frameCapForOriginatedBudget() {
        val ep = Endpoint(limits = base.copy(maxFrameBytes = 500))
        ep.storage.sources["x"] = ByteArray(100)
        assertTrue(ep.engine.send("s", "x", 50, 500) is SendResult.Created)
        assertEquals(Reason.RESOURCES, (ep.engine.send("s", "x", 50, 501) as SendResult.Refused).reason)
        assertEquals(Reason.INVALID_ARGUMENT, (ep.engine.send("s", "x", 50, 111) as SendResult.Refused).reason)
        assertEquals(Reason.INVALID_ARGUMENT, (ep.engine.send("s", "x", 465, 500) as SendResult.Refused).reason, "C > B-36")
        assertEquals(Reason.INVALID_ARGUMENT, (ep.engine.send("s", "x", 1, 300) as SendResult.Refused).reason, "layout does not fit B")
    }

    @Test
    fun activeTransferAndContextLimits() {
        val ep = Endpoint(limits = base.copy(maxActiveTransfers = 2, maxActivePerContext = 1))
        ep.engine.receive("a", manifest(1, 10, 5, 200))
        ep.engine.receive("a", manifest(2, 10, 5, 200))
        ep.engine.receive("b", manifest(3, 10, 5, 200))
        val offers = ep.engine.pendingOffers()
        assertTrue(ep.accept(offers[0]) is AcceptResult.Accepted)
        val r = ep.accept(offers[1])
        assertEquals(Reason.RESOURCES, (r as AcceptResult.Refused).reason, "per-context limit")
        assertSame(offers[1], ep.engine.pendingOffer(offers[1].key), "refused offer stays eligible")
        assertTrue(ep.accept(offers[2]) is AcceptResult.Accepted)
        ep.storage.sources["x"] = ByteArray(10)
        assertEquals(Reason.RESOURCES, (ep.engine.send("c", "x", 5, 200) as SendResult.Refused).reason, "total limit")
        // finishing one frees a slot (cancel -> terminal, no longer active)
        ep.engine.cancel(offers[0].key)
        assertTrue(ep.accept(offers[1]) is AcceptResult.Accepted)
    }

    @Test
    fun retainedRecordLimitAndPurge() {
        val ep = Endpoint(limits = base.copy(maxRetainedRecords = 1))
        ep.storage.sources["x"] = ByteArray(10)
        val k = (ep.engine.send("c", "x", 5, 200) as SendResult.Created).key
        ep.engine.cancel(k)
        assertEquals(Reason.RESOURCES, (ep.engine.send("c", "x", 5, 200) as SendResult.Refused).reason)
        assertTrue(ep.engine.purge(k))
        assertTrue(ep.engine.send("c", "x", 5, 200) is SendResult.Created)
    }

    @Test
    fun receiveStorageAndMetadataBudgets() {
        val ep = Endpoint(limits = base.copy(maxReceiveStorageBytes = 30))
        ep.engine.receive("a", manifest(1, 20, 5, 300))
        ep.engine.receive("b", manifest(2, 10, 5, 300))
        ep.engine.receive("c", manifest(3, 11, 5, 300))
        val o = ep.engine.pendingOffers()
        assertTrue(ep.accept(o[0]) is AcceptResult.Accepted)
        assertEquals(Reason.RESOURCES, (ep.accept(o[2]) as AcceptResult.Refused).reason, "31 > 30")
        assertTrue(ep.accept(o[1]) is AcceptResult.Accepted, "exactly 30")
        // metadata: cost(N) = (112+4N) + (64+32N) + 3*ceil(N/8); N=4 -> 176+128+3 = 307
        val m4 = manifest(9, 20, 5, 300)
        val cost = 112 + 16 + 64 + 128 + 3
        val atLimit = Endpoint(limits = base.copy(maxMetadataBytes = cost.toLong()))
        atLimit.engine.receive("a", m4)
        assertTrue(atLimit.accept(atLimit.engine.pendingOffers().single()) is AcceptResult.Accepted)
        val below = Endpoint(limits = base.copy(maxMetadataBytes = cost - 1L))
        below.engine.receive("a", m4)
        assertEquals(Reason.RESOURCES, (below.accept(below.engine.pendingOffers().single()) as AcceptResult.Refused).reason)
        // a pending offer itself is budgeted by its manifest size
        val tiny = Endpoint(limits = base.copy(maxMetadataBytes = m4.size - 1L))
        assertEquals(Violation.ADMISSION, tiny.engine.receive("a", m4).violation)
    }

    /**
     * RESOURCE_LIMITS general-purpose baseline: both roles, one active transfer
     * each, every wire-valid shape with B ≤ 65536 and L ≤ 1 MiB (sampled,
     * including extremes, empty objects and recovery) under EngineLimits.BASELINE.
     */
    @Test
    fun baselineProfileShapes() {
        val rnd = Random(65536)
        val shapes = ArrayList<Triple<Long, Long, Long>>() // L, C, B
        shapes += Triple(0L, 1L, 112L)
        shapes += Triple(0L, 65500L, 65536L)
        shapes += Triple(1L shl 20, 65500L, 65536L).let { (l, c, b) -> Triple(minOf(l, Capacity.maxObjectLength(b, c)!!), c, b) }
        shapes += Triple(2046L, 1L, 65536L)
        shapes += Triple(80L, 80L, 116L)
        repeat(30) {
            val b = 112L + rnd.nextInt(65536 - 112 + 1)
            val c = 1L + rnd.nextInt((b - 36).toInt())
            val lcap = minOf(Capacity.maxObjectLength(b, c)!!, 1L shl 20)
            val l = if (lcap == 0L) 0L else (rnd.nextLong() and Long.MAX_VALUE) % (lcap + 1)
            shapes += Triple(l, c, b)
        }
        val sim = TransferSimTest()
        for ((i, s) in shapes.withIndex()) {
            val (l, c, b) = s
            assertTrue(Capacity.fits(l, c, b))
            val p = sim.pair(9000L + i, limits = EngineLimits.BASELINE)
            p.s.pullsPerTick = 8; p.net.deliveriesPerTick = 10
            val collide = i % 4 == 0 && l >= 5
            if (collide) {
                var first = true
                p.ab.mutator = { f, t ->
                    if (t == MessageType.DATA && first && f.size - 36 >= 5) {
                        first = false
                        val g = f.copyOf(); val bad = CrcForge.collide(f.copyOfRange(32, f.size - 4), Random(i.toLong()))
                        System.arraycopy(bad, 0, g, 32, bad.size); g
                    } else f
                }
            }
            val data = ByteArray(l.toInt()).also { rnd.nextBytes(it) }
            sim.transfer(p, data, c, b, maxTicks = 200_000)
        }
    }

    @Test
    fun boundedResponseToRepeatedOffersAndRequests() {
        val ep = Endpoint()
        val m = Fixtures.frame("manifest")
        repeat(10_000) { ep.engine.receive("ctx", m) }
        assertEquals(1, ep.engine.pendingOffers().size)
        assertNull(ep.engine.poll(), "offers never cause automatic replies")
        val k = (ep.accept(ep.engine.pendingOffers().single(), requestMissing = true) as AcceptResult.Accepted).key
        repeat(10_000) { ep.engine.receive("ctx", m); ep.engine.retry(k) }
        var frames = 0
        while (ep.engine.poll() != null) frames++
        assertEquals(1, frames, "retries coalesce into one pending request")
    }
}
