package tacr.bench

import tacr.core.ChunkLayout
import tacr.core.ChunkPass
import tacr.core.Crc32c
import tacr.core.FileSource
import tacr.core.Sha256
import tacr.sim.CrcForge
import tacr.store.DirectoryStorage
import tacr.store.FileStateStore
import tacr.v1.*
import java.io.File
import java.io.RandomAccessFile
import java.lang.management.ManagementFactory
import java.util.Random

/**
 * Benchmarks. Not part of `test`; run with `./gradlew bench -PbenchArgs="<dir> <MiB,...>"`.
 * Reports throughput of primitives and of a complete file-backed in-process
 * transfer (both engines, FileStateStore, DirectoryStorage, fsync per chunk),
 * with one forged same-CRC chunk to force exceptional recovery, plus wall,
 * CPU, peak heap and peak RSS (Linux VmHWM). Results depend on hardware.
 */
object Bench {
    private val threadMx = ManagementFactory.getThreadMXBean()

    private fun cpuMs() = threadMx.currentThreadCpuTime / 1_000_000
    private fun peakHeapMiB(): Double = ManagementFactory.getMemoryPoolMXBeans()
        .filter { it.type == java.lang.management.MemoryType.HEAP }.sumOf { it.peakUsage.used } / 1048576.0
    private fun rssHwmMiB(): String = runCatching {
        File("/proc/self/status").readLines().first { it.startsWith("VmHWM") }.split(Regex("\\s+"))[1].toLong() / 1024
    }.map { "$it MiB" }.getOrDefault("n/a")

    private fun mibs(bytes: Long, ns: Long) = "%.1f MiB/s".format(bytes / 1048576.0 / (ns / 1e9))

    @JvmStatic
    fun main(args: Array<String>) {
        val dir = File(args.getOrElse(0) { "build/bench" })
        val sizes = args.getOrElse(1) { "100" }.split(",").map { it.trim().toLong() }
        dir.mkdirs()
        val rt = Runtime.getRuntime()
        println("env: java=${System.getProperty("java.vm.name")} ${System.getProperty("java.runtime.version")} os=${System.getProperty("os.name")} ${System.getProperty("os.version")} arch=${System.getProperty("os.arch")} cpus=${rt.availableProcessors()} maxHeap=${rt.maxMemory() / 1048576} MiB")
        primitives()
        for (mib in sizes) transfer(dir, mib)
        println("process peak RSS (VmHWM): ${rssHwmMiB()}, peak heap pools: %.1f MiB".format(peakHeapMiB()))
    }

    private fun primitives() {
        val buf = ByteArray(64 * 1024).also { Random(1).nextBytes(it) }
        val total = 512L * 1048576
        repeat(2) { warm ->
            var t = System.nanoTime()
            val c = Crc32c()
            var n = 0L
            while (n < total) { c.update(buf, 0, buf.size); n += buf.size }
            val crcNs = System.nanoTime() - t
            t = System.nanoTime()
            val j = java.util.zip.CRC32C()
            n = 0
            while (n < total) { j.update(buf, 0, buf.size); n += buf.size }
            val jdkNs = System.nanoTime() - t
            check(c.value().toLong() and 0xFFFFFFFFL == j.value)
            t = System.nanoTime()
            val s = Sha256()
            n = 0
            while (n < total) { s.update(buf, 0, buf.size); n += buf.size }
            s.digest()
            val shaNs = System.nanoTime() - t
            if (warm == 1) {
                println("primitive (512 MiB in memory, 64 KiB updates): CRC-32C pure Kotlin ${mibs(total, crcNs)}; JDK CRC32C (reference only, not used by library) ${mibs(total, jdkNs)}; SHA-256 MessageDigest ${mibs(total, shaNs)}")
            }
        }
    }

    private fun makeSource(f: File, bytes: Long) {
        if (f.exists() && f.length() == bytes) return
        val rnd = Random(bytes)
        val buf = ByteArray(1 shl 20)
        RandomAccessFile(f, "rw").use { raf ->
            raf.setLength(0)
            var left = bytes
            while (left > 0) {
                rnd.nextBytes(buf)
                val n = minOf(left, buf.size.toLong()).toInt()
                raf.write(buf, 0, n)
                left -= n
            }
        }
    }

    private fun transfer(base: File, mib: Long) {
        val bytes = mib * 1048576
        val dir = File(base, "t$mib")
        dir.deleteRecursively()
        val src = File(base, "src").also { it.mkdirs() }
        val obj = File(src, "obj$mib.bin")
        makeSource(obj, bytes)
        // Profile: B = 1 MiB (default frame cap), C = B - 36 (largest chunk that fits)
        val b = 1L shl 20
        val c = b - 36
        // generic file pass costs (cold-ish: page cache may hold the file)
        val layout = ChunkLayout.of(bytes, c)
        val passBuf = ByteArray(64 * 1024)
        for ((label, crc, sha, whole) in listOf(
            listOf("restore revalidation readback (CRC only, D2R-12)", true, false, false),
            listOf("ordinary prepare (CRC list + whole SHA)", true, false, true),
            listOf("recovery list (CRC + per-chunk SHA + whole SHA)", true, true, true),
        ).map { Quad(it[0] as String, it[1] as Boolean, it[2] as Boolean, it[3] as Boolean) }) {
            FileSource(obj).let { s -> try {
                val t = System.nanoTime(); val cpu = cpuMs()
                val pass = ChunkPass(s, layout, null, crc, sha, whole, passBuf) { _, _, _ -> }
                while (!pass.step(1L shl 20)) {}
                println("file pass $mib MiB, $label: ${mibs(bytes, System.nanoTime() - t)}, cpu ${cpuMs() - cpu} ms")
                } finally { s.close() }
            }
        }

        val limits = EngineLimits()
        val s = TacrEngine.open(FileStateStore(File(dir, "s-state")), DirectoryStorage(src, File(dir, "s-out")), limits)
        val r = TacrEngine.open(FileStateStore(File(dir, "r-state")), DirectoryStorage(File(dir, "r-in"), File(dir, "r-out")), limits)
        val wall = System.nanoTime()
        val cpu0 = cpuMs()
        val sk = (s.send("peer", obj.name, c, b) as SendResult.Created).key
        val rk = TransferKey("peer", sk.transferId)
        var forged = false
        var dataFrames = 0L
        var frames = 0L
        while (!(s.status(sk)?.phase == Phase.SENT_COMPLETE && r.status(rk)?.phase == Phase.CONFIRMED)) {
            s.work(); r.work()
            var moved = true
            while (moved) {
                moved = false
                s.poll()?.let { o ->
                    moved = true; frames++
                    var f = o.frame
                    if (o.type == MessageType.DATA) {
                        dataFrames++
                        if (!forged && Wire.u32(f, 28) == 1L) {
                            forged = true
                            f = f.copyOf()
                            val bad = CrcForge.collide(f.copyOfRange(32, f.size - 4), Random(7))
                            System.arraycopy(bad, 0, f, 32, bad.size)
                        }
                    }
                    r.receive("peer", f).events.filterIsInstance<TacrEvent.OfferReceived>().forEach { e ->
                        check(r.accept(e.offer, "out$mib.bin") is AcceptResult.Accepted)
                    }
                }
                r.poll()?.let { o -> moved = true; frames++; s.receive("peer", o.frame) }
            }
            if (!s.hasWork() && !r.hasWork()) {
                // nothing in flight: application retry (no loss here, so this only follows phase changes)
                s.transfers().forEach { s.retry(it) }; r.transfers().forEach { r.retry(it) }
            }
        }
        val wallMs = (System.nanoTime() - wall) / 1_000_000
        val cpuMs = cpuMs() - cpu0
        val st = s.status(sk)!!
        s.close(); r.close()
        val out = File(dir, "r-out/out$mib.bin")
        val ok = out.length() == bytes && fileSha(out).contentEquals(fileSha(obj))
        println(
            "transfer $mib MiB file-backed (B=$b, C=$c, N=${layout.chunkCount}): wall $wallMs ms (${mibs(bytes, wallMs * 1_000_000)}), " +
                "engine-thread cpu $cpuMs ms, frames $frames, DATA $dataFrames (includes 1 repair), recovery passes ${st.completedRecoveryPasses}, " +
                "output identical=$ok, peak heap pools so far %.1f MiB".format(peakHeapMiB()),
        )
        check(ok && forged && st.completedRecoveryPasses == 1)
        dir.deleteRecursively()
    }

    private fun fileSha(f: File): ByteArray {
        val sha = Sha256()
        val buf = ByteArray(1 shl 20)
        f.inputStream().use { i -> while (true) { val n = i.read(buf); if (n < 0) break; sha.update(buf, 0, n) } }
        return sha.digest()
    }

    private data class Quad(val a: String, val b: Boolean, val c: Boolean, val d: Boolean)
}
