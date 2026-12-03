package tacr.core

import java.io.IOException

/**
 * Bounded-step pass over chunks of [source] in index order.
 *
 * For each selected chunk it computes CRC-32C and/or SHA-256 and reports them
 * through [onChunk]; optionally it also computes the whole-object SHA-256,
 * which requires every chunk (pass `selection = null`). Memory use is the
 * caller's [buffer] plus hasher state, independent of the object length.
 * [step] does at most `maxBytes` of I/O (at least one buffer read when work remains).
 */
public class ChunkPass(
    private val source: ByteSource,
    private val layout: ChunkLayout,
    private val selection: ChunkBitmap?,
    private val computeCrc: Boolean,
    private val computeSha: Boolean,
    computeWhole: Boolean,
    private val buffer: ByteArray,
    private val onChunk: (index: Int, crc: Int, sha: ByteArray?) -> Unit,
) {
    private val count: Int = layout.chunkCountInt()
    private val whole: Sha256? = if (computeWhole) Sha256() else null
    private val crc = Crc32c()
    private val sha: Sha256? = if (computeSha) Sha256() else null
    private var index: Int
    private var within: Long = 0
    private var digest: ByteArray? = null

    /** Total bytes read so far. */
    public var bytesRead: Long = 0
        private set

    init {
        require(buffer.isNotEmpty())
        require(selection == null || selection.size == count) { "selection size mismatch" }
        require(!computeWhole || selection == null) { "whole-object hash needs every chunk" }
        if (source.length != layout.lengthLong()) throw ShortReadException("source length ${source.length} != ${layout.length}")
        index = nextIndex(0)
        if (index < 0) finish()
    }

    public val isFinished: Boolean get() = index < 0

    /** Whole-object digest; available once finished when requested. */
    public fun wholeDigest(): ByteArray = checkNotNull(digest) { "no whole digest" }.copyOf()

    /** Performs bounded work. Returns true when the pass is complete. */
    @Throws(IOException::class)
    public fun step(maxBytes: Long): Boolean {
        var budget = maxOf(1L, maxBytes)
        while (index >= 0 && budget > 0) {
            val chunkLen = layout.chunkLengthInt(index).toLong()
            val remaining = chunkLen - within
            val n = minOf(remaining, budget, buffer.size.toLong()).toInt()
            if (n > 0) {
                source.readFully(layout.offsetLong(index) + within, buffer, 0, n)
                if (computeCrc) crc.update(buffer, 0, n)
                sha?.update(buffer, 0, n)
                whole?.update(buffer, 0, n)
                within += n
                budget -= n
                bytesRead += n
            }
            if (within == chunkLen) {
                val c = crc.value()
                val s = sha?.digest()
                crc.reset()
                within = 0
                val done = index
                index = nextIndex(index + 1)
                onChunk(done, c, s)
                if (index < 0) finish()
            }
        }
        return index < 0
    }

    private fun nextIndex(from: Int): Int =
        if (selection == null) (if (from < count) from else -1) else selection.nextSet(from)

    private fun finish() {
        index = -1
        if (whole != null && digest == null) digest = whole.digest()
    }
}

/** Expected integrity for one chunk: CRC-32C always, SHA-256 when the caller has one. */
public class ChunkExpectation(public val crc: Int, public val sha256: ByteArray? = null)

/** Outcome of offering chunk bytes to a [Reconstructor]. */
public enum class ChunkOutcome {
    /** Bytes were durably stored and the caller's progress commit succeeded. */
    STORED,

    /** The chunk was already validated; nothing was written. */
    ALREADY_VALID,

    /** The byte count differs from the layout. */
    LENGTH_MISMATCH,

    /** CRC-32C differs (and SHA too, when given). */
    CRC_MISMATCH,

    /** SHA-256 differs from the expected digest (CRC may match: accidental collision). */
    SHA_MISMATCH,

    /** SHA-256 matches but CRC-32C differs: the caller's integrity metadata is inconsistent. */
    INCONSISTENT,
}

/**
 * Caller-supplied progress publication. The generic layer calls these in the
 * required order: bytes written, durability barrier, then [commit]. A failure
 * thrown from any step leaves the in-memory bit clear.
 */
public interface ProgressPublisher {
    /** Bytes for [index] were written but not yet made durable. */
    public fun afterWrite(index: Int) {}

    /** Bytes for [index] are durable; progress is not yet published. */
    public fun afterBarrier(index: Int) {}

    /** Durably publish that [index] is validated (caller metadata and the bit together). */
    @Throws(IOException::class)
    public fun commit(index: Int)
}

/**
 * Generic reconstruction: accepts caller-authorized chunks in any order,
 * checks exact length and caller-supplied integrity, stores bytes, enforces
 * the durability barrier before progress publication, and never overwrites a
 * validated chunk unless the caller explicitly [invalidate]s it.
 *
 * It knows nothing of requests, message types, manifests on the wire or
 * acknowledgement.
 */
public class Reconstructor(
    public val layout: ChunkLayout,
    private val destination: ByteDestination,
    public val validated: ChunkBitmap,
) {
    init {
        require(destination.length == layout.lengthLong()) { "destination length mismatch" }
        require(validated.size == layout.chunkCountInt()) { "progress size mismatch" }
    }

    /** Pure integrity classification of [data] against [expected]; performs no I/O. */
    public fun classify(index: Int, data: ByteArray, offset: Int, count: Int, expected: ChunkExpectation): ChunkOutcome {
        if (count != layout.chunkLengthInt(index)) return ChunkOutcome.LENGTH_MISMATCH
        val crcOk = Crc32c.of(data, offset, count) == expected.crc
        val sha = expected.sha256 ?: return if (crcOk) ChunkOutcome.STORED else ChunkOutcome.CRC_MISMATCH
        val shaOk = Sha256.of(data, offset, count).contentEquals(sha)
        return when {
            shaOk && crcOk -> ChunkOutcome.STORED
            shaOk -> ChunkOutcome.INCONSISTENT
            crcOk -> ChunkOutcome.SHA_MISMATCH
            else -> ChunkOutcome.CRC_MISMATCH
        }
    }

    /**
     * Validates and stores a chunk. Returns [ChunkOutcome.STORED] only after
     * the bytes were durable and [publisher] committed progress.
     */
    @Throws(IOException::class)
    public fun offer(
        index: Int,
        data: ByteArray,
        offset: Int,
        count: Int,
        expected: ChunkExpectation,
        publisher: ProgressPublisher,
    ): ChunkOutcome {
        if (validated[index]) return ChunkOutcome.ALREADY_VALID
        val outcome = classify(index, data, offset, count, expected)
        if (outcome != ChunkOutcome.STORED) return outcome
        destination.write(layout.offsetLong(index), data, offset, count)
        publisher.afterWrite(index)
        destination.sync()
        publisher.afterBarrier(index)
        publisher.commit(index)
        validated.set(index)
        return ChunkOutcome.STORED
    }

    /** Caller recovery logic: drop the validated mark for [index]. */
    public fun invalidate(index: Int): Boolean = validated.clear(index)
}
