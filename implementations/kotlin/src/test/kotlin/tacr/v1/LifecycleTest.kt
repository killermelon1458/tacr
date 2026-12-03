package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.Fixtures
import tacr.sim.*

/** Completion handshake, terminal records, expiry and cancellation with an application-owned fake clock. */
class LifecycleTest {
    private fun f(n: String) = Fixtures.frame(n)

    private fun verifiedReceiver(): Pair<Endpoint, TransferKey> {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING)
        for (n in listOf("data_0", "data_1", "data_2")) assertNull(ep.engine.receive("ctx", f(n)).violation)
        ep.drainWork()
        assertEquals(Phase.VERIFIED, ep.engine.status(k)!!.phase)
        return ep to k
    }

    @Test
    fun lostCompleteIsRetriedAndDuplicateManifestRepliesFromRetainedState() {
        val (ep, k) = verifiedReceiver()
        assertArrayEquals(f("complete"), ep.engine.poll()!!.frame)
        assertNull(ep.engine.poll(), "COMPLETE handed off once")
        // lost: application retry resends
        assertTrue(ep.engine.retry(k))
        assertArrayEquals(f("complete"), ep.engine.poll()!!.frame)
        // duplicate MANIFEST in VERIFIED schedules exactly one coalesced COMPLETE
        repeat(5) { assertNull(ep.engine.receive("ctx", f("manifest")).violation) }
        assertArrayEquals(f("complete"), ep.engine.poll()!!.frame)
        assertNull(ep.engine.poll())
        // a different valid manifest (late wrong digest / budget) cannot downgrade success
        assertNull(ep.engine.receive("ctx", f("same_object_other_budget")).violation)
        assertEquals(Phase.VERIFIED, ep.engine.status(k)!!.phase)
        assertNull(ep.engine.poll())
        // receiver restart after verified but before ACK
        ep.restart()
        assertEquals(Phase.VERIFIED, ep.engine.status(k)!!.phase)
        assertTrue(ep.engine.retry(k))
        assertArrayEquals(f("complete"), ep.engine.poll()!!.frame)
        assertNull(ep.engine.receive("ctx", f("complete_ack")).violation)
        assertEquals(Phase.CONFIRMED, ep.engine.status(k)!!.phase)
        // duplicate ACK ignored; CONFIRMED may answer a duplicate MANIFEST (this implementation does)
        assertNull(ep.engine.receive("ctx", f("complete_ack")).violation)
        assertNull(ep.engine.receive("ctx", f("manifest")).violation)
        assertArrayEquals(f("complete"), ep.engine.poll()!!.frame)
        assertFalse(ep.engine.retry(k), "no confirmation retry after CONFIRMED")
        // expiry and cancellation leave success unchanged
        assertFalse(ep.engine.expire(k))
        assertFalse(ep.engine.cancel(k))
        assertEquals(Phase.CONFIRMED, ep.engine.status(k)!!.phase)
    }

    @Test
    fun confirmationExpiryThenLateAck() {
        val (ep, k) = verifiedReceiver()
        assertTrue(ep.engine.expire(k))
        val st = ep.engine.status(k)!!
        assertEquals(Phase.VERIFIED_UNCONFIRMED_EXPIRED, st.phase)
        assertTrue(st.verified, "locally verified object stays verified")
        assertNull(ep.engine.poll(), "queued COMPLETE discarded")
        assertFalse(ep.engine.retry(k))
        ep.restart()
        assertEquals(Phase.VERIFIED_UNCONFIRMED_EXPIRED, ep.engine.status(k)!!.phase)
        assertNull(ep.engine.receive("ctx", f("complete_ack")).violation, "late ACK during retained expiration")
        assertEquals(Phase.CONFIRMED, ep.engine.status(k)!!.phase)
    }

    @Test
    fun senderTerminalRecordAnswersAfterSourceDeletionAndRestart() {
        val ep = Endpoint()
        val k = ep.setupSender("manifest")
        assertNull(ep.engine.receive("ctx", f("complete")).violation)
        assertEquals(Phase.SENT_COMPLETE, ep.engine.status(k)!!.phase)
        assertTrue(ep.engine.status(k)!!.releaseEligible)
        assertFalse(ep.engine.status(k)!!.sourceOpen, "source released at SENT_COMPLETE")
        ep.storage.sources.clear()
        // lost ACK: duplicate COMPLETE after restart, no source needed
        ep.restart()
        repeat(3) { assertNull(ep.engine.receive("ctx", f("complete")).violation) }
        assertArrayEquals(f("complete_ack"), ep.engine.poll()!!.frame)
        assertNull(ep.engine.poll(), "coalesced")
        // other frames ignored in SENT_COMPLETE; wrong-purpose tag rejected
        assertEquals(Violation.PHASE, ep.engine.receive("ctx", f("request_all")).violation)
        assertEquals(Violation.COMPLETION_TAG, ep.engine.receive("ctx", Fixtures.invalidFrames["complete_wrong_purpose"]!!).violation)
        assertFalse(ep.engine.expire(k))
        assertTrue(ep.engine.purge(k))
        assertEquals(Violation.UNKNOWN, ep.engine.receive("ctx", f("complete")).violation, "recognition lost after purge")
    }

    @Test
    fun cancellationAndLateFrames() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING, listOf(0))
        assertTrue(ep.engine.cancel(k))
        val st = ep.engine.status(k)!!
        assertEquals(Phase.ABANDONED, st.phase)
        assertEquals(Reason.CANCELLED, st.reason)
        assertTrue(st.releaseEligible)
        for (n in listOf("data_1", "manifest", "recovery_manifest", "complete_ack")) {
            assertEquals(Violation.TERMINAL, ep.engine.receive("ctx", f(n)).violation, n)
        }
        assertNull(ep.engine.poll())
        ep.restart()
        assertEquals(Phase.ABANDONED, ep.engine.status(k)!!.phase)
        assertTrue(ep.engine.purge(k))
        assertNull(ep.engine.receive("ctx", f("manifest")).violation, "fresh candidate after purge")
        assertNotNull(ep.engine.pendingOffer(k))
        // sender cancel
        val s = Endpoint()
        val sk = s.setupSender("manifest")
        assertTrue(s.engine.cancel(sk))
        assertEquals(Phase.ABANDONED, s.engine.status(sk)!!.phase)
        assertEquals(Violation.TERMINAL, s.engine.receive("ctx", f("request_all")).violation)
        assertNull(s.engine.poll())
        // pending offer expiry by key
        val p = Endpoint()
        p.engine.receive("ctx", f("manifest"))
        assertTrue(p.engine.expire(TransferKey("ctx", Endpoint.fixtureManifest("manifest").transferId)))
        assertTrue(p.engine.pendingOffers().isEmpty())
    }

    /**
     * Application-owned inactivity deadline on a fake clock. Invalid input,
     * duplicates and output handoff do not count as progress, so a flood
     * cannot keep the transfer alive; permanent loss ends in bounded abandonment.
     */
    @Test
    fun fakeClockInactivityDeadline() {
        val ep = Endpoint()
        val k = ep.setupReceiver("manifest", Phase.RECEIVING)
        var now = 0L
        var lastSeq = ep.engine.status(k)!!.progressSequence
        var lastProgressAt = 0L
        val deadline = 100L
        fun appTick() {
            val st = ep.engine.status(k)!!
            if (st.progressSequence != lastSeq) { lastSeq = st.progressSequence; lastProgressAt = now }
            if (st.phase.isActive && now - lastProgressAt > deadline) ep.engine.expire(k)
        }
        // real progress resets inactivity
        now = 50; ep.engine.receive("ctx", f("data_0")); appTick()
        assertEquals(50, lastProgressAt)
        // flood of invalid, duplicate and ineligible frames, plus retries and output handoff
        while (now < 400) {
            now += 5
            ep.engine.receive("ctx", f("data_0"))               // duplicate
            ep.engine.receive("ctx", f("collision_data_0"))      // duplicate index
            ep.engine.receive("ctx", Fixtures.invalidFrames["bad_chunk_crc"]!!)
            ep.engine.receive("ctx", f("manifest"))              // identical offer
            ep.engine.receive("ctx", f("recovery_manifest"))     // ineligible
            ep.engine.retry(k); ep.engine.poll()                  // handoff is not progress
            appTick()
            if (!ep.engine.status(k)!!.phase.isActive) break
        }
        val st = ep.engine.status(k)!!
        assertEquals(Phase.ABANDONED, st.phase)
        assertEquals(Reason.TIMEOUT, st.reason)
        assertEquals(155L, now, "expired exactly one deadline after the last real progress (+5 tick granularity)")
        assertFalse(st.verified)
    }

    @Test
    fun permanentLossEndsInBoundedAbandonmentNotSuccess() {
        val sim = TransferSimTest()
        val p = sim.pair(8, ab = Faults(loss = 1.0, types = setOf(MessageType.DATA)))
        p.s.ep.storage.sources["obj"] = ByteArray(1000) { it.toByte() }
        val sk = (p.s.engine.send("toR", "obj", 100, 500) as SendResult.Created).key
        val rk = TransferKey("fromS", sk.transferId)
        var lastSeq = -1L; var lastAt = 0
        while (p.net.tick < 3000) {
            p.net.step()
            val st = p.r.engine.status(rk) ?: continue
            if (st.progressSequence != lastSeq) { lastSeq = st.progressSequence; lastAt = p.net.tick }
            if (st.phase.isActive && p.net.tick - lastAt > 300) p.r.engine.expire(rk)
            val ss = p.s.engine.status(sk)!!
            if (ss.phase.isActive && p.net.tick > 2000) p.s.engine.expire(sk)
        }
        assertEquals(Phase.ABANDONED, p.r.engine.status(rk)!!.phase)
        assertEquals(Phase.ABANDONED, p.s.engine.status(sk)!!.phase)
        assertFalse(p.r.engine.status(rk)!!.verified)
        assertTrue(p.r.verifiedSeen.isEmpty())
    }

    @Test
    fun staleHandleAcrossRestartAndSupersededOffers() {
        val ep = Endpoint()
        ep.engine.receive("ctx", f("manifest"))
        val h = ep.engine.pendingOffers().single()
        ep.restart()
        assertTrue(ep.engine.pendingOffers().isEmpty(), "pending offers are retired on restart")
        assertEquals(Reason.STALE_OFFER, (ep.accept(h) as AcceptResult.Refused).reason)
        ep.engine.receive("ctx", f("manifest"))
        val h2 = ep.engine.pendingOffers().single()
        assertNotSame(h, h2)
        assertEquals(Reason.STALE_OFFER, (ep.accept(h) as AcceptResult.Refused).reason, "identical re-offer does not revive the old handle")
        assertTrue(ep.engine.reject(h2))
        assertFalse(ep.engine.reject(h2))
        assertEquals(Reason.STALE_OFFER, (ep.accept(h2) as AcceptResult.Refused).reason)
    }
}
