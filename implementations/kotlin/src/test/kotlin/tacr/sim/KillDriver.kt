package tacr.sim

import tacr.store.DirectoryStorage
import tacr.store.FileStateStore
import tacr.v1.*
import java.io.File
import java.util.Random

/**
 * Child-process driver for real process-termination tests. Hosts a sender and
 * a receiver engine (file state stores, file storage) in one JVM and exchanges
 * frames in process. Arguments: `<dir> <haltAtHook> <side S|R|any> <seed>`.
 * With haltAtHook > 0 the process calls Runtime.halt(137) at that fault-hook
 * invocation of the chosen side (no shutdown hooks, no close()).
 * Exit 0 after mutual completion; prints "HOOKS s r" at the end.
 */
object KillDriver {
    @JvmStatic
    fun main(args: Array<String>) {
        val dir = File(args[0])
        val haltAt = args[1].toInt()
        val side = args[2]
        val seed = args[3].toLong()
        val src = File(dir, "src")
        src.mkdirs()
        val obj = File(src, "obj.bin")
        if (!obj.exists()) {
            val data = ByteArray(300_000).also { Random(seed).nextBytes(it) }
            val tmp = File(src, "obj.tmp")
            tmp.writeBytes(data)
            tmp.renameTo(obj)
        }
        var sHooks = 0
        var rHooks = 0
        val sHook = FaultHook { _, _, _ -> sHooks++; if ((side == "S" || side == "any") && sHooks + (if (side == "any") rHooks else 0) == haltAt) Runtime.getRuntime().halt(137) }
        val rHook = FaultHook { _, _, _ -> rHooks++; if ((side == "R" && rHooks == haltAt) || (side == "any" && sHooks + rHooks == haltAt)) Runtime.getRuntime().halt(137) }
        val limits = EngineLimits()
        val s = TacrEngine.open(FileStateStore(File(dir, "s-state")), DirectoryStorage(src, File(dir, "s-out")), limits, sHook)
        val r = TacrEngine.open(FileStateStore(File(dir, "r-state")), DirectoryStorage(File(dir, "r-in"), File(dir, "r-out")), limits, rHook)
        val sendMarker = File(dir, "sent-id")
        // The application records the ID only after send() returns; if it died before, any restored transfer is the one.
        val sk: TransferKey = if (sendMarker.exists()) TransferKey("peer", TransferId.fromHex(sendMarker.readText())) else {
            val existing = s.transfers().singleOrNull()
            val key = existing ?: (s.send("peer", "obj.bin", 7000, 8000) as SendResult.Created).key
            sendMarker.writeText(key.transferId.toString())
            key
        }
        val rk = TransferKey("peer", sk.transferId)
        val rnd = Random(seed xor System.nanoTime())
        var tick = 0
        // reschedule outstanding work after restart
        s.transfers().forEach { s.retry(it) }
        r.transfers().forEach { r.retry(it) }
        while (!(s.status(sk)?.phase == Phase.SENT_COMPLETE && r.status(rk)?.phase == Phase.CONFIRMED)) {
            if (++tick > 200_000) { System.err.println("NO PROGRESS ${s.status(sk)} ${r.status(rk)}"); System.exit(3) }
            s.work(); r.work()
            repeat(2) {
                s.poll()?.let { o ->
                    if (rnd.nextInt(20) != 0) r.receive("peer", o.frame).events.filterIsInstance<TacrEvent.OfferReceived>()
                        .forEach { e -> r.accept(e.offer, "out.bin") }
                }
                r.poll()?.let { o -> if (rnd.nextInt(20) != 0) s.receive("peer", o.frame) }
            }
            if (tick % 8 == 0) {
                s.transfers().forEach { s.retry(it) }
                r.transfers().forEach { r.retry(it) }
            }
        }
        s.close(); r.close()
        println("HOOKS $sHooks $rHooks")
        System.exit(0)
    }
}
