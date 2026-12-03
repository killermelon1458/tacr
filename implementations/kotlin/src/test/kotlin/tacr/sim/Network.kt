package tacr.sim

import tacr.core.ByteSource
import tacr.core.ChunkBitmap
import tacr.core.Sha256
import tacr.v1.*
import java.util.Random

/** Per-direction fault model applied to frames of [types]. */
data class Faults(
    val loss: Double = 0.0,
    val dup: Double = 0.0,
    val reorder: Double = 0.0,
    val corrupt: Double = 0.0,
    val types: Set<MessageType> = MessageType.values().toSet(),
    /** Deterministic: always drop / corrupt the first k frames of each faulted type. */
    val dropFirst: Int = 0,
    val corruptFirst: Int = 0,
) {
    companion object { val NONE = Faults() }
}

/** One-way message channel delivering whole frames, possibly lost, duplicated, reordered or corrupted. */
class Link(val rnd: Random, var faults: Faults = Faults.NONE) {
    val queue = ArrayList<ByteArray>()
    var sent = 0
    var dropped = 0

    val perType = HashMap<MessageType, Int>()

    /** Optional transformation of frames in flight (e.g. same-CRC chunk substitution). */
    var mutator: ((ByteArray, MessageType) -> ByteArray)? = null

    fun send(original: ByteArray, type: MessageType) {
        val frame = mutator?.invoke(original, type) ?: original
        sent++
        val f = faults
        val applies = type in f.types
        val ordinal = perType.merge(type, 1, Int::plus)!!
        if (applies && (ordinal <= f.dropFirst || rnd.nextDouble() < f.loss)) { dropped++; return }
        var bytes = frame
        if (applies && (ordinal <= f.corruptFirst || rnd.nextDouble() < f.corrupt)) {
            bytes = frame.copyOf()
            val bit = rnd.nextInt(bytes.size * 8)
            bytes[bit / 8] = (bytes[bit / 8].toInt() xor (1 shl (bit % 8))).toByte()
        }
        val copies = if (applies && rnd.nextDouble() < f.dup) 2 else 1
        repeat(copies) {
            if (applies && queue.isNotEmpty() && rnd.nextDouble() < f.reorder) queue.add(rnd.nextInt(queue.size + 1), bytes)
            else queue.add(bytes)
        }
    }

    fun take(): ByteArray? = if (queue.isEmpty()) null else queue.removeAt(0)
}

enum class Selection { ALL, ONE_AT_A_TIME, RANDOM_SUBSETS }

/**
 * A simulated application around one engine: routes frames by context,
 * auto-accepts offers, retries on a fixed tick interval, runs bounded work,
 * and checks the protocol invariants observable at its boundary.
 */
class Node(
    val name: String,
    val ep: Endpoint,
    val rnd: Random,
    var selection: Selection = Selection.ALL,
    var retryInterval: Int = 20,
    var pullsPerTick: Int = 4,
    var workPerTick: Long = 4096,
    var autoAccept: Boolean = true,
) {
    val engine get() = ep.engine
    /** context -> outgoing link. */
    val routes = HashMap<String, Link>()
    /** Outstanding request bits per sender transfer: DATA may only follow a valid request bit. */
    val outstanding = HashMap<TransferKey, ChunkBitmap>()
    val violations = HashMap<Violation, Int>()
    val verifiedSeen = HashSet<TransferKey>()
    var expectedOutputs = HashMap<TransferKey, ByteArray>()
    var dataBeforeRequest = 0
    var framesOut = 0

    fun receive(context: String, frame: ByteArray, events: MutableList<TacrEvent> = ArrayList()) {
        if (ep.crashed) return
        try {
            receiveInner(context, frame, events)
        } catch (c: SimulatedCrash) {
            ep.crashed = true
        }
    }

    private fun receiveInner(context: String, frame: ByteArray, events: MutableList<TacrEvent>) {
        val r = engine.receive(context, frame)
        r.violation?.let { violations.merge(it, 1, Int::plus) }
        if (r.violation == null && r.key != null && frame.size >= 6 && frame[5].toInt() == MessageType.REQUEST_DATA.code) {
            val st = engine.status(r.key)
            if (st != null && st.phase == Phase.OFFERED) {
                val bm = ChunkBitmap.fromBytes(st.chunkCount, frame, 28, frame.size - 32)!!
                outstanding.getOrPut(r.key) { ChunkBitmap(st.chunkCount) }.or(bm)
            }
        }
        events += r.events
        for (e in r.events) if (e is TacrEvent.OfferReceived && autoAccept) {
            engine.accept(e.offer, ep.destRef(e.offer.key), requestMissing = selection == Selection.ALL)
        }
    }

    fun tick(tick: Int) {
        if (ep.crashed) return
        try {
            tickInner(tick)
        } catch (c: SimulatedCrash) {
            ep.crashed = true
        }
    }

    private fun tickInner(tick: Int) {
        engine.work(workPerTick)
        repeat(pullsPerTick) {
            val o = engine.poll() ?: return@repeat
            framesOut++
            if (o.type == MessageType.DATA) {
                val idx = ((o.frame[28].toInt() and 0xFF) shl 24) or ((o.frame[29].toInt() and 0xFF) shl 16) or
                    ((o.frame[30].toInt() and 0xFF) shl 8) or (o.frame[31].toInt() and 0xFF)
                val bits = outstanding[o.key]
                if (bits == null || !bits[idx]) dataBeforeRequest++ else bits.clear(idx)
            }
            routes[o.key.context]!!.send(o.frame, o.type)
        }
        if (tick % retryInterval == retryInterval - 1) retryAll()
        checkVerified()
    }

    fun retryAll() {
        for (k in engine.transfers()) {
            val st = engine.status(k) ?: continue
            if (st.paused != null) continue
            when (st.phase) {
                Phase.RECEIVING, Phase.REPAIR -> {
                    val missing = engine.missing(k)
                    when (selection) {
                        Selection.ALL -> engine.retry(k)
                        Selection.ONE_AT_A_TIME -> if (missing.isNotEmpty()) engine.request(k, listOf(missing[0]))
                        Selection.RANDOM_SUBSETS -> if (missing.isNotEmpty()) {
                            val pick = missing.filter { rnd.nextInt(3) == 0 }.ifEmpty { listOf(missing[rnd.nextInt(missing.size)]) }
                            engine.request(k, pick)
                        }
                    }
                }
                Phase.OFFERED, Phase.WAIT_RECOVERY, Phase.VERIFIED -> engine.retry(k)
                else -> {}
            }
        }
    }

    /** Success is reported only for byte-exact output. */
    fun checkVerified() {
        for (k in engine.transfers()) {
            val st = engine.status(k) ?: continue
            if (st.role == Role.RECEIVER && st.verified && verifiedSeen.add(k)) {
                val expected = expectedOutputs[k]
                if (expected != null) {
                    val out = readAll(engine.openVerifiedOutput(k))
                    check(out.contentEquals(expected)) { "$name: verified output differs for $k" }
                }
            }
        }
    }

    companion object {
        fun readAll(src: ByteSource): ByteArray {
            val b = ByteArray(src.length.toInt())
            if (b.isNotEmpty()) src.readFully(0, b, 0, b.size)
            src.close()
            return b
        }
    }
}

/** Two or more nodes joined by links; deterministic for a given seed. */
class Network(val seed: Long) {
    val rnd = Random(seed)
    val nodes = ArrayList<Node>()
    /** (node, context) receiving end for each link. */
    private val ends = HashMap<Link, Pair<Node, String>>()
    var deliveriesPerTick = 6
    var tick = 0

    fun node(name: String, ep: Endpoint = Endpoint(context = name)): Node = Node(name, ep, Random(rnd.nextLong())).also { nodes += it }

    /** Connects a.ctxA <-> b.ctxB with two links. */
    fun connect(a: Node, ctxA: String, b: Node, ctxB: String, ab: Faults = Faults.NONE, ba: Faults = Faults.NONE): Pair<Link, Link> {
        val l1 = Link(Random(rnd.nextLong()), ab)
        val l2 = Link(Random(rnd.nextLong()), ba)
        a.routes[ctxA] = l1; ends[l1] = b to ctxB
        b.routes[ctxB] = l2; ends[l2] = a to ctxA
        return l1 to l2
    }

    fun links(): Collection<Link> = ends.keys

    fun step() {
        for (n in nodes) n.tick(tick)
        for ((link, end) in ends) {
            repeat(deliveriesPerTick) {
                val f = link.take() ?: return@repeat
                if (!end.first.ep.crashed) end.first.receive(end.second, f)
            }
        }
        tick++
    }

    fun runUntil(maxTicks: Int, done: () -> Boolean): Boolean {
        while (tick < maxTicks) {
            if (done()) return true
            step()
        }
        return done()
    }
}

fun sha(b: ByteArray): String = tacr.core.Bytes.hex(Sha256.of(b))
