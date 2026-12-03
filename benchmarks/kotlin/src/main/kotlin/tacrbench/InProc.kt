package tacrbench

import tacr.v1.Phase
import java.io.File

/**
 * Kotlin->Kotlin transfer with both engines in one JVM, frames handed over directly.
 * Warmup repetitions run first (marked warmup=true); each repetition uses fresh engines/stores
 * and verifies the output digest and terminal phases.
 */
object InProc {
    fun run(a: Args) {
        val l = a.long("length"); val c = a.long("chunk"); val b = a.long("budget")
        val storage = a.str("storage", "memory"); val cache = a.str("cache", "warm")
        val dataDir = File(a.str("data-dir")); val workDir = File(a.str("work-dir"))
        val reps = a.long("reps", 3).toInt(); val warm = a.long("warmup", 2).toInt()
        val out = a.opt("out"); val suite = a.str("suite", "adhoc")
        Geometry.valid(l, c, b)?.let { error("invalid layout: $it") }
        val env = mapOf("host" to Proc.host(), "lib" to Proc.library())
        for (i in 0 until warm + reps) {
            val rec = one(l, c, b, storage, cache, dataDir, File(workDir, "kt-inproc-${ProcessHandle.current().pid()}-$i"))
            val full = linkedMapOf<String, Any?>("suite" to suite, "mode" to "inproc", "transport" to "direct", "link" to "inproc",
                "sender" to "kotlin", "receiver" to "kotlin", "storage" to storage, "cache" to cache,
                "L" to l, "C" to c, "B" to b, "N" to Geometry.chunkCount(l, c), "rep" to i, "warmup" to (i < warm))
            full.putAll(rec); full.putAll(env)
            Json.emit(out, full)
        }
    }

    private fun one(l: Long, c: Long, b: Long, storage: String, cache: String, dataDir: File, work: File): Map<String, Any?> {
        val limits = limitsFor(l, c, b)
        work.deleteRecursively()
        val snd = KSender(storage, File(work, "s"), dataDir, l, c, b, limits, cache)
        val rcv = KReceiver(storage, File(work, "r"), limits, longArrayOf(l, c, b))
        val s2r = FrameStats(); val r2s = FrameStats()
        System.gc()
        Proc.resetHeapPeaks(); Proc.resetHwm()
        val rss0 = Proc.rssKiB(); val gc0 = Proc.gc()
        val cpu0 = Proc.cpu()
        val t0 = now()
        snd.prepare()
        val tPrep = now(); val cpuPrep = Proc.cpu()
        val manifest = snd.poll()!!
        val tOffer = now()
        s2r.add(manifest)
        rcv.receive(manifest)
        var tFirstData = 0L
        var idle = 0
        while (true) {
            var moved = false
            while (true) { val f = rcv.poll() ?: break; r2s.add(f); snd.receive(f); moved = true }
            while (true) {
                val f = snd.poll() ?: break
                if (s2r.add(f) == 3 && tFirstData == 0L) tFirstData = now()
                rcv.receive(f); moved = true
            }
            if (rcv.workAllEvents() > 0) moved = true
            if (snd.workAll() > 0) moved = true
            if (rcv.confirmedAt != 0L && snd.phase() == Phase.SENT_COMPLETE) break
            val rp = rcv.phase(); val sp = snd.phase()
            check(rp != Phase.FAILED && rp != Phase.ABANDONED && sp != Phase.FAILED && sp != Phase.ABANDONED) { "failed r=$rp s=$sp" }
            if (!moved && ++idle > 3) error("stalled r=$rp s=$sp")
        }
        val tConf = rcv.confirmedAt
        val cpu1 = Proc.cpu(); val gc1 = Proc.gc()
        val hwm = Proc.hwmKiB(); val heap = Proc.heapPeakMiB(); val live = Proc.heapAfterGcPeakMiB()
        val sha = rcv.outputSha()
        val ok = sha == snd.expected
        val terminal = mapOf("receiver" to rcv.phase().name, "sender" to snd.phase().name)
        snd.close(); rcv.close()
        work.deleteRecursively()
        check(ok) { "digest mismatch" }
        val allValid = if (rcv.allValidAt != 0L) rcv.allValidAt else rcv.verifiedAt
        val first = if (tFirstData != 0L) tFirstData else rcv.acceptedAt
        return linkedMapOf(
            "t" to linkedMapOf("prepare" to secs(t0, tPrep), "offer_to_accept" to secs(tOffer, rcv.acceptedAt),
                "accept_to_first_data" to secs(rcv.acceptedAt, first), "data_movement" to secs(first, allValid),
                "verify" to secs(allValid, rcv.verifiedAt), "offer_to_verified" to secs(tOffer, rcv.verifiedAt),
                "verified_to_confirmed" to secs(rcv.verifiedAt, tConf), "offer_to_confirmed" to secs(tOffer, tConf),
                "total" to secs(t0, tConf)),
            "cpu" to linkedMapOf("prepare_user" to cpuPrep[0] - cpu0[0], "prepare_sys" to cpuPrep[1] - cpu0[1],
                "total_user" to cpu1[0] - cpu0[0], "total_sys" to cpu1[1] - cpu0[1]),
            "mem" to linkedMapOf("rss_before_kib" to rss0, "peak_rss_kib" to hwm, "heap_peak_mib" to heap, "heap_after_gc_peak_mib" to live,
                "gc_count" to gc1.first - gc0.first, "gc_ms" to gc1.second - gc0.second),
            "s2r" to s2r.map(), "r2s" to r2s.map(), "digest_ok" to ok, "sha256" to sha, "terminal" to terminal,
        )
    }
}
