package tacr.core

/**
 * Bounded in-memory bitset of exactly [size] bits (`size ≤ Int.MAX_VALUE`).
 * Used for generic progress and pending selections. Other representations
 * (storage-backed) are possible for future revisions; this one is O(N/8) bytes.
 */
public class ChunkBitmap(public val size: Int) {
    init {
        require(size >= 0) { "negative bitmap size" }
    }

    private val words = LongArray((size + 63) ushr 6)

    /** Number of set bits. */
    public var cardinality: Int = 0
        private set

    public operator fun get(index: Int): Boolean {
        check(index)
        return words[index ushr 6] and (1L shl index) != 0L
    }

    /** Sets bit [index]; returns true if it changed. */
    public fun set(index: Int): Boolean {
        check(index)
        val w = index ushr 6
        val mask = 1L shl index
        if (words[w] and mask != 0L) return false
        words[w] = words[w] or mask
        cardinality++
        return true
    }

    /** Clears bit [index]; returns true if it changed. */
    public fun clear(index: Int): Boolean {
        check(index)
        val w = index ushr 6
        val mask = 1L shl index
        if (words[w] and mask == 0L) return false
        words[w] = words[w] and mask.inv()
        cardinality--
        return true
    }

    public fun clearAll() {
        words.fill(0L)
        cardinality = 0
    }

    public fun setAll() {
        for (i in words.indices) words[i] = -1L
        trimTail()
        cardinality = size
    }

    public val isFull: Boolean get() = cardinality == size
    public val isEmpty: Boolean get() = cardinality == 0

    /** First set bit at or after [from], or -1. */
    public fun nextSet(from: Int): Int {
        if (from >= size) return -1
        var w = from ushr 6
        var word = words[w] and (-1L shl from)
        while (true) {
            if (word != 0L) {
                val r = (w shl 6) + java.lang.Long.numberOfTrailingZeros(word)
                return if (r < size) r else -1
            }
            if (++w >= words.size) return -1
            word = words[w]
        }
    }

    /** First clear bit at or after [from], or -1. */
    public fun nextClear(from: Int): Int {
        if (from >= size) return -1
        var w = from ushr 6
        var word = words[w].inv() and (-1L shl from)
        while (true) {
            if (word != 0L) {
                val r = (w shl 6) + java.lang.Long.numberOfTrailingZeros(word)
                return if (r < size) r else -1
            }
            if (++w >= words.size) return -1
            word = words[w].inv()
        }
    }

    /** this |= other */
    public fun or(other: ChunkBitmap) {
        require(other.size == size)
        for (i in words.indices) words[i] = words[i] or other.words[i]
        recount()
    }

    /** this &= ~other */
    public fun andNot(other: ChunkBitmap) {
        require(other.size == size)
        for (i in words.indices) words[i] = words[i] and other.words[i].inv()
        recount()
    }

    public fun copy(): ChunkBitmap {
        val c = ChunkBitmap(size)
        System.arraycopy(words, 0, c.words, 0, words.size)
        c.cardinality = cardinality
        return c
    }

    /** Complement within [size]. */
    public fun complement(): ChunkBitmap {
        val c = ChunkBitmap(size)
        for (i in words.indices) c.words[i] = words[i].inv()
        c.trimTail()
        c.recount()
        return c
    }

    /** LSB-first octets: bit `i mod 8` of octet `i / 8`; exactly `ceil(size/8)` octets, unused high bits zero. */
    public fun toBytes(): ByteArray {
        val out = ByteArray((size + 7) ushr 3)
        for (k in out.indices) out[k] = (words[k ushr 3] ushr ((k and 7) shl 3)).toByte()
        return out
    }

    /** Writes [toBytes] into [dst] at [offset]. */
    public fun writeBytes(dst: ByteArray, offset: Int) {
        val n = (size + 7) ushr 3
        Checked.slice(dst.size, offset, n)
        for (k in 0 until n) dst[offset + k] = (words[k ushr 3] ushr ((k and 7) shl 3)).toByte()
    }

    override fun equals(other: Any?): Boolean =
        other is ChunkBitmap && other.size == size && other.words.contentEquals(words)

    override fun hashCode(): Int = words.contentHashCode() * 31 + size

    override fun toString(): String = buildString {
        append('[')
        var i = nextSet(0)
        var first = true
        while (i >= 0) {
            if (!first) append(',')
            append(i)
            first = false
            i = nextSet(i + 1)
        }
        append(']')
    }

    private fun trimTail() {
        val rem = size and 63
        if (rem != 0 && words.isNotEmpty()) words[words.size - 1] = words[words.size - 1] and ((1L shl rem) - 1)
    }

    private fun recount() {
        var c = 0
        for (w in words) c += java.lang.Long.bitCount(w)
        cardinality = c
    }

    private fun check(index: Int) {
        if (index < 0 || index >= size) throw IndexOutOfBoundsException("bit $index outside [0, $size)")
    }

    public companion object {
        /** Bytes for an N-bit LSB-first bitmap. */
        public fun byteCount(size: Int): Int = (size + 7) ushr 3

        /**
         * Parses an LSB-first bitmap of exactly `ceil(size/8)` octets.
         * Returns null if the length is wrong or any unused high bit is set.
         */
        public fun fromBytes(size: Int, data: ByteArray, offset: Int = 0, length: Int = data.size - offset): ChunkBitmap? {
            Checked.slice(data.size, offset, length)
            if (length != byteCount(size)) return null
            val rem = size and 7
            if (rem != 0 && (data[offset + length - 1].toInt() and 0xFF) ushr rem != 0) return null
            val b = ChunkBitmap(size)
            for (k in 0 until length) {
                b.words[k ushr 3] = b.words[k ushr 3] or ((data[offset + k].toLong() and 0xFF) shl ((k and 7) shl 3))
            }
            b.recount()
            return b
        }

        public fun of(size: Int, indexes: Iterable<Int>): ChunkBitmap {
            val b = ChunkBitmap(size)
            for (i in indexes) b.set(i)
            return b
        }
    }
}
