package tacrbench

import tacr.v1.Phase
import java.io.File
import java.net.InetSocketAddress
import java.net.StandardProtocolFamily
import java.net.StandardSocketOptions
import java.net.UnixDomainSocketAddress
import java.nio.ByteBuffer
import java.nio.channels.ServerSocketChannel
import java.nio.channels.SocketChannel
import java.nio.file.Files
import java.nio.file.Path
import java.util.ArrayDeque
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

/**
 * Benchmark transport adapter (not part of TACR): u32 big-endian length || frame over a
 * stream socket (TCP or Unix-domain). A reader thread parses records into a queue; the
 * engine thread coalesces writes. Identical framing to the Python peer.
 */
class Link(private val ch: SocketChannel, private val maxFrame: Long) {
    private val lock = ReentrantLock()
    private val ready = lock.newCondition()
    private val drained = lock.newCondition()
    private val q = ArrayDeque<ByteArray>()
    // Bounded receive queue: when the consumer falls behind, stop reading so socket flow control pushes back on
    // the peer instead of buffering an unbounded backlog in this process.
    private var qBytes = 0L
    private val qCap = maxOf(8L shl 20, 4 * maxFrame)
    @Volatile var eof = false
    @Volatile var error: String? = null
    @Volatile var rxBytes = 0L
    var txBytes = 0L
    private var out = ByteBuffer.allocate(1 shl 20)
    private val hdr = ByteBuffer.allocate(4)

    fun start() = Thread(::reader, "link-reader").apply { isDaemon = true; start() }

    private fun reader() {
        var buf = ByteBuffer.allocate(1 shl 22)
        try {
            while (true) {
                lock.withLock { while (qBytes >= qCap) drained.await(500, TimeUnit.MILLISECONDS) }
                val n = ch.read(buf)
                if (n < 0) break
                rxBytes += n
                buf.flip()
                val batch = ArrayList<ByteArray>()
                while (buf.remaining() >= 4) {
                    val len = buf.getInt(buf.position()).toLong() and 0xFFFFFFFFL
                    require(len <= maxFrame + 65536) { "record length $len exceeds limit" }
                    if (buf.remaining() - 4 < len) {
                        if (len + 4 > buf.capacity()) {
                            val bigger = ByteBuffer.allocate((len + 4).toInt())
                            bigger.put(buf); buf = bigger; buf.flip()
                        }
                        break
                    }
                    buf.position(buf.position() + 4)
                    val f = ByteArray(len.toInt())
                    buf.get(f)
                    batch.add(f)
                }
                buf.compact()
                if (batch.isNotEmpty()) lock.withLock { q.addAll(batch); qBytes += batch.sumOf { it.size.toLong() }; ready.signal() }
            }
        } catch (e: Exception) {
            error = e.toString()
        }
        lock.withLock { eof = true; ready.signal() }
    }

    fun take(timeoutMs: Long): List<ByteArray> = lock.withLock {
        if (q.isEmpty() && !eof && timeoutMs > 0) ready.await(timeoutMs, TimeUnit.MILLISECONDS)
        if (q.isEmpty()) emptyList() else ArrayList(q).also { q.clear(); qBytes = 0; drained.signalAll() }
    }

    fun pushFront(items: List<ByteArray>) = lock.withLock { for (i in items.indices.reversed()) q.addFirst(items[i]) }

    /** TACR frames only: a JSON control record ('{', never the "TACR" magic) ends the batch and is pushed back for the barrier. */
    fun takeTacr(timeoutMs: Long): List<ByteArray> {
        val got = take(timeoutMs)
        val i = got.indexOfFirst { it.isNotEmpty() && it[0] == '{'.code.toByte() }
        if (i < 0) return got
        pushFront(got.subList(i, got.size))
        return got.subList(0, i)
    }

    /** One record; any records that follow stay queued (e.g. the peer's barrier record). */
    fun takeOne(): ByteArray {
        while (true) {
            val got = take(50)
            if (got.isNotEmpty()) { if (got.size > 1) pushFront(got.subList(1, got.size)); return got[0] }
            check(!eof) { "eof" }
        }
    }

    fun await(timeoutMs: Long) = lock.withLock {
        if (q.isEmpty() && !eof) ready.await(timeoutMs, TimeUnit.MILLISECONDS)
    }

    fun queue(f: ByteArray) {
        if (out.remaining() < 4 + f.size) flush()
        if (4 + f.size > out.capacity()) {
            hdr.clear(); hdr.putInt(f.size); hdr.flip()
            writeFully(hdr); writeFully(ByteBuffer.wrap(f))
            txBytes += 4L + f.size
            return
        }
        out.putInt(f.size); out.put(f)
    }

    fun flush() {
        if (out.position() == 0) return
        out.flip(); txBytes += out.remaining(); writeFully(out); out.clear()
    }

    private fun writeFully(b: ByteBuffer) { while (b.hasRemaining()) ch.write(b) }

    fun shutdownOutput() = runCatching { ch.shutdownOutput() }

    companion object {
        fun open(listen: String?, connect: String?, timeoutS: Double): SocketChannel {
            val spec = listen ?: connect!!
            val unix = spec.startsWith("unix:")
            val addr = if (unix) UnixDomainSocketAddress.of(spec.substring(5)) else {
                val i = spec.lastIndexOf(':'); InetSocketAddress(spec.substring(0, i), spec.substring(i + 1).toInt())
            }
            var ch: SocketChannel
            if (listen != null) {
                if (unix) Files.deleteIfExists(Path.of(spec.substring(5)))
                val srv = if (unix) ServerSocketChannel.open(StandardProtocolFamily.UNIX) else ServerSocketChannel.open()
                if (!unix) srv.setOption(StandardSocketOptions.SO_REUSEADDR, true)
                srv.bind(addr, 1)
                ch = srv.accept()
                srv.close()
                if (unix) Files.deleteIfExists(Path.of(spec.substring(5)))
            } else {
                val deadline = System.nanoTime() + (timeoutS * 1e9).toLong()
                while (true) {
                    val c = if (unix) SocketChannel.open(StandardProtocolFamily.UNIX) else SocketChannel.open()
                    try { c.connect(addr); ch = c; break } catch (e: java.io.IOException) {
                        c.close(); if (System.nanoTime() > deadline) throw e; Thread.sleep(50)
                    }
                }
            }
            if (!unix) ch.setOption(StandardSocketOptions.TCP_NODELAY, true)
            return ch
        }
    }
}

object Peer {
    fun run(a: Args) {
        val role = a.str("role"); val engineKind = a.str("engine", "tacr")
        val l = a.long("length"); val c = a.long("chunk"); val b = a.long("budget")
        val storage = a.str("storage", "memory"); val cache = a.str("cache", "warm")
        val dataDir = File(a.str("data-dir")); val workDir = File(a.str("work-dir"))
        val runId = a.str("run-id"); val out = a.opt("out")
        val retryAfter = a.dbl("retry-after", 10.0)
        if (engineKind == "tacr") Geometry.valid(l, c, b)?.let { error("invalid layout: $it") }
        val reps = a.long("reps", 1).toInt(); val warm = a.long("warmup", 0).toInt()
        val limits = limitsFor(l, c, b)
        val ch = Link.open(a.opt("listen"), a.opt("connect"), a.dbl("accept-timeout", 120.0))
        val link = Link(ch, b); link.start()
        val mine = linkedMapOf<String, Any?>("run_id" to runId, "L" to l, "C" to c, "B" to b, "engine" to engineKind,
            "impl" to "kotlin", "role" to role, "reps" to reps, "warmup" to warm)
        val theirs = hello(link, mine)
        val lib = if (engineKind == "tacr") Proc.library() else null
        val tags = a.all("tag").associate { it.substringBefore('=') to it.substringAfter('=') }
        for (rep in 0 until warm + reps) {
            val work = File(workDir, "peer-$role-$runId-$rep").also { it.deleteRecursively() }
            // Engines are built before the timed section of each repetition.
            val sender = if (engineKind == "tacr" && role == "sender") KSender(storage, work, dataDir, l, c, b, limits, cache) else null
            val receiver = if (engineKind == "tacr" && role == "receiver") KReceiver(storage, work, limits, longArrayOf(l, c, b)) else null
            val tx = FrameStats(); val rx = FrameStats()
            val tx0 = link.txBytes; val rx0 = link.rxBytes
            val m: Map<String, Any?> = when {
                engineKind == "null" -> runNull(role, l, c, link, tx, rx)
                sender != null -> runSender(sender, link, tx, rx, retryAfter)
                else -> runReceiver(receiver!!, link, tx, rx, retryAfter)
            }
            sender?.close(); receiver?.close()
            work.deleteRecursively()
            barrier(link, rep)
            val rec = linkedMapOf<String, Any?>("run_id" to runId, "role" to role, "impl" to "kotlin", "peer_impl" to theirs["impl"],
                "engine" to engineKind, "storage" to storage, "cache" to cache, "endpoint" to (a.opt("listen") ?: a.opt("connect")),
                "L" to l, "C" to c, "B" to b, "N" to Geometry.chunkCount(l, c), "rep" to rep, "warmup" to (rep < warm),
                "m" to m, "tx" to tx.map(), "rx" to rx.map(),
                "link_bytes" to mapOf("tx" to link.txBytes - tx0, "rx" to link.rxBytes - rx0), "host" to Proc.host(), "tags" to tags)
            if (lib != null) rec["lib"] = lib
            Json.emit(out, rec)
        }
        link.shutdownOutput()
        val deadline = System.nanoTime() + 30_000_000_000L
        while (!link.eof && System.nanoTime() < deadline) link.take(100)
        ch.close()
    }

    private fun barrier(link: Link, rep: Int) {
        link.queue("{\"rep_done\": $rep}".toByteArray()); link.flush()
        val deadline = System.nanoTime() + 600_000_000_000L
        while (System.nanoTime() < deadline) {
            val got = link.take(500)
            for ((i, f) in got.withIndex()) {
                if (f.isNotEmpty() && f[0] == '{'.code.toByte() && Regex("\"rep_done\"\\s*:\\s*$rep\\b").containsMatchIn(String(f))) {
                    if (i + 1 < got.size) link.pushFront(got.subList(i + 1, got.size))
                    return
                }
            }
            check(!link.eof) { "peer closed at barrier (${link.error})" }
        }
        error("barrier timeout")
    }

    private fun hello(link: Link, mine: Map<String, Any?>): Map<String, String> {
        link.queue(Json.write(mine).toByteArray()); link.flush()
        val deadline = System.nanoTime() + 60_000_000_000L
        while (System.nanoTime() < deadline) {
            val got = link.take(500)
            if (got.isNotEmpty()) {
                if (got.size > 1) link.pushFront(got.subList(1, got.size))
                val text = String(got[0])
                val theirs = Regex("\"([a-zA-Z_]+)\"\\s*:\\s*\"?([^,\"}]*)\"?").findAll(text).associate { it.groupValues[1] to it.groupValues[2] }
                for (k in listOf("run_id", "L", "C", "B", "engine", "reps", "warmup")) require(theirs[k] == mine[k].toString()) { "hello mismatch on $k: ${theirs[k]} != ${mine[k]}" }
                return theirs
            }
            if (link.eof) error("peer closed before hello (${link.error})")
        }
        error("hello timeout")
    }

    private fun runSender(s: KSender, link: Link, tx: FrameStats, rx: FrameStats, retryAfter: Double): Map<String, Any?> {
        System.gc(); Proc.resetHwm(); Proc.resetHeapPeaks()
        val gc0 = Proc.gc()
        val cpu0 = Proc.cpu(); val t0 = now()
        s.prepare()
        val tPrep = now(); val cpu1 = Proc.cpu()
        val f0 = s.poll()!!; tx.add(f0); link.queue(f0); link.flush()
        val tOffer = now()
        var last = now(); var retries = 0
        while (true) {
            val got = link.takeTacr(0)
            for (f in got) { rx.add(f); s.receive(f) }
            var produced = 0
            while (true) { val f = s.poll() ?: break; tx.add(f); link.queue(f); produced++ }
            link.flush()
            s.workAll()
            val ph = s.phase()
            if (ph == Phase.SENT_COMPLETE) {
                while (true) { val f = s.poll() ?: break; tx.add(f); link.queue(f) }
                link.flush(); break
            }
            check(ph != Phase.FAILED && ph != Phase.ABANDONED) { "sender failed: $ph" }
            if (got.isNotEmpty() || produced > 0) { last = now(); continue }
            check(!link.eof) { "peer closed early (${link.error})" }
            if (secs(last, now()) > retryAfter) { s.retry(); retries++; last = now() }
            link.await(2)
        }
        val tDone = now(); val cpu2 = Proc.cpu(); val gc1 = Proc.gc()
        return linkedMapOf("prepare" to secs(t0, tPrep), "offer_to_sent_complete" to secs(tOffer, tDone), "total" to secs(t0, tDone),
            "retries" to retries, "terminal" to s.phase().name, "expected_sha256" to s.expected,
            "cpu" to mapOf("prepare_user" to cpu1[0] - cpu0[0], "prepare_sys" to cpu1[1] - cpu0[1],
                "transfer_user" to cpu2[0] - cpu1[0], "transfer_sys" to cpu2[1] - cpu1[1]),
            "peak_rss_kib" to Proc.hwmKiB(), "heap_peak_mib" to Proc.heapPeakMiB(), "heap_after_gc_peak_mib" to Proc.heapAfterGcPeakMiB(),
            "gc_count" to gc1.first - gc0.first, "gc_ms" to gc1.second - gc0.second)
    }

    private fun runReceiver(r: KReceiver, link: Link, tx: FrameStats, rx: FrameStats, retryAfter: Double): Map<String, Any?> {
        System.gc(); Proc.resetHwm(); Proc.resetHeapPeaks()
        val gc0 = Proc.gc()
        var cpu0: DoubleArray? = null
        var tFirst = 0L
        var last = now(); var retries = 0
        while (true) {
            val got = link.takeTacr(if (r.key == null) 50 else 0)
            for (f in got) {
                if (rx.add(f) == 3 && tFirst == 0L) tFirst = now()
                r.receive(f)
                if (cpu0 == null && r.key != null) cpu0 = Proc.cpu()
            }
            if (r.key == null) { check(!link.eof) { "no offer (${link.error})" }; continue }
            val steps = r.workAllEvents()
            var produced = 0
            while (true) { val f = r.poll() ?: break; tx.add(f); link.queue(f); produced++ }
            link.flush()
            if (r.confirmedAt != 0L) break
            val ph = r.phase()
            check(ph != Phase.FAILED && ph != Phase.ABANDONED) { "receiver failed: $ph" }
            if (got.isNotEmpty() || produced > 0 || steps > 0) { last = now(); continue }
            check(!link.eof) { "peer closed early (${link.error})" }
            if (secs(last, now()) > retryAfter) { r.retry(); retries++; last = now() }
            link.await(2)
        }
        val cpu1 = Proc.cpu(); val gc1 = Proc.gc()
        val sha = r.outputSha()
        val allValid = if (r.allValidAt != 0L) r.allValidAt else r.verifiedAt
        val first = if (tFirst != 0L) tFirst else r.acceptedAt
        return linkedMapOf("offer_to_accept" to secs(r.offeredAt, r.acceptedAt), "accept_to_first_data" to secs(r.acceptedAt, first),
            "data_movement" to secs(first, allValid), "verify" to secs(allValid, r.verifiedAt),
            "offer_to_verified" to secs(r.offeredAt, r.verifiedAt), "verified_to_confirmed" to secs(r.verifiedAt, r.confirmedAt),
            "offer_to_confirmed" to secs(r.offeredAt, r.confirmedAt), "retries" to retries, "terminal" to r.phase().name, "sha256" to sha,
            "cpu" to mapOf("transfer_user" to cpu1[0] - cpu0!![0], "transfer_sys" to cpu1[1] - cpu0[1]),
            "peak_rss_kib" to Proc.hwmKiB(), "heap_peak_mib" to Proc.heapPeakMiB(), "heap_after_gc_peak_mib" to Proc.heapAfterGcPeakMiB(),
            "gc_count" to gc1.first - gc0.first, "gc_ms" to gc1.second - gc0.second)
    }

    /** Adapter ceiling: same record sizes/counts as DATA, no TACR work. */
    private fun runNull(role: String, l: Long, c: Long, link: Link, tx: FrameStats, rx: FrameStats): Map<String, Any?> {
        val n = Geometry.chunkCount(l, c)
        val full = ByteArray((c + 36).toInt()).also { "TACR".toByteArray().copyInto(it); it[4] = 1; it[5] = 3 }
        val lastLen = (minOf(c, l - (n - 1) * c) + 36).toInt()
        val last = full.copyOf(lastLen)
        val cpu0 = Proc.cpu()
        val m = linkedMapOf<String, Any?>()
        if (role == "sender") {
            link.takeOne()
            val t0 = now()
            for (i in 0 until n) { val f = if (i < n - 1) full else last; tx.frames++; tx.bytes += f.size; link.queue(f) }
            link.flush()
            link.takeOne()
            m["first_to_last"] = secs(t0, now())
        } else {
            link.queue("TACR\u0001\u0004req".toByteArray()); link.flush()
            var got = 0L; var tFirst = 0L
            while (got < n) {
                val items = link.take(50)
                if (items.isNotEmpty() && tFirst == 0L) tFirst = now()
                for (f in items) { rx.frames++; rx.bytes += f.size }
                got += items.size
                if (items.isEmpty()) check(!link.eof)
            }
            val tLast = now()
            link.queue("TACR\u0001\u0008done".toByteArray()); link.flush()
            m["first_to_last"] = secs(tFirst, tLast)
        }
        val cpu1 = Proc.cpu()
        m["cpu"] = mapOf("transfer_user" to cpu1[0] - cpu0[0], "transfer_sys" to cpu1[1] - cpu0[1])
        m["peak_rss_kib"] = Proc.hwmKiB()
        return m
    }
}
