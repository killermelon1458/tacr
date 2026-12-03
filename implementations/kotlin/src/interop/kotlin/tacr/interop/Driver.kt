package tacr.interop

import tacr.store.DirectoryStorage
import tacr.store.FileStateStore
import tacr.v1.*
import java.io.BufferedReader
import java.io.File
import java.io.FileOutputStream
import java.io.InputStreamReader
import java.io.PrintStream
import java.io.RandomAccessFile
import java.util.Base64

/**
 * M6 endpoint driver, contract v1 (tacr-python implementations/interop/DRIVER.md).
 * Test code only. Tab-delimited commands on stdin, one response line on stdout.
 *
 * A thin adapter over the public [TacrEngine] API with the production
 * [FileStateStore] and [DirectoryStorage]. It makes no policy decisions (no
 * auto-accept, retry, step or expiry) and never parses or rewrites a frame:
 * IN bytes go to `receive` unchanged and PULL returns `poll` bytes unchanged.
 * Nothing runs between commands.
 *
 * Launch: `java -jar tacr-interop-driver.jar ROOT [--frame N] [--max-object N]`.
 * Layout under ROOT: `state/` (engine records), `source/` (sender files),
 * `destination/` (receiver objects), `export/` (OUTPUT copies).
 */
public fun main(args: Array<String>) {
    var root: File? = null
    var frame = 65536L
    var maxObject: Long? = null
    var i = 0
    while (i < args.size) {
        when (val a = args[i]) {
            "--frame" -> frame = args.getOrNull(++i)?.toLongOrNull() ?: usage()
            "--max-object" -> maxObject = args.getOrNull(++i)?.toLongOrNull() ?: usage()
            else -> if (root == null && !a.startsWith("--")) root = File(a) else usage()
        }
        i++
    }
    val out = PrintStream(FileOutputStream(java.io.FileDescriptor.out), false, "UTF-8")
    System.setOut(System.err) // stdout carries protocol responses only
    val driver = Driver(root ?: usage(), frame, maxObject)
    out.print("READY\t1\n"); out.flush()
    val input = BufferedReader(InputStreamReader(System.`in`, Charsets.UTF_8), 1 shl 16)
    while (true) {
        val line = input.readLine() ?: break
        val fields = line.split('\t')
        val response = driver.handle(fields)
        out.print(response.joinToString("\t")); out.print('\n'); out.flush()
        if (fields[0] == "CLOSE") break
    }
    // EOF without CLOSE: exit without an orderly close; the next open revalidates.
}

private fun usage(): Nothing {
    System.err.println("usage: kotlin-driver ROOT [--frame N] [--max-object N]")
    kotlin.system.exitProcess(2)
}

internal class Refused(val reason: String) : Exception(reason)

internal class Driver(root: File, frameCap: Long, maxObject: Long?) {
    private val sourceDir = File(root, "source")
    private val destDir = File(root, "destination")
    private val exportDir = File(root, "export")
    private val resolver: DirectoryStorage
    private var limits: EngineLimits
    private val engine: TacrEngine
    /**
     * Offer handles of this incarnation, never reused within the process. Retired
     * handles stay mapped so a stale ACCEPT/REJECT reaches the engine's own check.
     */
    private val offers = HashMap<String, PendingOffer>()
    private var handleCount = 0L
    /** REQUEST_MANIFEST frames from SOLICIT (the engine keeps no state for solicitations). */
    private val solicitations = ArrayDeque<Pair<String, ByteArray>>()
    private var solicitTurn = false
    @Volatile private var armed: CutPoint? = null
    @Volatile private var armedSkip = 0

    init {
        for (d in listOf(root, sourceDir, destDir, exportDir)) d.mkdirs()
        limits = EngineLimits(maxFrameBytes = frameCap, maxObjectLength = maxObject ?: (1L shl 33))
        resolver = DirectoryStorage(sourceDir, destDir)
        engine = TacrEngine.open(FileStateStore(File(root, "state")), resolver, limits, FaultHook { point, key, detail ->
            if (armed == point) {
                if (armedSkip > 0) armedSkip-- else {
                    System.err.println("ARM: killing at $point $key $detail"); System.err.flush()
                    killSelf()
                }
            }
        })
        System.err.println("driver open root=$root previousClean=${engine.previousSessionClean} transfers=${engine.transfers().size} limits=$limits")
    }

    fun handle(f: List<String>): List<String> = try {
        listOf("OK") + op(f[0], f.drop(1))
    } catch (e: Refused) {
        listOf("ERR", e.reason)
    } catch (e: IllegalArgumentException) {
        System.err.println("bad request: $e"); listOf("ERR", "INVALID_ARGUMENT")
    } catch (e: IndexOutOfBoundsException) {
        System.err.println("bad request: $e"); listOf("ERR", "INVALID_ARGUMENT")
    } catch (e: java.io.IOException) {
        System.err.println("driver I/O: $e"); listOf("ERR", "IO")
    }

    private fun op(name: String, a: List<String>): List<String> = when (name) {
        "SEND" -> {
            val id = if (a[1] == "-") null else TransferId.fromHex(a[1])
            when (val r = engine.send(a[0], a[2], a[3].toLong(), a[4].toLong(), id)) {
                is SendResult.Created -> listOf(r.key.transferId.toString())
                is SendResult.Refused -> refuse(r.reason.name, r.detail)
            }
        }
        "IN" -> {
            val r = engine.receive(a[0], Base64.getDecoder().decode(a[1]))
            var handle = "-"
            var diagnostic = r.violation?.name ?: "-"
            for (e in r.events) when (e) {
                is TacrEvent.OfferReceived -> { handle = "o${++handleCount}"; offers[handle] = e.offer }
                is TacrEvent.OfferConflict -> if (diagnostic == "-") diagnostic = "OFFER_CONFLICT"
                else -> {}
            }
            listOf(handle, diagnostic)
        }
        "ACCEPT" -> {
            val o = offers[a[0]] ?: refuse("STALE_OFFER", "unknown handle")
            // Policy-free admission: the harness requests data explicitly (RETRY), as with Python.
            when (val r = engine.accept(o, a[1], requestMissing = false)) {
                is AcceptResult.Accepted -> emptyList()
                is AcceptResult.Refused -> refuse(r.reason.name, r.detail)
            }
        }
        "REJECT" -> {
            val o = offers[a[0]] ?: refuse("STALE_OFFER", "unknown handle")
            if (!engine.reject(o)) refuse("STALE_OFFER", "retired")
            emptyList()
        }
        "SOLICIT" -> {
            solicitations.addLast(a[0] to engine.requestManifest(TransferId.fromHex(a[1])))
            emptyList()
        }
        "STEP" -> {
            if (!engine.hasWork()) listOf("0")
            else {
                val w = engine.work()
                listOf(if (w.bytesProcessed > 0 || w.events.isNotEmpty() || w.moreWork) "1" else "0")
            }
        }
        "PULL" -> pull(a.getOrNull(0))
        "STATUS" -> status(key(a))
        "MISSING" -> {
            val k = key(a)
            if (engine.status(k) == null) refuse("NOT_FOUND", "$k")
            listOf(engine.missing(k).joinToString(",").ifEmpty { "-" })
        }
        "RETRY" -> {
            val sel = when (val s = a[2]) { "*" -> null; "-" -> emptyList(); else -> s.split(',').map { it.toInt() } }
            if (!engine.retry(key(a), sel)) refuse("WRONG_STATE", "retry")
            emptyList()
        }
        "RESUME" -> { if (!engine.resume(key(a))) refuse("WRONG_STATE", "resume"); emptyList() }
        "CANCEL" -> { if (!engine.cancel(key(a))) refuse("WRONG_STATE", "cancel"); emptyList() }
        "EXPIRE" -> { if (!engine.expire(key(a))) refuse("WRONG_STATE", "expire"); emptyList() }
        "PURGE" -> {
            val k = key(a)
            val ref = engine.status(k)?.let { if (it.role == Role.RECEIVER) it.storageRef else null }
            if (!engine.purge(k)) refuse("WRONG_STATE", "purge")
            // Explicit purge may discard output (application-owned destination).
            if (ref != null) resolver.destinationFile(ref).delete()
            emptyList()
        }
        "OUTPUT" -> output(key(a), a[2])
        // Sender's currently eligible DATA bitmap (test-only observation, no handoff).
        "PENDING" -> {
            val st = engine.status(key(a)) ?: refuse("NOT_FOUND", "pending")
            if (st.role != Role.SENDER || st.phase != Phase.OFFERED) refuse("WRONG_STATE", "pending")
            listOf(engine.pendingData(key(a)).joinToString(",").ifEmpty { "-" })
        }
        // Completed full recovery-generation passes for a sender in this incarnation (public status field).
        "PASSES" -> {
            val st = engine.status(key(a)) ?: refuse("NOT_FOUND", "passes")
            if (st.role != Role.SENDER) refuse("WRONG_STATE", "passes: not a sender")
            listOf(st.completedRecoveryPasses.toString())
        }
        "LIMITS" -> {
            limits = limits.copy(maxFrameBytes = a[0].toLong(), maxObjectLength = a[1].toLong())
            engine.updateLimits(limits)
            emptyList()
        }
        "ARM" -> {
            armedSkip = a.getOrNull(1)?.toInt()?.also { require(it >= 0) } ?: 0
            armed = when (a[0]) {
                "after_bytes_before_progress" -> CutPoint.CHUNK_DURABLE
                "before_repair_checkpoint" -> CutPoint.SCAN_CHECKPOINT
                else -> CutPoint.values().firstOrNull { it.name == a[0] } ?: refuse("UNKNOWN_CUT", a[0])
            }
            emptyList()
        }
        "DAMAGE" -> damage(key(a), a[2].toLong(), Base64.getDecoder().decode(a[3]))
        "CLOSE" -> { engine.close(); emptyList() }
        else -> refuse("UNSUPPORTED", name)
    }

    private fun pull(context: String?): List<String> {
        val ctx = context?.takeIf { it != "-" }
        fun solicitation(): List<String>? {
            val it = solicitations.iterator()
            while (it.hasNext()) {
                val (c, f) = it.next()
                if (ctx == null || c == ctx) { it.remove(); return listOf(c, b64(f)) }
            }
            return null
        }
        // Alternate solicitations and engine output so neither starves.
        solicitTurn = !solicitTurn
        if (solicitTurn) solicitation()?.let { return it }
        engine.poll(ctx)?.let { return listOf(it.key.context, b64(it.frame)) }
        return solicitation() ?: listOf("-")
    }

    private fun status(k: TransferKey): List<String> {
        val s = engine.status(k) ?: return listOf("-")
        val paused = when {
            s.restoring -> "RESTORE"
            s.paused == PauseCause.RESOURCES -> "RESOURCES"
            s.paused == PauseCause.IO -> "IO"
            else -> "-"
        }
        val terminal = s.phase == Phase.FAILED || s.phase == Phase.ABANDONED
        return listOf(
            s.phase.name, paused,
            if (s.restoring) "-" else s.validatedCount.toString(),
            s.chunkCount.toString(), s.budget.toString(), s.progressSequence.toString(),
            if (s.verified) "1" else "0", if (s.confirmed) "1" else "0",
            if (terminal) s.reason?.name ?: "-" else "-",
            if (s.releaseEligible) "1" else "0",
        )
    }

    private fun output(k: TransferKey, filename: String): List<String> {
        val s = engine.status(k) ?: return listOf("-")
        if (s.role != Role.RECEIVER || !s.phase.isVerified) return listOf("-")
        val src = engine.openVerifiedOutput(k)
        try {
            FileOutputStream(File(exportDir, safeName(filename))).use { fo ->
                val buf = ByteArray(1 shl 16)
                var pos = 0L
                while (pos < src.length) {
                    val n = minOf(buf.size.toLong(), src.length - pos).toInt()
                    src.readFully(pos, buf, 0, n)
                    fo.write(buf, 0, n); pos += n
                }
            }
            return listOf(src.length.toString())
        } finally {
            src.close()
        }
    }

    /** Deliberate destination damage below the engine (fixture `damage`); fsynced. */
    private fun damage(k: TransferKey, offset: Long, raw: ByteArray): List<String> {
        val s = engine.status(k) ?: refuse("NOT_FOUND", "$k")
        if (s.role != Role.RECEIVER) refuse("WRONG_STATE", "not a receiver")
        val ref = s.storageRef ?: refuse("NOT_FOUND", "no destination")
        RandomAccessFile(resolver.destinationFile(ref), "rw").use { f ->
            require(offset >= 0 && offset + raw.size <= f.length())
            f.seek(offset); f.write(raw); f.fd.sync()
        }
        return emptyList()
    }

    private fun key(a: List<String>): TransferKey = TransferKey(a[0], TransferId.fromHex(a[1]))

    private fun safeName(n: String): String {
        require(n.isNotEmpty() && n != "." && n != ".." && n.all { it.isLetterOrDigit() && it.code < 128 || it in "._-" })
        return n
    }

    private fun refuse(reason: String, detail: String): Nothing {
        System.err.println("refused: $reason ($detail)")
        throw Refused(reason)
    }

    private fun b64(b: ByteArray): String = Base64.getEncoder().encodeToString(b)

    /** SIGKILL this JVM at an armed durable boundary (no shutdown hooks, no flush). */
    private fun killSelf(): Nothing {
        try {
            ProcessBuilder("kill", "-9", ProcessHandle.current().pid().toString()).start().waitFor()
        } catch (_: Exception) {
        }
        Runtime.getRuntime().halt(137)
        throw IllegalStateException("unreachable")
    }
}
