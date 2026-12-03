package example

import tacr.store.DirectoryStorage
import tacr.store.FileStateStore
import tacr.v1.*
import java.io.File
import java.nio.file.Files
import java.security.MessageDigest

/**
 * Minimal TACR integration: two endpoints in one process exchange real V1
 * frames through in-memory queues (no network). Both use file-backed
 * persistence. The receiver admits the offer explicitly, the receiver
 * "crashes" and restarts once mid-transfer, and the run ends with verified
 * output, the completion acknowledgment, release and purge.
 */
class Endpoint(val name: String, val root: File, sourceDir: File) {
    val storage = DirectoryStorage(sourceDir, File(root, "objects"))
    var engine: TacrEngine = open()
    val inbox = ArrayDeque<ByteArray>()

    fun open(): TacrEngine = TacrEngine.open(FileStateStore(File(root, "state")), storage, EngineLimits())

    /** Simulated crash: discard this instance without close(); the next open revalidates. */
    fun crashAndRestart() {
        engine = open()
        println("[$name] restarted: previous session clean=${engine.previousSessionClean}, transfers=${engine.transfers()}")
    }
}

fun sha256(f: File): String = MessageDigest.getInstance("SHA-256").digest(f.readBytes()).joinToString("") { "%02x".format(it) }

fun main() {
    val tmp = Files.createTempDirectory("tacr-example").toFile()
    try {
        val outgoing = File(tmp, "outgoing").apply { mkdirs() }
        val payload = File(outgoing, "report.bin").apply { writeBytes(ByteArray(1_000_003) { (it * 31 + 7).toByte() }) }
        val alice = Endpoint("alice", File(tmp, "alice"), outgoing)
        val bob = Endpoint("bob", File(tmp, "bob"), File(tmp, "bob-unused"))

        // Sender: offer an immutable file. C = chunk size, B = the transport's per-message budget.
        val sent = alice.engine.send(context = "bob", sourceRef = "report.bin", chunkSize = 65_000, budget = 65_536)
        val key = (sent as SendResult.Created).key
        val rxKey = TransferKey("alice", key.transferId) // the receiver keys by its own context for the peer

        var restarted = false
        var round = 0
        while (bob.engine.status(rxKey)?.phase != Phase.CONFIRMED) {
            check(++round < 10_000) { "did not complete" }
            // Receiver input: each frame as one message, under the peer's context.
            while (bob.inbox.isNotEmpty()) {
                val r = bob.engine.receive("alice", bob.inbox.removeFirst())
                for (e in r.events) if (e is TacrEvent.OfferReceived) {
                    val o = e.offer
                    println("[bob] offer ${o.key}: L=${o.manifest.length} C=${o.manifest.chunkSize} B=${o.manifest.budget}; accepting")
                    check(bob.engine.accept(o, "received.bin") is AcceptResult.Accepted)
                }
            }
            while (alice.inbox.isNotEmpty()) alice.engine.receive("bob", alice.inbox.removeFirst())
            // Bounded local work (hashing, verification, restore revalidation).
            alice.engine.work(); bob.engine.work()
            // Pull a few frames each round; the application decides pacing.
            repeat(4) { alice.engine.poll("bob")?.let { bob.inbox.addLast(it.frame) } }
            repeat(4) { bob.engine.poll("alice")?.let { alice.inbox.addLast(it.frame) } }

            val st = bob.engine.status(rxKey)
            if (!restarted && st != null && st.validatedCount >= st.chunkCount / 2) {
                println("[bob] ${st.validatedCount}/${st.chunkCount} chunks durable; simulating a crash")
                bob.inbox.clear() // in-flight frames are lost with the process
                bob.crashAndRestart()
                restarted = true
            }
            // Application retry policy: after a restart, and periodically, reassert obligations.
            if (round % 20 == 0 || (restarted && round % 5 == 0)) {
                for (k in alice.engine.transfers()) alice.engine.retry(k)
                for (k in bob.engine.transfers()) bob.engine.retry(k)
            }
        }

        val rx = bob.engine.status(rxKey)!!
        val tx = alice.engine.status(key)!!
        println("[bob] ${rx.phase} verified=${rx.verified} confirmed=${rx.confirmed}")
        println("[alice] ${tx.phase} (COMPLETE_ACK sent), source release eligible=${tx.releaseEligible}")

        // Verified output through the public API.
        val out = File(tmp, "copy.bin")
        bob.engine.openVerifiedOutput(rxKey).use { src ->
            val buf = ByteArray(src.length.toInt()); src.readFully(0, buf, 0, buf.size); out.writeBytes(buf)
        }
        check(sha256(out) == sha256(payload)) { "output differs" }
        println("verified output matches source: sha256=${sha256(out)}")

        // Retention is application policy: purge terminal records when no longer needed.
        check(alice.engine.purge(key) && bob.engine.purge(rxKey))
        alice.engine.close(); bob.engine.close()
        println("OK (receiver restarted once: $restarted)")
    } finally {
        tmp.deleteRecursively()
    }
}
