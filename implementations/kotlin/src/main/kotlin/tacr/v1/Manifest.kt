package tacr.v1

import tacr.core.Bytes
import tacr.core.ChunkLayout
import tacr.core.Sha256

/**
 * V1 capacity arithmetic (RESOURCE_LIMITS). Lives in the protocol layer; the
 * generic [ChunkLayout] knows nothing of these bounds. All arithmetic is in
 * Long with operands bounded before multiplication.
 */
public object Capacity {
    public const val MIN_BUDGET: Long = 112
    public const val MAX_BUDGET: Long = 0xFFFFFFFFL
    public const val MAX_OBJECT_LENGTH: Long = (1L shl 61) - 1

    /** `112 ≤ B ≤ 2^32-1` and `1 ≤ C ≤ B-36`. Checked before any subtraction. */
    public fun validBudgetAndChunk(budget: Long, chunkSize: Long): Boolean =
        budget in MIN_BUDGET..MAX_BUDGET && chunkSize >= 1 && chunkSize <= budget - 36

    /** `Ncap = min((B-112)//4, (B-64)//32)`, or null for an invalid (B, C). */
    public fun maxChunks(budget: Long, chunkSize: Long): Long? =
        if (!validBudgetAndChunk(budget, chunkSize)) null else minOf((budget - 112) / 4, (budget - 64) / 32)

    /** `Lcap = C·Ncap` (≤ 576,460,734,452,465,775, fits in Long), or null. */
    public fun maxObjectLength(budget: Long, chunkSize: Long): Long? = maxChunks(budget, chunkSize)?.let { it * chunkSize }

    public fun manifestFrameSize(chunkCount: Long): Long = 112 + 4 * chunkCount
    public fun recoveryFrameSize(chunkCount: Long): Long = 64 + 32 * chunkCount
    public fun dataFrameSize(chunkLength: Long): Long = 36 + chunkLength
    public fun requestFrameSize(chunkCount: Long): Long = 32 + (chunkCount + 7) / 8

    /** Whether (L, C, B) is a wire-valid V1 layout. */
    public fun fits(length: Long, chunkSize: Long, budget: Long): Boolean {
        if (length < 0 || length > MAX_OBJECT_LENGTH) return false
        val ncap = maxChunks(budget, chunkSize) ?: return false
        return chunkCount(length, chunkSize) <= ncap
    }

    /** `N` for non-negative L and positive C, as Long (C ≥ 1 so N ≤ L). */
    public fun chunkCount(length: Long, chunkSize: Long): Long {
        require(length >= 0 && chunkSize > 0)
        return length / chunkSize + (if (length % chunkSize != 0L) 1 else 0)
    }

    /**
     * Smallest B for a fixed layout: the maximum of both manifest frames,
     * `36+C` and 112. Null if L or C is out of range or B would exceed 2^32-1.
     */
    public fun minimumBudget(length: Long, chunkSize: Long): Long? {
        if (length < 0 || length > MAX_OBJECT_LENGTH || chunkSize < 1 || chunkSize > MAX_BUDGET - 36) return null
        val n = chunkCount(length, chunkSize)
        if (n > MAX_BUDGET / 32) return null
        val b = maxOf(MIN_BUDGET, manifestFrameSize(n), recoveryFrameSize(n), dataFrameSize(chunkSize))
        return if (b <= MAX_BUDGET) b else null
    }

    /** Smallest C that fits L in budget B, or null (`ceil(L/Ncap)` must fit `B-36`). */
    public fun smallestChunkSize(length: Long, budget: Long): Long? {
        if (budget !in MIN_BUDGET..MAX_BUDGET || length < 0 || length > MAX_OBJECT_LENGTH) return null
        if (length == 0L) return 1
        val ncap = minOf((budget - 112) / 4, (budget - 64) / 32)
        if (ncap == 0L) return null
        val c = (length - 1) / ncap + 1
        return if (c <= budget - 36) c else null
    }

    /**
     * Tight profile `B = C + 36`: smallest C such that the layout fits.
     * Feasibility is monotonic in C, so a bounded binary search suffices.
     */
    public fun tightProfile(length: Long): Pair<Long, Long>? {
        if (length < 0 || length > MAX_OBJECT_LENGTH) return null
        var lo = MIN_BUDGET - 36
        var hi = MAX_BUDGET - 36
        if (!fits(length, hi, hi + 36)) return null
        while (lo < hi) {
            val mid = lo + (hi - lo) / 2
            if (fits(length, mid, mid + 36)) hi = mid else lo = mid + 1
        }
        return lo to lo + 36
    }

    /** Validates (L, C, B) for local creation and returns the generic layout. */
    internal fun requireLayout(length: Long, chunkSize: Long, budget: Long): ChunkLayout {
        require(fits(length, chunkSize, budget)) { "layout L=$length C=$chunkSize B=$budget does not fit V1" }
        return ChunkLayout.of(length, chunkSize)
    }
}

/**
 * An immutable, fully validated ordinary MANIFEST (exact frame bytes retained).
 * [tag] is M. Equality of M is canonical content equality.
 */
public class Manifest private constructor(
    public val transferId: TransferId,
    public val length: Long,
    public val chunkSize: Long,
    public val budget: Long,
    private val wholeDigest: ByteArray,
    private val crcs: IntArray,
    private val tagBytes: ByteArray,
    private val frame: ByteArray,
) {
    public val chunkCount: Int get() = crcs.size
    public val layout: ChunkLayout = ChunkLayout.of(length, chunkSize)
    public val frameSize: Int get() = frame.size

    public fun crc(index: Int): Int = crcs[index]
    public fun wholeSha256(): ByteArray = wholeDigest.copyOf()
    public fun tag(): ByteArray = tagBytes.copyOf()
    public fun encoded(): ByteArray = frame.copyOf()
    internal val tagRef: ByteArray get() = tagBytes
    internal val digestRef: ByteArray get() = wholeDigest
    internal val frameRef: ByteArray get() = frame

    public fun sameTag(other: Manifest): Boolean = tagBytes.contentEquals(other.tagBytes)
    public fun hasTag(m: ByteArray): Boolean = tagBytes.contentEquals(m)

    override fun toString(): String = "Manifest(id=$transferId, L=$length, C=$chunkSize, B=$budget, N=$chunkCount, M=${Bytes.hex(tagBytes)})"

    public companion object {
        /**
         * Validates a MANIFEST frame (WIRE_FORMAT §4 step 3) in the normative order.
         * Counts are bounded by the actual frame before any list is copied.
         */
        public fun parse(frame: Frame): ParseResult = try {
            ParseResult.Ok(parseOrThrow(frame))
        } catch (e: WireException) {
            ParseResult.Rejected(e.violation)
        }

        internal fun parseOrThrow(frame: Frame): Manifest {
            require(frame.type == MessageType.MANIFEST)
            val b = frame.bytes
            val p = frame.payloadLength
            if (p < 80 || (p - 80) % 4 != 0) fail(Violation.MANIFEST_LENGTH)
            val n = ((p - 80) / 4).toLong()
            val h = Wire.HEADER
            val lRaw = Wire.u64(b, h)
            val c = Wire.u32(b, h + 8)
            val budget = Wire.u32(b, h + 12)
            if (budget < Capacity.MIN_BUDGET || budget > Capacity.MAX_BUDGET) fail(Violation.DECLARED_BUDGET)
            if (c < 1 || c > budget - 36) fail(Violation.CHUNK_SIZE)
            if (lRaw > Capacity.MAX_OBJECT_LENGTH.toULong()) fail(Violation.OBJECT_LENGTH)
            val l = lRaw.toLong()
            if (Capacity.chunkCount(l, c) != n) fail(Violation.MANIFEST_LENGTH)
            if (frame.size.toLong() > budget) fail(Violation.ORDINARY_BUDGET)
            if (n > (budget - 64) / 32) fail(Violation.RECOVERY_BUDGET)
            if (l == 0L && !Bytes.equal(b, h + 16, Sha256.EMPTY, 0, 32)) fail(Violation.EMPTY_DIGEST)
            val bodyLen = 48 + 4 * n.toInt()
            val t = Wire.tag(b, null, h, bodyLen)
            if (!Bytes.equal(t, 0, b, h + bodyLen, 32)) fail(Violation.MANIFEST_TAG)
            val crcs = IntArray(n.toInt()) { Wire.u32(b, h + 48 + 4 * it).toInt() }
            return Manifest(frame.transferId, l, c, budget, b.copyOfRange(h + 16, h + 48), crcs, t, b.copyOf())
        }

        /** Re-validates retained manifest bytes (restore). Any failure means a malformed local record. */
        internal fun fromRetained(bytes: ByteArray): Manifest? {
            val f = (Wire.decode(bytes, Wire.MAX_WIRE_FRAME) as? Wire.Result.Ok)?.frame ?: return null
            if (f.type != MessageType.MANIFEST) return null
            return (parse(f) as? ParseResult.Ok)?.manifest
        }
    }

    public sealed class ParseResult {
        public class Ok(public val manifest: Manifest) : ParseResult()
        public class Rejected(public val violation: Violation) : ParseResult()
    }
}
