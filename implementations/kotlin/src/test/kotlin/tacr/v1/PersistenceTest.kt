package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.core.Crc32c
import tacr.core.Sha256
import tacr.sim.*
import tacr.store.FileStateStore
import tacr.store.MemoryStateStore
import tacr.store.DirectoryStorage
import java.io.File
import java.nio.file.Files
import java.util.Random

/**
 * Simulated process termination at every durable boundary (fault-hook
 * invocation) on the sender, the receiver and both, followed by restore and
 * completion. These are process-restart simulations with an explicit
 * write-buffer model; they do not establish physical power-loss durability.
 */
class PersistenceTest {
    private class Run(seed: Long, val withCollision: Boolean, val torn: Boolean) {
        val net = Network(seed)
        val s = net.node("S", Endpoint(context = "toR"))
        val r = net.node("R", Endpoint(context = "fromS"))
        val links = net.connect(s, "toR", r, "fromS", Faults(loss = 0.05, reorder = 0.1), Faults(loss = 0.05, dup = 0.1))
        val data = ByteArray(2300).also { Random(seed).nextBytes(it) }
        val tornRnd = Random(seed + 1)
        lateinit var sk: TransferKey
        val rk get() = TransferKey("fromS", sk.transferId)
        val restarts = ArrayList<String>()

        init {
            s.retryInterval = 6; r.retryInterval = 6
            if (withCollision) {
                var first = true
                links.first.mutator = { f, t ->
                    if (t == MessageType.DATA && Wire.u32(f, 28) == 3L && first) {
                        first = false
                        val g = f.copyOf()
                        val bad = CrcForge.collide(f.copyOfRange(32, f.size - 4), Random(3))
                        System.arraycopy(bad, 0, g, 32, bad.size); g
                    } else f
                }
            }
        }

        /** The application's own send call may be interrupted; it then inspects restored state and resends if absent. */
        fun start() {
            s.ep.storage.sources["obj"] = data
            var key: TransferKey? = null
            while (key == null) {
                try {
                    key = (s.engine.send("toR", "obj", 230, 1000) as SendResult.Created).key
                } catch (c: SimulatedCrash) {
                    restarts += "S(send)"
                    s.ep.storage.crash()
                    s.ep.restart()
                    key = s.engine.transfers().singleOrNull()
                }
            }
            sk = key
            r.expectedOutputs[rk] = data
        }

        fun done() = s.engine.status(sk)?.phase == Phase.SENT_COMPLETE && r.engine.status(rk)?.phase == Phase.CONFIRMED

        /** Runs to completion, restarting crashed nodes after a short downtime and checking durable invariants at each crash. */
        fun complete(maxTicks: Int = 60000): Boolean {
            while (net.tick < maxTicks) {
                if (done()) return true
                for (n in listOf(s, r)) if (n.ep.crashed) {
                    checkDurableInvariants(n)
                    restarts += n.name
                    n.ep.storage.crash(if (torn) tornRnd else null)
                    if (torn) damageNeighbour(n)
                    n.ep.restart()
                    n.verifiedSeen.clear()
                }
                net.step()
            }
            return done()
        }

        /** A torn write may also damage a neighbouring validated chunk (unknown to the adapter). */
        fun damageNeighbour(n: Node) {
            // only an active (unsealed) destination can be hit by an interrupted engine write
            val active = n.ep.store.keys().mapNotNull { StateRecord.decode(n.ep.store.read(it, "s") ?: return@mapNotNull null) }
                .firstOrNull { it.role == Role.RECEIVER && it.phase.isActive } ?: return
            val disk = n.ep.storage.disks[active.storageRef] ?: return
            if (disk.length == 0) return
            val pos = tornRnd.nextInt(disk.length)
            disk.durable[pos] = (disk.durable[pos].toInt() xor 0x80).toByte()
        }

        /** Directly after a crash, from durable state only. */
        fun checkDurableInvariants(n: Node) {
            val store = n.ep.store
            for (k in store.keys()) {
                val rec = StateRecord.decode(store.read(k, "s") ?: continue) ?: fail("malformed record after crash")
                if (rec.role == Role.RECEIVER && rec.validated != null && !torn) {
                    val m = Manifest.fromRetained(store.read(k, "m")!!)!!
                    val durable = n.ep.storage.durable(rec.storageRef)
                    var i = rec.validated.nextSet(0)
                    while (i >= 0) {
                        val off = m.layout.offsetLong(i).toInt(); val len = m.layout.chunkLengthInt(i)
                        assertEquals(m.crc(i), Crc32c.of(durable, off, len), "validated bit $i without durable bytes")
                        i = rec.validated.nextSet(i + 1)
                    }
                }
                if (rec.role == Role.RECEIVER && rec.phase.isVerified && !torn) {
                    assertArrayEquals(Sha256.of(data), Sha256.of(n.ep.storage.durable(rec.storageRef)), "VERIFIED implies durable exact object")
                }
                if (rec.role == Role.SENDER) assertTrue(rec.phase.isActive || rec.phase == Phase.SENT_COMPLETE || rec.phase == Phase.FAILED || rec.phase == Phase.ABANDONED)
            }
            // success is only ever reported after the VERIFIED commit
            for (k in n.verifiedSeen) {
                val rec = StateRecord.decode(store.read(Keys.storeKey(k), "s")!!)!!
                assertTrue(rec.phase.isVerified, "output reported before durable VERIFIED")
            }
        }
    }

    private fun hookCount(withCollision: Boolean): Pair<Int, Int> {
        val run = Run(1, withCollision, false)
        run.start()
        assertTrue(run.complete())
        return run.s.ep.hookCount to run.r.ep.hookCount
    }

    private fun enumerate(withCollision: Boolean, torn: Boolean) {
        val (sCount, rCount) = hookCount(withCollision)
        assertTrue(sCount > 5 && rCount > 10, "hooks: $sCount $rCount")
        val failures = ArrayList<String>()
        var runs = 0
        var crashedRuns = 0
        // receiver only, sender only, both
        for (side in listOf("R", "S", "RS")) {
            val max = if (side == "S") sCount else rCount
            for (k in 1..max) {
                val run = Run(1, withCollision, torn)
                if ('S' in side) run.s.ep.crashAtCount = if (side == "RS") minOf(k, sCount) else k
                if ('R' in side) run.r.ep.crashAtCount = k
                run.start()
                val ok = try { run.complete() } catch (e: AssertionError) { failures += "$side#$k: ${e.message}"; continue }
                runs++
                if (run.restarts.isNotEmpty()) crashedRuns++
                if (side == "RS" && k <= sCount) assertEquals(2, run.restarts.size, "both sides crashed in RS#$k: ${run.restarts}")
                if (!ok) failures += "$side#$k: no completion S=${run.s.engine.status(run.sk)?.phase} R=${run.r.engine.status(run.rk)?.phase} log=${run.s.ep.hookLog + run.r.ep.hookLog}"
                else assertArrayEquals(run.data, Node.readAll(run.r.engine.openVerifiedOutput(run.rk)))
            }
        }
        assertTrue(failures.isEmpty(), failures.joinToString("\n"))
        println("crash enumeration collision=$withCollision torn=$torn: sender hooks=$sCount receiver hooks=$rCount runs=$runs crashed=$crashedRuns")
        assertEquals(runs, crashedRuns, "every run must actually crash")
    }

    @Test fun crashAtEveryBoundaryNormal() = enumerate(withCollision = false, torn = false)
    @Test fun crashAtEveryBoundaryWithRecovery() = enumerate(withCollision = true, torn = false)
    @Test fun crashAtEveryBoundaryTornWrites() = enumerate(withCollision = true, torn = true)

    // --------------------------------------------------------- file adapters

    @Test
    fun fileBackedTransferWithCleanAndUncleanRestarts() {
        val dir = Files.createTempDirectory("tacr-persist").toFile()
        try {
            val srcDir = File(dir, "src").also { it.mkdirs() }
            val data = ByteArray(200_000).also { Random(5).nextBytes(it) }
            File(srcDir, "obj.bin").writeBytes(data)
            fun sender(clean: Boolean = true) = TacrEngine.open(FileStateStore(File(dir, "s-state")), DirectoryStorage(srcDir, File(dir, "s-out")), FIXTURE_LIMITS)
            fun receiver() = TacrEngine.open(FileStateStore(File(dir, "r-state")), DirectoryStorage(File(dir, "r-in"), File(dir, "r-out")), FIXTURE_LIMITS)
            var s = sender()
            var r = receiver()
            val sk = (s.send("peer", "obj.bin", 4000, 8000) as SendResult.Created).key
            val rk = TransferKey("peer", sk.transferId)
            var tick = 0
            var restarts = 0
            while (!(s.status(sk)?.phase == Phase.SENT_COMPLETE && r.status(rk)?.phase == Phase.CONFIRMED)) {
                check(tick++ < 20000)
                s.work(); r.work()
                for (k in 0 until 3) {
                    s.poll()?.let { o -> r.receive("peer", o.frame).events.filterIsInstance<TacrEvent.OfferReceived>().forEach { e -> r.accept(e.offer, "out.bin") } }
                    r.poll()?.let { o -> s.receive("peer", o.frame) }
                }
                if (tick % 10 == 0) { s.transfers().forEach { s.retry(it) }; r.transfers().forEach { r.retry(it) } }
                if (tick % 4 == 0 && restarts < 8) {
                    restarts++
                    if (restarts % 2 == 0) { s.close(); r.close() } // clean
                    s = sender(); r = receiver()                      // unclean when not closed
                }
            }
            assertArrayEquals(data, File(dir, "r-out/out.bin").readBytes())
            assertArrayEquals(data, Node.readAll(r.openVerifiedOutput(rk)))
            assertTrue(restarts >= 4)
            s.close(); r.close()
            // terminal records survive restart; duplicate COMPLETE after sender restart gets an ACK from retained M,B
            s = sender(); r = receiver()
            assertEquals(Phase.SENT_COMPLETE, s.status(sk)!!.phase)
            assertEquals(Phase.CONFIRMED, r.status(rk)!!.phase)
            File(srcDir, "obj.bin").delete()
            val complete = Wire.encodeCompletion(MessageType.COMPLETE, sk.transferId, r.manifestTag(rk)!!)
            assertNull(s.receive("peer", complete).violation)
            assertEquals(MessageType.COMPLETE_ACK, s.poll()!!.type)
            assertTrue(s.purge(sk) && r.purge(rk))
            assertTrue(s.transfers().isEmpty() && r.transfers().isEmpty())
            s.close(); r.close()
            assertEquals(0, File(dir, "s-state").listFiles()!!.count { it.isDirectory })
        } finally {
            dir.deleteRecursively()
        }
    }

    // --------------------------------------------------------- storage faults

    @Test
    fun writeAndBarrierFailuresPauseAndResumeWithRevalidation() {
        for (mode in listOf("write", "sync")) {
            val ep = Endpoint()
            val k = ep.setupReceiver("manifest", Phase.RECEIVING)
            assertNull(ep.engine.receive("ctx", tacr.Fixtures.frame("data_0")).violation)
            if (mode == "write") ep.storage.failWrites = 1 else ep.storage.failSyncs = 1
            assertNull(ep.engine.receive("ctx", tacr.Fixtures.frame("data_1")).violation)
            val st = ep.engine.status(k)!!
            assertEquals(PauseCause.IO, st.paused, mode)
            assertEquals(listOf(0), ep.engine.validated(k).toList(), "failed barrier cannot publish V")
            assertEquals(Violation.UNAVAILABLE, ep.engine.receive("ctx", tacr.Fixtures.frame("data_2")).violation)
            assertNull(ep.engine.poll())
            assertTrue(ep.engine.resume(k))
            assertTrue(ep.engine.status(k)!!.restoring, "uncertain bytes are revalidated before reuse")
            ep.drainWork()
            assertEquals(listOf(1, 2), ep.engine.missing(k).toList())
            for (n in listOf("data_1", "data_2")) assertNull(ep.engine.receive("ctx", tacr.Fixtures.frame(n)).violation)
            ep.drainWork()
            assertEquals(Phase.VERIFIED, ep.engine.status(k)!!.phase)
        }
    }

    @Test
    fun fatalWriteFailsAndStorageFullRefusesAcceptance() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING)
        ep.storage.fatalWrites = 1
        ep.engine.receive("ctx", tacr.Fixtures.frame("data_0"))
        assertEquals(Phase.FAILED, ep.engine.status(k)!!.phase)
        assertEquals(Reason.FATAL_IO, ep.engine.status(k)!!.reason)
        assertTrue(ep.engine.status(k)!!.releaseEligible)
        // transient reservation failure leaves the handle eligible for a later explicit retry
        val ep2 = Endpoint(storage = object : SimStorage() {
            var fail = true
            override fun createDestination(ref: String, length: Long): tacr.core.ByteDestination {
                if (fail) { fail = false; throw java.io.IOException("storage full") }
                return super.createDestination(ref, length)
            }
        })
        ep2.engine.receive("ctx", tacr.Fixtures.frame("manifest"))
        val offer = ep2.engine.pendingOffers().single()
        assertEquals(Reason.IO, (ep2.accept(offer) as AcceptResult.Refused).reason)
        assertSame(offer, ep2.engine.pendingOffer(offer.key))
        assertTrue(ep2.accept(offer) is AcceptResult.Accepted)
    }

    @Test
    fun malformedRecordsFailClosedAndMissingDestinationFails() {
        val store = MemoryStateStore()
        val ep = Endpoint(store = store)
        val k = ep.setupReceiver("manifest", Phase.RECEIVING, listOf(1))
        val k2 = ep.setupReceiver("wide_manifest", Phase.RECEIVING)
        val sk = Keys.storeKey(k)
        val good = store.read(sk, "s")!!
        // flip one bit in the state record
        store.poke(sk, "s", good.copyOf().also { it[10] = (it[10].toInt() xor 1).toByte() })
        ep.restart()
        assertNull(ep.engine.status(k))
        assertTrue(ep.engine.quarantined().containsKey(sk))
        assertEquals(Violation.UNAVAILABLE, ep.engine.receive("ctx", tacr.Fixtures.frame("manifest")).violation, "fail closed: no new offer over a quarantined key")
        // other records are unaffected
        assertEquals(Phase.RECEIVING, ep.engine.status(k2)!!.phase)
        // manifest blob tampering is detected by its binding
        store.poke(sk, "s", good)
        store.poke(sk, "m", tacr.Fixtures.frame("same_object_other_budget"))
        ep.restart()
        assertTrue(ep.engine.quarantined()[sk]!!.contains("binding"))
        assertTrue(ep.engine.purge(k))
        assertTrue(ep.engine.quarantined().isEmpty())
        // missing destination on restore -> fatal
        ep.storage.disks.remove(ep.destRef(k2))
        ep.restart()
        assertEquals(Phase.FAILED, ep.engine.status(k2)!!.phase)
        assertEquals(Reason.FATAL_IO, ep.engine.status(k2)!!.reason)
        // truncated / garbage records
        for (garbage in listOf(ByteArray(0), ByteArray(3), ByteArray(100) { 0x54 }, good.copyOf(good.size - 1))) {
            store.poke(sk, "s", garbage)
            ep.restart()
            assertTrue(ep.engine.quarantined().containsKey(sk))
        }
    }

    @Test
    fun sourceChangeShortReadAndUnavailableSource() {
        // shortened source while offered -> SOURCE_CHANGED at DATA handoff
        val ep = Endpoint()
        val k = ep.setupSender("manifest")
        ep.engine.poll()
        ep.storage.sources["src"] = ep.storage.sources["src"]!!.copyOf(10)
        ep.engine.receive("ctx", tacr.Fixtures.frame("request_2"))
        assertNull(ep.engine.poll())
        assertEquals(Reason.SOURCE_CHANGED, ep.engine.status(k)!!.reason)
        // changed bytes with a different CRC -> SOURCE_CHANGED, no DATA handed off
        val ep2 = Endpoint()
        val k2 = ep2.setupSender("manifest")
        ep2.engine.poll()
        ep2.storage.sources["src"]!![1] = 0
        ep2.engine.receive("ctx", tacr.Fixtures.frame("request_0"))
        assertNull(ep2.engine.poll())
        assertEquals(Reason.SOURCE_CHANGED, ep2.engine.status(k2)!!.reason)
        // source unavailable at restart -> paused; restored under the original binding -> resumes
        val ep3 = Endpoint()
        val k3 = ep3.setupSender("manifest")
        val saved = ep3.storage.sources.remove("src")!!
        ep3.restart()
        assertEquals(PauseCause.IO, ep3.engine.status(k3)!!.paused)
        assertFalse(ep3.engine.resume(k3))
        ep3.storage.sources["src"] = saved
        assertTrue(ep3.engine.resume(k3))
        ep3.engine.retry(k3)
        assertArrayEquals(tacr.Fixtures.frame("manifest"), ep3.engine.poll()!!.frame)
        // source replaced by a different length while down -> SOURCE_CHANGED on restore
        ep3.storage.sources["src"] = saved.copyOf(saved.size + 1)
        ep3.restart()
        assertEquals(Reason.SOURCE_CHANGED, ep3.engine.status(k3)!!.reason)
        // retryable source read error at handoff pauses; resume re-arms pending work
        val ep4 = Endpoint()
        val k4 = ep4.setupSender("manifest")
        ep4.engine.poll()
        ep4.engine.receive("ctx", tacr.Fixtures.frame("request_all"))
        ep4.storage.failSourceReads = 1
        assertNull(ep4.engine.poll())
        assertEquals(PauseCause.IO, ep4.engine.status(k4)!!.paused)
        assertTrue(ep4.engine.resume(k4))
        assertEquals(listOf(0, 1, 2), ep4.engine.pendingData(k4).toList())
    }

    @Test
    fun verifiedOutputIsSealedAgainstEngineWrites() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING)
        for (n in listOf("data_0", "data_1", "data_2")) ep.engine.receive("ctx", tacr.Fixtures.frame(n))
        ep.drainWork()
        assertEquals(Phase.VERIFIED, ep.engine.status(k)!!.phase)
        ep.storage.beforeWrite = { _, _, _, _ -> fail("engine wrote to sealed output") }
        for (n in listOf("data_0", "collision_data_0", "manifest", "recovery_manifest")) ep.engine.receive("ctx", tacr.Fixtures.frame(n))
        ep.restart()
        for (n in listOf("data_0", "manifest")) ep.engine.receive("ctx", tacr.Fixtures.frame(n))
        assertEquals(Phase.VERIFIED, ep.engine.status(k)!!.phase)
        // ownership: the engine never deletes application-owned output, even after purge
        ep.engine.expire(k)
        assertTrue(ep.engine.purge(k))
        assertTrue(ep.storage.disks.containsKey(ep.destRef(k)))
    }

    @Test
    fun cleanShutdownSkipsRevalidationAndUncleanDoesNot() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING, listOf(0, 2))
        ep.reopenClean()
        assertTrue(ep.engine.previousSessionClean)
        assertFalse(ep.engine.status(k)!!.restoring)
        ep.restart()
        assertFalse(ep.engine.previousSessionClean)
        assertTrue(ep.engine.status(k)!!.restoring)
        assertEquals(0, ep.engine.missing(k).size, "no progress reporting while restoring")
        assertEquals(Violation.UNAVAILABLE, ep.engine.receive("ctx", tacr.Fixtures.frame("data_1")).violation, "D2R-11: input dropped while restoring")
        ep.drainRestore()
        assertEquals(listOf(1), ep.engine.missing(k).toList())
    }

    @Test
    fun pausedForResourcesStillRevalidatesOnResume() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING, listOf(0, 2))
        ep.storage.durable(ep.destRef(k))[0] = 0x7F
        ep.restart(FIXTURE_LIMITS.copy(maxFrameBytes = 150))
        assertEquals(PauseCause.RESOURCES, ep.engine.status(k)!!.paused)
        assertEquals(192, ep.engine.status(k)!!.budget)
        assertFalse(ep.engine.resume(k))
        ep.engine.updateLimits(FIXTURE_LIMITS)
        assertTrue(ep.engine.resume(k))
        ep.drainRestore()
        assertEquals(listOf(0, 1), ep.engine.missing(k).toList())
    }

    /** M6 regression (cross-language collision-restart case): retry during restore is deferred, not refused. */
    @Test
    fun retryDuringRestoreIsAppliedAfterRevalidation() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING, listOf(0, 2))
        ep.storage.durable(ep.destRef(k))[0] = 0x7F // chunk 0 damaged below the engine
        ep.restart()
        assertTrue(ep.engine.status(k)!!.restoring)
        assertTrue(ep.engine.retry(k), "retry accepted while restoring")
        assertNull(ep.engine.poll("ctx"), "nothing is emitted before revalidation completes")
        ep.drainRestore()
        val out = ep.engine.poll("ctx")
        assertNotNull(out)
        assertEquals(MessageType.REQUEST_DATA, out!!.type)
        assertEquals(listOf(0, 1), ep.engine.missing(k).toList(), "selection reflects the revalidated V")
        assertThrows(IllegalArgumentException::class.java) { ep.engine.retry(k, listOf(99)) }
    }

    /** M6-K-IMPL-01 (Codex review): oversized local metadata is refused before allocation. */
    @Test
    fun oversizedStateBlobAndMarkerAreBoundedOnRestore() {
        val dir = Files.createTempDirectory("tacr-oversize").toFile()
        try {
            val stateDir = File(dir, "state")
            val good = TransferKey("ctx", TransferId(ByteArray(16) { 1 }))
            val bad = TransferKey("ctx", TransferId(ByteArray(16) { 2 }))
            run {
                // One legitimate retained record, then a clean close.
                val src = File(dir, "src").apply { mkdirs() }
                File(src, "a.bin").writeBytes(ByteArray(1000) { it.toByte() })
                val e = TacrEngine.open(FileStateStore(stateDir), DirectoryStorage(src, File(dir, "dst")))
                assertTrue(e.send("ctx", "a.bin", 100, 4096, good.transferId) is SendResult.Created)
                while (e.work().moreWork) {}
                e.close()
            }
            // A 4 GiB sparse state blob under a well-formed key, and a 4 GiB sparse marker.
            val badDir = File(stateDir, Keys.storeKey(bad)).apply { mkdirs() }
            java.io.RandomAccessFile(File(badDir, "s"), "rw").use { it.setLength(4L shl 30) }
            java.io.RandomAccessFile(File(stateDir, "SESSION"), "rw").use { it.setLength(4L shl 30) }
            val store = FileStateStore(stateDir)
            assertThrows(tacr.store.BlobTooLargeException::class.java) { store.read(Keys.storeKey(bad), "s", 1 shl 20) }
            val e = TacrEngine.open(store, DirectoryStorage(File(dir, "src"), File(dir, "dst")))
            assertFalse(e.previousSessionClean, "oversized marker counts as unclean")
            assertTrue(e.quarantined().containsKey(Keys.storeKey(bad)), "oversized record fails closed")
            assertEquals(Phase.OFFERED, e.status(good)!!.phase, "legitimate record still restores")
            e.close()
        } finally {
            dir.deleteRecursively()
        }
    }

    /** M6: restore invalidation (and its backward phase) is not progress (STATE_MACHINE section 4). */
    @Test
    fun restoreInvalidationIsNotProgress() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.VERIFY_NORMAL, listOf(0, 1, 2))
        ep.storage.durable(ep.destRef(k))[0] = 0x7F
        ep.restart()
        val seq = ep.engine.status(k)!!.progressSequence
        ep.drainRestore()
        val st = ep.engine.status(k)!!
        assertEquals(Phase.RECEIVING, st.phase, "damaged chunk cleared, phase moved back")
        assertEquals(listOf(0), ep.engine.missing(k).toList())
        assertEquals(seq, st.progressSequence, "clear is not forward progress")
    }

    /**
     * M6 (Codex, follow-up to M6-K-IMPL-01): restore under decreased quotas pauses for
     * resources and preserves the record (RESOURCE_LIMITS). It never quarantines a valid one.
     */
    @Test
    fun restoreUnderSmallerChunkLimitPausesInsteadOfQuarantine() {
        val dir = Files.createTempDirectory("tacr-quota").toFile()
        try {
            val src = File(dir, "src").apply { mkdirs() }
            File(src, "a.bin").writeBytes(ByteArray(32_000) { (it * 7).toByte() })
            val budget = 64L + 32 * 32_000 // recovery list fits exactly: B = 1,024,064
            val tx = TacrEngine.open(MemoryStateStore(), DirectoryStorage(src))
            val key = (tx.send("ctx", "a.bin", 1, budget) as SendResult.Created).key
            while (tx.work().moreWork) {}
            val manifest = tx.poll("ctx")!!.frame
            val rxState = File(dir, "rx")
            val rxStorage = { DirectoryStorage(src, File(dir, "dst")) }
            run {
                val rx = TacrEngine.open(FileStateStore(rxState), rxStorage())
                val offer = (rx.receive("ctx", manifest).events.single() as TacrEvent.OfferReceived).offer
                assertTrue(rx.accept(offer, "out.bin") is AcceptResult.Accepted)
                rx.close()
            }
            val small = EngineLimits(maxChunks = 1)
            val rx = TacrEngine.open(FileStateStore(rxState), rxStorage(), small)
            assertTrue(rx.quarantined().isEmpty(), "valid record must not be quarantined: ${rx.quarantined()}")
            val st = rx.status(key)!!
            assertEquals(PauseCause.RESOURCES, st.paused)
            assertEquals(Phase.RECEIVING, st.phase)
            assertEquals(32_000, st.chunkCount, "geometry unchanged")
            assertFalse(rx.resume(key), "still exceeds limits")
            rx.updateLimits(EngineLimits())
            assertTrue(rx.resume(key))
            assertEquals(32_000, rx.missing(key).size)
            rx.close()
            // Lowering limits at runtime pauses too (same rule as restore).
            val rx2 = TacrEngine.open(FileStateStore(rxState), rxStorage())
            assertNull(rx2.status(key)!!.paused)
            rx2.updateLimits(small)
            assertEquals(PauseCause.RESOURCES, rx2.status(key)!!.paused)
            rx2.close()
        } finally {
            dir.deleteRecursively()
        }
    }

    /** M6 (Codex): CRC-valid local metadata with impossible geometry is quarantined; open never aborts. */
    @Test
    fun malformedPersistedGeometryIsQuarantined() {
        val dir = Files.createTempDirectory("tacr-geom").toFile()
        try {
            val src = File(dir, "src").apply { mkdirs() }
            File(src, "a.bin").writeBytes(ByteArray(3000) { it.toByte() })
            val tx = TacrEngine.open(MemoryStateStore(), DirectoryStorage(src))
            val keys = (1..2).map { (tx.send("ctx", "a.bin", 100, 4096) as SendResult.Created).key }
            while (tx.work().moreWork) {}
            val frames = keys.map { tx.poll("ctx")!!.frame }
            val state = File(dir, "rx")
            run {
                val rx = TacrEngine.open(FileStateStore(state), DirectoryStorage(src, File(dir, "dst")))
                for ((n, f) in frames.withIndex()) {
                    val offer = (rx.receive("ctx", f).events.single() as TacrEvent.OfferReceived).offer
                    assertTrue(rx.accept(offer, "out$n.bin") is AcceptResult.Accepted)
                }
                rx.close()
            }
            val bad = keys[0]
            val store = FileStateStore(state)
            val r = StateRecord.decode(store.read(Keys.storeKey(bad), "s")!!)!!
            val forged = StateRecord(r.role, r.phase, r.reason, r.context, r.transferId, r.storageRef, r.policyTag,
                (1L shl 61) + (1L shl 29), 1, r.budget, r.tag, r.wholeDigest, r.manifestBinding, r.recoveryBinding, r.validated)
            store.write(Keys.storeKey(bad), "s", forged.encode())
            val rx = TacrEngine.open(store, DirectoryStorage(src, File(dir, "dst")))
            assertEquals(setOf(Keys.storeKey(bad)), rx.quarantined().keys)
            assertNull(rx.status(bad))
            val good = TransferKey("ctx", keys[1].transferId)
            assertEquals(Phase.RECEIVING, rx.status(good)!!.phase, "unrelated record restores")
            rx.close()
        } finally {
            dir.deleteRecursively()
        }
    }
}
