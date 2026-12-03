package tacr.examples

import org.junit.jupiter.api.Assertions.assertArrayEquals
import org.junit.jupiter.api.Test
import tacr.store.DirectoryStorage
import tacr.store.FileStateStore
import tacr.v1.*
import java.io.File
import java.nio.file.Files

/**
 * Integration example: how an application drives TACR. The "transport" here
 * is two in-memory queues; a real application would hand `Outgoing.frame` to
 * its own messaging layer and call `receive` with whatever arrives, under a
 * context naming the peer/channel. The application owns all timing: it calls
 * `work`, `poll`, `retry` and `expire` from its own loop or scheduler.
 */
class FileTransferExample {
    /** One endpoint as an application would wire it. */
    class App(root: File, sourceDir: File) {
        val engine: TacrEngine = TacrEngine.open(
            FileStateStore(File(root, "tacr-state")),          // durable protocol state
            DirectoryStorage(sourceDir, File(root, "received")), // application-owned objects
            EngineLimits(),                                     // local resource policy
        )
        val outbox = ArrayDeque<ByteArray>()
        private val progressAt = HashMap<TransferKey, Pair<Long, Long>>() // key -> (progressSequence, app time)

        /** One iteration of the application's loop at application time [now] (ms). */
        fun tick(now: Long, peer: String, inbox: ArrayDeque<ByteArray>) {
            // 1. incoming frames, as delivered by the transport (any order, duplicates, gaps)
            while (inbox.isNotEmpty()) {
                val result = engine.receive(peer, inbox.removeFirst())
                for (e in result.events) when (e) {
                    // admission is an application decision; here: accept anything that fits local limits
                    is TacrEvent.OfferReceived -> engine.accept(e.offer, "incoming-${e.offer.key.transferId}.bin")
                    is TacrEvent.PhaseChanged -> if (e.phase == Phase.VERIFIED) println("verified ${e.key}")
                    else -> {}
                }
            }
            // 2. bounded local hashing/verification work
            engine.work(1L shl 20)
            // 3. pull a bounded number of frames for the transport's current capacity
            repeat(8) { engine.poll(peer)?.let { outbox.addLast(it.frame) } }
            // 4. application-owned retry and inactivity policy
            for (k in engine.transfers()) {
                val st = engine.status(k) ?: continue
                val (seq, at) = progressAt[k] ?: (-1L to now)
                if (st.progressSequence != seq) progressAt[k] = st.progressSequence to now
                else if (st.phase.isActive && now - at > 60_000) engine.expire(k)       // give up after 60 s idle
                else if (now - at > 500 && (now / 500) % 2 == 0L) engine.retry(k)        // nudge every ~second when idle
                if (st.phase == Phase.SENT_COMPLETE || st.phase == Phase.CONFIRMED) {
                    // terminal records answer duplicates; purge when the application's retention policy says so
                }
            }
        }
    }

    @Test
    fun sendAFileBetweenTwoApplications() {
        val tmp = Files.createTempDirectory("tacr-example").toFile()
        try {
            val shared = File(tmp, "outgoing").also { it.mkdirs() }
            val payload = ByteArray(3_000_000) { (it % 251).toByte() }
            File(shared, "report.bin").writeBytes(payload)
            val alice = App(File(tmp, "alice"), shared)
            val bob = App(File(tmp, "bob"), File(tmp, "bob-unused"))
            // Alice offers the file to Bob. B is the transport's per-message budget (here 64 KiB).
            val key = (alice.engine.send("bob", "report.bin", chunkSize = 65_000, budget = 65_536) as SendResult.Created).key
            var now = 0L
            while (bob.engine.status(TransferKey("alice", key.transferId))?.phase != Phase.CONFIRMED) {
                now += 10
                alice.tick(now, "bob", bob.outbox)
                bob.tick(now, "alice", alice.outbox)
                check(now < 600_000) { "example did not complete" }
            }
            val received = File(tmp, "bob/received/incoming-${key.transferId}.bin").readBytes()
            assertArrayEquals(payload, received)
            alice.engine.close(); bob.engine.close()
        } finally {
            tmp.deleteRecursively()
        }
    }
}
