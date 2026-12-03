package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import tacr.Fixtures
import tacr.asList
import tacr.asMap
import tacr.core.ChunkBitmap
import tacr.sim.Endpoint
import tacr.sim.FIXTURE_LIMITS

/**
 * Executes every lifecycle scenario in transfer-scenarios.json and
 * recovery-scenarios.json against the real engine (memory state store +
 * simulated durable storage with crash cuts).
 */
class ScenarioFixtureTest {
    @TestFactory
    fun transferScenarios(): List<DynamicTest> = scenarios("transfer-scenarios.json")

    @TestFactory
    fun recoveryScenarios(): List<DynamicTest> = scenarios("recovery-scenarios.json")

    private fun scenarios(file: String): List<DynamicTest> {
        val root = Fixtures.load(file)
        return root["scenarios"].asList().map { s ->
            val sc = s.asMap()
            DynamicTest.dynamicTest(sc["name"] as String) { Runner(sc["name"] as String).run(sc["steps"].asList()) }
        }
    }

    private class Runner(val name: String) {
        val ep = Endpoint()
        var key: TransferKey? = null
        val handles = HashMap<String, PendingOffer>()
        var lastOfferConflict = false
        var lastAcceptRefusal: Reason? = null
        val offerNotifications = HashMap<TransferKey, Int>()
        var lastFrame: Outgoing? = null
        var lastPullNull = false
        val handedOff = ArrayList<String>()
        var createdBefore = 0

        fun limitsFor(step: Map<String, Any?>): EngineLimits =
            (step["local_cap"] as Long?)?.let { FIXTURE_LIMITS.copy(maxFrameBytes = minOf(it, Int.MAX_VALUE - 8L)) } ?: FIXTURE_LIMITS

        fun keyOf(frameName: String) = TransferKey(ep.context, (Wire.decode(Fixtures.frame(frameName), Wire.MAX_WIRE_FRAME) as Wire.Result.Ok).frame.transferId)

        fun receive(frameName: String) {
            val r = ep.engine.receive(ep.context, Fixtures.frame(frameName))
            key = key ?: r.key
            for (e in r.events) {
                if (e is TacrEvent.OfferReceived) offerNotifications.merge(e.key, 1, Int::plus)
                if (e is TacrEvent.OfferConflict) lastOfferConflict = true
            }
        }

        fun run(steps: List<Any?>) {
            for ((n, st) in steps.withIndex()) {
                val step = st.asMap()
                val op = step["op"] as String
                lastOfferConflict = false
                lastAcceptRefusal = null
                val ctx = "$name step $n ($op)"
                createdBefore = ep.storage.created
                val stepLimits = limitsFor(step)
                if (step.containsKey("local_cap") && op != "restart" && op != "resume") ep.engine.updateLimits(stepLimits)
                when (op) {
                    "setup" -> {
                        val manifest = step["manifest"] as String
                        key = if (step["role"] == "sender") ep.setupSender(manifest) else
                            ep.setupReceiver(manifest, Phase.valueOf(step["phase"] as String), step["validated"]?.asList()?.map { (it as Long).toInt() })
                    }
                    "receive" -> {
                        val frame = step["frame"] as String
                        if (key == null) key = keyOf(frame)
                        when (step["cut"] as String?) {
                            null -> receive(frame)
                            "after_bytes_before_progress" -> {
                                ep.cutAt = CutPoint.CHUNK_DURABLE
                                ep.guarded { receive(frame) }
                                assertTrue(ep.crashed, "$ctx: cut not reached")
                            }
                            "interrupted_write" -> interruptedWrite(step, frame, ctx)
                            else -> fail("$ctx: unknown cut")
                        }
                    }
                    "accept" -> {
                        val h = handles[step["target"] as String] ?: fail("$ctx: unbound handle")
                        when (val r = ep.accept(h)) {
                            is AcceptResult.Refused -> lastAcceptRefusal = r.reason
                            is AcceptResult.Accepted -> key = r.key
                        }
                    }
                    "expire" -> {
                        val target = step["target"] as String?
                        if (target != null) ep.engine.expireOffer(handles[target]!!) else ep.engine.expire(key!!)
                    }
                    "retry" -> {
                        val sel = step["selection"]?.asList()?.map { (it as Long).toInt() }
                        ep.engine.retry(key!!, sel)
                    }
                    "pull" -> {
                        lastFrame = ep.engine.poll()
                        lastPullNull = lastFrame == null
                    }
                    "work" -> {
                        when (step["cut"] as String?) {
                            null -> ep.drainWork()
                            "before_repair_checkpoint" -> {
                                ep.cutAt = CutPoint.SCAN_CHECKPOINT
                                ep.guarded { ep.drainWork() }
                                assertTrue(ep.crashed, "$ctx: cut not reached")
                            }
                            else -> fail("$ctx: unknown cut")
                        }
                    }
                    "restart" -> {
                        ep.restart(stepLimits)
                        if (step["cache"] == "volatile") { /* the recovery cache is always volatile here */ }
                        ep.drainRestore()
                    }
                    "resume" -> {
                        ep.engine.updateLimits(stepLimits)
                        ep.engine.resume(key!!)
                        ep.drainRestore()
                    }
                    "release" -> {
                        assertEquals("source", step["target"])
                        ep.storage.sources.remove("src")
                        ep.engine.releaseSource(key!!)
                    }
                    "purge" -> assertTrue(ep.engine.purge(key!!), "$ctx: purge")
                    "substitute_source" -> {
                        val idx = (step["index"] as Long).toInt()
                        val donor = Fixtures.frame(step["source_from"] as String)
                        val m = Endpoint.fixtureManifest("manifest")
                        val off = m.layout.offsetLong(idx).toInt(); val len = m.layout.chunkLengthInt(idx)
                        System.arraycopy(donor, 32, ep.storage.sources["src"]!!, off, len)
                    }
                    "repeat" -> {
                        handedOff.clear()
                        val inputs = (step["inputs"]?.asList() ?: listOf(step["input"])).map { it as String }
                        val count = (step["count"] as Long).toInt()
                        val pulls = (step["pulls_per_input"] as Long).toInt()
                        for (k in 0 until count) {
                            receive(inputs[k % inputs.size])
                            repeat(pulls) {
                                val o = ep.engine.poll()
                                if (o != null) handedOff.add(nameOf(o))
                            }
                        }
                    }
                    else -> fail("$ctx: unknown op $op")
                }
                if (!step.containsKey("local_cap") || op == "restart" || op == "resume") Unit else ep.engine.updateLimits(FIXTURE_LIMITS)
                check(step["expect"].asMap(), ctx, op)
            }
        }

        /** Interrupted write of the received chunk: partial bytes land, neighbours may be damaged, process dies. */
        fun interruptedWrite(step: Map<String, Any?>, frame: String, ctx: String) {
            val k = key!!
            val m = ep.engine.manifest(k)!!
            val ref = ep.destRef(k)
            val affected = step["affected"]?.asList()?.map { (it as Long).toInt() }
            val damage = step["damage"]?.asMap()
            ep.storage.beforeWrite = { _, disk, pos, data ->
                ep.storage.beforeWrite = null
                // half of the target bytes reach the medium
                System.arraycopy(data, 0, disk.durable, pos.toInt(), data.size / 2)
                if (affected != null) {
                    for (i in affected) {
                        val off = m.layout.offsetLong(i).toInt()
                        if (off != pos.toInt()) disk.durable[off] = (disk.durable[off].toInt() xor 0x5A).toByte()
                    }
                    ep.storage.reports[ref] = RestoreIntegrity.Affected(affected.map { m.layout.offsetLong(it) until m.layout.offsetLong(it) + m.layout.chunkLengthInt(it) })
                }
                if (damage != null) {
                    val i = (damage["index"] as Long).toInt()
                    val off = m.layout.offsetLong(i).toInt(); val len = m.layout.chunkLengthInt(i)
                    damage["xor_first_byte"]?.let { disk.durable[off] = (disk.durable[off].toInt() xor (it as Long).toInt()).toByte() }
                    damage["source_from"]?.let { System.arraycopy(Fixtures.frame(it as String), 32, disk.durable, off, len) }
                    ep.storage.reports.remove(ref)
                }
                throw tacr.sim.SimulatedCrash("interrupted write")
            }
            ep.guarded { receive(frame) }
            ep.storage.beforeWrite = null
            assertTrue(ep.crashed, "$ctx: write not reached")
        }

        fun nameOf(o: Outgoing): String =
            Fixtures.frames.entries.firstOrNull { it.value.contentEquals(o.frame) }?.key ?: "<unnamed ${o.type}>"

        fun ints(v: Any?): List<Int> = v.asList().map { (it as Long).toInt() }

        fun check(expect: Map<String, Any?>, ctx: String, op: String) {
            val k = key
            val st = k?.let { ep.engine.status(it) }
            for ((field, value) in expect) {
                when (field) {
                    "offer" -> {
                        val live = k?.let { ep.engine.pendingOffer(it) }
                        if (value == null) assertNull(live, "$ctx: offer") else {
                            assertNotNull(live, "$ctx: offer $value")
                            val bound = handles[value as String]
                            if (bound == null) {
                                assertFalse(handles.values.any { it === live }, "$ctx: new handle expected")
                                handles[value] = live!!
                            } else assertSame(bound, live, "$ctx: handle $value")
                        }
                    }
                    "destination" -> {
                        // An engine-held destination exists only for an accepted receiver record; when none is
                        // expected, this step must also not have reserved any storage.
                        assertEquals(value, st?.role == Role.RECEIVER, "$ctx: destination")
                        if (value == false) assertEquals(createdBefore, ep.storage.created, "$ctx: storage reserved")
                    }
                    "notifications" -> assertEquals((value as Long).toInt(), offerNotifications[k] ?: 0, "$ctx: notifications")
                    "reason" -> {
                        val got = when {
                            lastOfferConflict -> Reason.MANIFEST_CONFLICT
                            lastAcceptRefusal != null -> lastAcceptRefusal
                            else -> st?.reason
                        }
                        assertEquals(value, got?.name, "$ctx: reason")
                    }
                    "phase" -> assertEquals(value, st?.phase?.name, "$ctx: phase")
                    "missing" -> assertEquals(ints(value), ep.engine.missing(k!!).toList(), "$ctx: missing")
                    "validated" -> assertEquals(ints(value), ep.engine.validated(k!!).toList(), "$ctx: validated")
                    "verified" -> assertEquals(value, st?.verified ?: false, "$ctx: verified")
                    "pending" -> assertEquals(ints(value), ep.engine.pendingData(k!!).toList(), "$ctx: pending")
                    "manifest" -> assertArrayEquals(Endpoint.fixtureManifest(value as String).tag(), ep.engine.manifestTag(k!!), "$ctx: manifest")
                    "B" -> assertEquals(value, st?.budget, "$ctx: B")
                    "paused" -> assertEquals(value, st?.paused?.name?.lowercase(), "$ctx: paused")
                    "release_eligible" -> assertEquals(value, st?.releaseEligible, "$ctx: release_eligible")
                    "source_available" -> assertEquals(value, st?.sourceOpen, "$ctx: source_available")
                    "completed_recovery_passes" -> assertEquals((value as Long).toInt(), st?.completedRecoveryPasses, "$ctx: passes")
                    "recognized" -> assertEquals(value, st != null, "$ctx: recognized")
                    "frame" -> if (value == null) assertTrue(lastPullNull, "$ctx: expected no frame, got ${lastFrame?.type}") else {
                        assertNotNull(lastFrame, "$ctx: expected frame $value")
                        assertArrayEquals(Fixtures.frame(value as String), lastFrame!!.frame, "$ctx: frame bytes $value")
                    }
                    "request_indexes" -> {
                        val f = lastFrame ?: fail("$ctx: no frame")
                        assertEquals(MessageType.REQUEST_DATA, f.type)
                        val n = ep.engine.status(k!!)!!.chunkCount
                        val bm = ChunkBitmap.fromBytes(n, f.frame, 28, f.frame.size - 32)!!
                        assertEquals(ints(value), (0 until n).filter { bm[it] }, "$ctx: request_indexes")
                    }
                    "handed_off_includes" -> for (want in value.asList()) assertTrue(want in handedOff, "$ctx: $want not in $handedOff")
                    else -> fail("$ctx: unknown expectation $field")
                }
            }
        }
    }
}
