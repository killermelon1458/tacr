package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import tacr.Fixtures
import tacr.asList
import tacr.asMap
import tacr.hex
import tacr.sim.Endpoint
import tacr.sim.FIXTURE_LIMITS
import tacr.store.MemoryStateStore

/**
 * Every negative fixture is supplied to a real engine in the named endpoint
 * state. The engine must report the named first failed check and make no
 * durable mutation, create no state or storage, and schedule no reply.
 */
class InvalidFixtureEngineTest {
    @TestFactory
    fun negativeFixtures(): List<DynamicTest> =
        Fixtures.load("invalid-messages.json")["vectors"].asList().map { it.asMap() }.map { v ->
            DynamicTest.dynamicTest(v["name"] as String) { run(v) }
        }

    private fun run(v: Map<String, Any?>) {
        val name = v["name"] as String
        val store = MemoryStateStore()
        val ep = Endpoint(store = store)
        val manifestName = v["manifest"] as String?
        var key: TransferKey? = null
        when (v["state"] as String?) {
            null -> {}
            "PENDING" -> {
                val r = ep.engine.receive(ep.context, Fixtures.frame(manifestName!!))
                assertNull(r.violation)
                key = r.key
            }
            "OFFERED" -> {
                key = ep.setupSender(manifestName!!)
                assertEquals(MessageType.MANIFEST, ep.engine.poll()!!.type)
            }
            "RECEIVING" -> key = ep.setupReceiver(manifestName!!, Phase.RECEIVING)
            "WAIT_RECOVERY" -> key = ep.setupReceiver(manifestName!!, Phase.WAIT_RECOVERY)
            "VERIFIED" -> {
                key = ep.setupReceiver(manifestName!!, Phase.VERIFIED)
                assertEquals(MessageType.COMPLETE, ep.engine.poll()!!.type)
            }
            else -> fail("unknown state ${v["state"]}")
        }
        assertNull(ep.engine.poll(), "$name: no output before injection")
        val cap = v["local_cap"] as Long
        ep.engine.updateLimits(FIXTURE_LIMITS.copy(maxFrameBytes = minOf(cap, Int.MAX_VALUE - 8L)))
        val writes = store.writes
        val created = ep.storage.created
        val before = key?.let { ep.engine.status(it) }
        val offersBefore = ep.engine.pendingOffers()
        val pendingBefore = key?.let { ep.engine.pendingData(it).toList() }
        val validatedBefore = key?.let { ep.engine.validated(it).toList() }

        val r = ep.engine.receive(ep.context, hex(v["frame_hex"] as String))

        val expected = (v["expected_violation"] ?: v["expected_first_check"]) as String
        assertEquals(expected, r.violation?.fixtureName, name)
        assertTrue(r.events.isEmpty(), "$name: events ${r.events}")
        assertEquals(writes, store.writes, "$name: durable mutation")
        assertEquals(created, ep.storage.created, "$name: storage reserved")
        assertEquals(offersBefore, ep.engine.pendingOffers(), "$name: offers")
        if (key != null) {
            assertEquals(before, ep.engine.status(key), "$name: status")
            assertEquals(pendingBefore, ep.engine.pendingData(key).toList(), "$name: pending work")
            assertEquals(validatedBefore, ep.engine.validated(key).toList(), "$name: progress")
        }
        assertNull(ep.engine.poll(), "$name: automatic reply")
        assertFalse(ep.engine.hasWork(), "$name: scheduled work")
    }
}
