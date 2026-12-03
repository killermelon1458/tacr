package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.Fixtures
import tacr.core.ChunkBitmap
import tacr.sim.*

/** Directed scheduling, retry, cap and close-session checks (TEST_REQUIREMENTS §3, §4, §6). */
class SchedulingTest {
    private fun f(n: String) = Fixtures.frame(n)
    private fun bits(b: ChunkBitmap) = (0 until b.size).filter { b[it] }

    /**
     * Re-raise MANIFEST and RECOVERY_MANIFEST before every pull while DATA is
     * continuously pending: every ready class is handed off within the
     * documented bound (3 pulls for one transfer) and DATA still progresses.
     */
    @Test
    fun controlClassesNotStarvedBySustainedData() {
        val ep = Endpoint()
        val k = ep.setupSender("wide_manifest")
        ep.engine.poll()
        val n = ep.engine.manifest(k)!!.chunkCount
        val all = ChunkBitmap(n).also { it.setAll() }
        // obtain the recovery list once so it is ready to be re-sent
        ep.engine.receive("ctx", Wire.encodeEmpty(MessageType.REQUEST_RECOVERY, k.transferId))
        ep.drainWork()
        val types = ArrayList<MessageType>()
        repeat(300) {
            ep.engine.receive("ctx", Wire.encodeRequestData(k.transferId, all))
            ep.engine.receive("ctx", Wire.encodeEmpty(MessageType.REQUEST_MANIFEST, k.transferId))
            ep.engine.receive("ctx", Wire.encodeEmpty(MessageType.REQUEST_RECOVERY, k.transferId))
            types += ep.engine.poll()!!.type
        }
        for (w in 0 until 100) {
            assertEquals(
                setOf(MessageType.MANIFEST, MessageType.RECOVERY_MANIFEST, MessageType.DATA),
                types.subList(3 * w, 3 * w + 3).toSet(), "window $w",
            )
        }
        assertEquals(100, types.count { it == MessageType.DATA })
    }

    /** Every continuously pending DATA index is served within N pulls of DATA (cursor rotation). */
    @Test
    fun dataIndexesRotate() {
        val ep = Endpoint()
        val k = ep.setupSender("wide_manifest")
        ep.engine.poll()
        val n = ep.engine.manifest(k)!!.chunkCount
        val all = ChunkBitmap(n).also { it.setAll() }
        val seen = ArrayList<Int>()
        repeat(3 * n) {
            ep.engine.receive("ctx", Wire.encodeRequestData(k.transferId, all))
            val o = ep.engine.poll()!!
            seen += Wire.u32(o.frame, 28).toInt()
        }
        for (w in 0 until 3) assertEquals((0 until n).toSet(), seen.subList(w * n, w * n + n).toSet())
    }

    @Test
    fun senderRetryOnlyReoffersAndReceiverRetrySelectsHoles() {
        val s = Endpoint()
        val sk = s.setupSender("manifest")
        assertArrayEquals(f("manifest"), s.engine.poll()!!.frame)
        assertNull(s.engine.poll())
        assertTrue(s.engine.retry(sk))
        assertArrayEquals(f("manifest"), s.engine.poll()!!.frame)
        assertNull(s.engine.poll(), "sender retry never emits DATA without a request")

        val r = Endpoint()
        val rk = r.setupReceiver("manifest", Phase.RECEIVING, listOf(1))
        assertNull(r.engine.poll(), "no automatic request")
        assertTrue(r.engine.retry(rk))
        val req = r.engine.poll()!!
        assertEquals(MessageType.REQUEST_DATA, req.type)
        assertEquals(listOf(0, 2), bits(Wire.checkRequest(Wire.decodeOrThrow(req.frame, Wire.MAX_WIRE_FRAME), 3)))
        // custom subset remains application-controlled; validated indexes are dropped from it
        assertTrue(r.engine.request(rk, listOf(1, 2)))
        assertEquals(listOf(2), bits(Wire.checkRequest(Wire.decodeOrThrow(r.engine.poll()!!.frame, Wire.MAX_WIRE_FRAME), 3)))
        assertTrue(r.engine.request(rk, listOf(1)))
        assertNull(r.engine.poll(), "an all-validated selection sends nothing (no all-zero request)")
    }

    /** Interrupted hashing: two sender preparations and a receiver verify interleave in 1-byte steps. */
    @Test
    fun interleavedSingleByteWorkSteps() {
        val ep = Endpoint()
        val data = ByteArray(5000) { (it * 31).toByte() }
        ep.storage.sources["a"] = data
        ep.storage.sources["b"] = data.reversedArray()
        val ka = (ep.engine.send("x", "a", 333, 1000) as SendResult.Created).key
        val kb = (ep.engine.send("y", "b", 777, 1000) as SendResult.Created).key
        val rk = ep.setupReceiver("manifest", Phase.RECEIVING)
        for (n in listOf("data_0", "data_1", "data_2")) ep.engine.receive("ctx", f(n))
        var steps = 0
        while (ep.engine.hasWork()) {
            assertTrue(ep.engine.work(1).bytesProcessed <= 1)
            steps++
        }
        assertTrue(steps >= 10_000)
        assertEquals(Phase.OFFERED, ep.engine.status(ka)!!.phase)
        assertEquals(Phase.OFFERED, ep.engine.status(kb)!!.phase)
        assertEquals(Phase.VERIFIED, ep.engine.status(rk)!!.phase)
        val other = Endpoint()
        other.storage.sources["a"] = data
        val kc = (other.engine.send("x", "a", 333, 1000) as SendResult.Created).key
        other.drainWork()
        // same content and geometry under a different ID: CRC list and digest must match the uninterrupted run
        val ma = ep.engine.manifest(ka)!!
        val mc = other.engine.manifest(kc)!!
        assertArrayEquals(mc.wholeSha256(), ma.wholeSha256())
        for (i in 0 until ma.chunkCount) assertEquals(mc.crc(i), ma.crc(i))
    }

    /** Local frame cap between the largest possible frame and B, at B, and below both (admission and restore). */
    @Test
    fun hardCapRelativeToBudgetAndActualFrames() {
        val m = Endpoint.fixtureManifest("manifest")
        val b = m.budget
        val largest = maxOf(m.frameSize.toLong(), Capacity.recoveryFrameSize(m.chunkCount.toLong()), 36L + m.chunkSize)
        assertTrue(largest < b)
        for ((cap, admitted) in listOf(b to true, (largest + b) / 2 to false, largest - 1 to false)) {
            val ep = Endpoint(limits = FIXTURE_LIMITS.copy(maxFrameBytes = cap))
            val v = ep.engine.receive("ctx", f("manifest")).violation
            // RESOURCE_LIMITS: new offers need cap >= declared B even if every frame would fit
            if (admitted) {
                assertNull(v)
                assertTrue(ep.accept(ep.engine.pendingOffers().single()) is AcceptResult.Accepted)
            } else {
                assertEquals(if (cap >= m.frameSize) Violation.ADMISSION else Violation.FRAME_SIZE, v, "cap=$cap")
                assertTrue(ep.engine.pendingOffers().isEmpty())
            }
            // an accepted receiver classifies a known-key MANIFEST by the actual frame cap only,
            // also while paused for resources (runtime reduction behaves like restore)
            val known = Endpoint()
            val kk = known.setupReceiver("manifest", Phase.RECEIVING)
            val ev = known.engine.updateLimits(FIXTURE_LIMITS.copy(maxFrameBytes = cap))
            assertEquals(if (admitted) 0 else 1, ev.filterIsInstance<TacrEvent.Paused>().size, "runtime cap=$cap")
            assertEquals(if (admitted) null else PauseCause.RESOURCES, known.engine.status(kk)!!.paused)
            if (!admitted) assertEquals(Violation.UNAVAILABLE, known.engine.receive("ctx", f("data_0")).violation, "no DATA while paused")
            val conflict = f("same_object_other_budget")
            val cv = known.engine.receive("ctx", f("manifest")).violation
            if (cap >= m.frameSize) {
                assertNull(cv, "identical duplicate at cap=$cap")
                assertEquals(Phase.RECEIVING, known.engine.status(kk)!!.phase)
                if (conflict.size <= cap) {
                    assertNull(known.engine.receive("ctx", conflict).violation)
                    assertEquals(Reason.MANIFEST_CONFLICT, known.engine.status(kk)!!.reason, "conflict classified at cap=$cap")
                }
            } else {
                assertEquals(Violation.FRAME_SIZE, cv)
                assertEquals(Phase.RECEIVING, known.engine.status(kk)!!.phase)
            }
            // restore of an accepted record under a reduced cap pauses; it is never resized
            val e2 = Endpoint()
            val k = e2.setupReceiver("manifest", Phase.RECEIVING)
            e2.restart(FIXTURE_LIMITS.copy(maxFrameBytes = cap))
            assertEquals(if (admitted) null else PauseCause.RESOURCES, e2.engine.status(k)!!.paused, "restore cap=$cap")
            assertEquals(b, e2.engine.status(k)!!.budget)
            if (!admitted && f("same_object_other_budget").size <= cap) {
                assertNull(e2.engine.receive("ctx", f("manifest")).violation, "identical while paused for resources")
                assertNull(e2.engine.receive("ctx", f("same_object_other_budget")).violation)
                assertEquals(Reason.MANIFEST_CONFLICT, e2.engine.status(k)!!.reason, "restored, paused receiver still classifies")
            }
        }
    }

    @Test
    fun failedFinalBarrierKeepsSessionUnclean() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING, listOf(0))
        ep.storage.failSyncs = 1
        ep.engine.close()
        ep.restart()
        assertFalse(ep.engine.previousSessionClean)
        assertTrue(ep.engine.status(k)!!.restoring)
        ep.drainRestore()
        ep.reopenClean()
        assertTrue(ep.engine.previousSessionClean)
    }
}

class FileStoreSessionTest {
    @org.junit.jupiter.api.Test
    fun missingOrDamagedMarkerWithRecordsIsUnclean() {
        val dir = java.nio.file.Files.createTempDirectory("tacr-session").toFile()
        try {
            val st = tacr.store.FileStateStore(dir)
            org.junit.jupiter.api.Assertions.assertTrue(st.beginSession(), "fresh empty store")
            st.write("k00-x", "s", byteArrayOf(1))
            st.endSession()
            java.io.File(dir, "SESSION").delete()
            org.junit.jupiter.api.Assertions.assertFalse(tacr.store.FileStateStore(dir).beginSession())
            java.io.File(dir, "SESSION").writeText("cle")
            org.junit.jupiter.api.Assertions.assertFalse(tacr.store.FileStateStore(dir).beginSession())
        } finally {
            dir.deleteRecursively()
        }
    }
}
