package tacr.core

/**
 * Generic fixed-size chunk geometry over an object of [length] bytes.
 *
 * Pure unsigned 64-bit integer arithmetic. Knows nothing about any wire
 * protocol, message budget or deployment quota: every representable length
 * and every positive chunk size is accepted. Chunk sizes need not be powers
 * of two. Ranges are descriptors only; no data is read and no array
 * proportional to the object is allocated.
 */
public class ChunkLayout(public val length: ULong, public val chunkSize: ULong) {
    init {
        require(chunkSize > 0uL) { "chunk size must be positive" }
    }

    /** `N = L // C + (1 if L % C else 0)`. Zero for the empty object. */
    public val chunkCount: ULong =
        length / chunkSize + (if (length % chunkSize != 0uL) 1uL else 0uL)

    /** Octets in an N-bit bitmap: `N // 8 + (1 if N % 8 else 0)`. */
    public val bitmapBytes: ULong =
        chunkCount / 8uL + (if (chunkCount % 8uL != 0uL) 1uL else 0uL)

    /**
     * Offset of chunk [index]. For `index < N`, `index*C ≤ (N-1)*C < L`, so
     * the product cannot overflow.
     */
    public fun offset(index: ULong): ULong {
        checkIndex(index)
        return index * chunkSize
    }

    /** Actual length of chunk [index]: `min(C, L - offset)`; only the last chunk may be shorter. */
    public fun chunkLength(index: ULong): ULong {
        val start = offset(index)
        val rest = length - start
        return if (rest < chunkSize) rest else chunkSize
    }

    public fun range(index: ULong): ChunkRange = ChunkRange(index, offset(index), chunkLength(index))

    private fun checkIndex(index: ULong) {
        if (index >= chunkCount) throw IndexOutOfBoundsException("chunk $index outside [0, $chunkCount)")
    }

    // --- Signed native views. The layout itself is unsigned; these conversions are checked. ---

    /** Chunk count as an Int, or an exception if the count exceeds Int.MAX_VALUE. */
    public fun chunkCountInt(): Int = Checked.toInt(chunkCount)

    /** Object length as a non-negative Long, or an exception if it exceeds Long.MAX_VALUE. */
    public fun lengthLong(): Long = Checked.toLong(length)

    public fun offsetLong(index: Int): Long = Checked.toLong(offset(Checked.nonNegative(index).toULong()))

    public fun chunkLengthInt(index: Int): Int = Checked.toInt(chunkLength(Checked.nonNegative(index).toULong()))

    override fun equals(other: Any?): Boolean =
        other is ChunkLayout && other.length == length && other.chunkSize == chunkSize

    override fun hashCode(): Int = length.hashCode() * 31 + chunkSize.hashCode()

    override fun toString(): String = "ChunkLayout(L=$length, C=$chunkSize, N=$chunkCount)"

    public companion object {
        /** Builds a layout from signed native values, rejecting negative lengths and non-positive sizes. */
        public fun of(length: Long, chunkSize: Long): ChunkLayout {
            require(length >= 0) { "object length must be non-negative" }
            require(chunkSize > 0) { "chunk size must be positive" }
            return ChunkLayout(length.toULong(), chunkSize.toULong())
        }
    }
}

/** Range descriptor `(offset, length)` of one chunk. */
public data class ChunkRange(val index: ULong, val offset: ULong, val length: ULong)

/** Checked conversions between unsigned layout values and signed native types. */
public object Checked {
    public fun toLong(value: ULong): Long {
        if (value > Long.MAX_VALUE.toULong()) throw ArithmeticException("$value exceeds Long.MAX_VALUE")
        return value.toLong()
    }

    public fun toInt(value: ULong): Int {
        if (value > Int.MAX_VALUE.toULong()) throw ArithmeticException("$value exceeds Int.MAX_VALUE")
        return value.toInt()
    }

    public fun toInt(value: Long): Int {
        if (value < 0 || value > Int.MAX_VALUE) throw ArithmeticException("$value is not a non-negative Int")
        return value.toInt()
    }

    public fun nonNegative(value: Int): Int {
        if (value < 0) throw IndexOutOfBoundsException("negative index $value")
        return value
    }

    /** `a + b` for non-negative Longs, failing instead of wrapping. */
    public fun add(a: Long, b: Long): Long {
        require(a >= 0 && b >= 0) { "negative operand" }
        if (a > Long.MAX_VALUE - b) throw ArithmeticException("$a + $b overflows")
        return a + b
    }

    /**
     * Validates `[position, position+count)` inside `[0, total)` without overflow.
     * Throws [IndexOutOfBoundsException] for any violation.
     */
    public fun range(position: Long, count: Long, total: Long) {
        if (position < 0 || count < 0 || total < 0 || position > total || count > total - position) {
            throw IndexOutOfBoundsException("range [$position, +$count) outside [0, $total)")
        }
    }

    /** Validates an array slice. */
    public fun slice(arraySize: Int, offset: Int, count: Int) {
        if (offset < 0 || count < 0 || offset > arraySize || count > arraySize - offset) {
            throw IndexOutOfBoundsException("slice [$offset, +$count) outside array of $arraySize")
        }
    }
}
