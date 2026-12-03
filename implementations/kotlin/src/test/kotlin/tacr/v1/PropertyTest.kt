package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.Fixtures
import tacr.sim.*
import tacr.store.MemoryStateStore
import java.util.Random

/**
 * Randomized qualification: 1000 reproducible small runs mixing loss,
 * duplication, reordering, corruption, delivery pauses, same-CRC collisions
 * and crash/restart of either side; faults stop after a fault period and the
 * transfer must then complete with byte-exact output. Plus engine fuzzing.
 */
class PropertyTest {
    @Test
    fun thousandRandomizedRuns() {
        val master = 0x7AC2L
        val failures = ArrayList<String>()
        var crashes = 0
        var collisions = 0
        for (run in 0 until 1000) {
            val seed = master * 1_000_003 + run
            try {
                val r = Random(seed)
                val f = Faults(loss = r.nextDouble() * 0.3, dup = r.nextDouble() * 0.3, reorder = r.nextDouble() * 0.4, corrupt = r.nextDouble() * 0.1)
                val g = Faults(loss = r.nextDouble() * 0.3, dup = r.nextDouble() * 0.3, reorder = r.nextDouble() * 0.4, corrupt = r.nextDouble() * 0.1)
                val net = Network(seed)
                val s = net.node("S", Endpoint(context = "toR"))
                val rx = net.node("R", Endpoint(context = "fromS"))
                val (ab, ba) = net.connect(s, "toR", rx, "fromS", f, g)
                s.retryInterval = 3 + r.nextInt(15); rx.retryInterval = 3 + r.nextInt(15)
                rx.selection = Selection.values()[r.nextInt(3)]
                s.workPerTick = 16L + r.nextInt(4096); rx.workPerTick = 16L + r.nextInt(4096)
                val l = r.nextInt(3000)
                val c = 1L + r.nextInt(400)
                val b = Capacity.minimumBudget(l.toLong(), c)!! + r.nextInt(200)
                val data = ByteArray(l).also { r.nextBytes(it) }
                if (r.nextInt(4) == 0 && c >= 5) {
                    collisions++
                    val target = r.nextInt(maxOf(1, Capacity.chunkCount(l.toLong(), c).toInt()))
                    var done = false
                    ab.mutator = { fr, t ->
                        if (!done && t == MessageType.DATA && Wire.u32(fr, 28).toInt() == target && fr.size - 36 >= 5) {
                            done = true
                            val gg = fr.copyOf(); val bad = CrcForge.collide(fr.copyOfRange(32, fr.size - 4), Random(seed))
                            System.arraycopy(bad, 0, gg, 32, bad.size); gg
                        } else fr
                    }
                }
                // crash plan
                val crashSide = r.nextInt(4) // 0 none, 1 S, 2 R, 3 both
                if (crashSide == 1 || crashSide == 3) s.ep.crashAtCount = 2 + r.nextInt(10)
                if (crashSide >= 2) rx.ep.crashAtCount = 2 + r.nextInt(60)
                s.ep.storage.sources["obj"] = data
                var sk: TransferKey? = null
                while (sk == null) {
                    try { sk = (s.engine.send("toR", "obj", c, b) as SendResult.Created).key }
                    catch (e: SimulatedCrash) { s.ep.storage.crash(); s.ep.restart(); sk = s.engine.transfers().singleOrNull() }
                }
                val rk = TransferKey("fromS", sk.transferId)
                rx.expectedOutputs[rk] = data
                val faultTicks = 200 + r.nextInt(800)
                var pauseUntil = -1
                val ok = run {
                    while (net.tick < 60_000) {
                        if (s.engine.status(sk)?.phase == Phase.SENT_COMPLETE && rx.engine.status(rk)?.phase == Phase.CONFIRMED) return@run true
                        if (net.tick == faultTicks) { ab.faults = Faults.NONE; ba.faults = Faults.NONE }
                        for (n in listOf(s, rx)) if (n.ep.crashed) {
                            crashes++
                            n.ep.storage.crash(if (r.nextBoolean()) Random(seed) else null)
                            n.ep.restart(); n.verifiedSeen.clear()
                        }
                        if (net.tick < faultTicks && pauseUntil < net.tick && r.nextInt(200) == 0) pauseUntil = net.tick + r.nextInt(50)
                        if (net.tick < pauseUntil) { for (n in listOf(s, rx)) n.tick(net.tick); net.tick++ } else net.step()
                    }
                    false
                }
                if (!ok) failures += "seed=$seed: no completion S=${s.engine.status(sk)} R=${rx.engine.status(rk)}"
                else {
                    assertArrayEquals(data, Node.readAll(rx.engine.openVerifiedOutput(rk)), "seed=$seed")
                    assertEquals(0, s.dataBeforeRequest, "seed=$seed")
                }
            } catch (e: Throwable) {
                failures += "seed=$seed: $e"
            }
        }
        println("property runs: 1000, crashes=$crashes, collision runs=$collisions, failures=${failures.size}")
        assertTrue(failures.isEmpty(), failures.take(10).joinToString("\n"))
    }

    @Test
    fun engineFuzzNeverThrowsOrAllocatesFromFields() {
        val rnd = Random(31337)
        val endpoints = listOf(
            Endpoint().also { it.setupSender("manifest") },
            Endpoint().also { it.setupReceiver("manifest", Phase.RECEIVING) },
            Endpoint().also { it.setupReceiver("manifest", Phase.REPAIR, listOf(1)) },
            Endpoint().also { it.setupReceiver("manifest", Phase.VERIFIED) },
            Endpoint(),
        )
        val bases = Fixtures.frames.values.toList() + Fixtures.invalidFrames.values.toList()
        repeat(100_000) {
            val ep = endpoints[rnd.nextInt(endpoints.size)]
            val f = bases[rnd.nextInt(bases.size)].copyOf(maxOf(0, bases[rnd.nextInt(bases.size)].size + rnd.nextInt(9) - 4))
            repeat(rnd.nextInt(4)) { if (f.isNotEmpty()) f[rnd.nextInt(f.size)] = rnd.nextInt(256).toByte() }
            if (f.size >= 32 && rnd.nextBoolean()) {
                // valid envelope with malicious fields: huge L/C/B, indexes, lengths
                Wire.putU32(f, 24, (f.size - 32).toLong())
                if (f[5].toInt() == 1 && f.size >= 44) Wire.putU64(f, 28, rnd.nextLong())
                if (f[5].toInt() == 3 && f.size >= 36) Wire.putU32(f, 28, rnd.nextInt().toLong() and 0xFFFFFFFFL)
                f[0] = 0x54; f[1] = 0x41; f[2] = 0x43; f[3] = 0x52; f[4] = 1; f[6] = 0; f[7] = 0
                Wire.seal(f)
            }
            ep.engine.receive(if (rnd.nextInt(5) == 0) "other" else "ctx", f)
            ep.engine.poll()
            ep.engine.work(64)
        }
        // offers created by fuzzing stay within the pending limit
        for (ep in endpoints) assertTrue(ep.engine.pendingOffers().size <= ep.limits.maxPendingOffers)
    }

    @Test
    fun persistedRecordFuzzFailsClosed() {
        val rnd = Random(4242)
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.REPAIR, listOf(1))
        val sk = Keys.storeKey(k)
        val store = ep.store as MemoryStateStore
        val good = store.read(sk, "s")!!
        val goodM = store.read(sk, "m")!!
        var quarantined = 0
        repeat(2000) {
            val bad = good.copyOf()
            repeat(1 + rnd.nextInt(3)) { bad[rnd.nextInt(bad.size)] = rnd.nextInt(256).toByte() }
            // sometimes keep a valid record CRC so field validation is exercised
            if (rnd.nextBoolean()) {
                val crc = tacr.core.Crc32c.of(bad, 0, bad.size - 4)
                Wire.putU32(bad, bad.size - 4, crc.toLong() and 0xFFFFFFFFL)
            }
            store.poke(sk, "s", bad)
            if (rnd.nextInt(4) == 0) store.poke(sk, "m", goodM.copyOf().also { it[rnd.nextInt(it.size)] = rnd.nextInt(256).toByte() })
            ep.restart()
            if (ep.engine.quarantined().isNotEmpty()) quarantined++
            else ep.drainWork() // a record that still parses must be fully consistent and serviceable
            store.poke(sk, "m", goodM)
        }
        assertTrue(quarantined > 1500, "most mutations fail closed: $quarantined")
    }
}
