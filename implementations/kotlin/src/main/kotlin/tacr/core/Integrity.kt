package tacr.core

import java.security.MessageDigest

/**
 * Incremental CRC-32C (Castagnoli): reflected polynomial 0x82F63B78, init and
 * xorout 0xFFFFFFFF. Pure Kotlin slicing-by-8 so that it runs on every JVM
 * and Android API level (java.util.zip.CRC32C needs Java 9+).
 */
public class Crc32c {
    private var register: Int = -1

    public fun update(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Crc32c {
        Checked.slice(data.size, offset, length)
        register = advance(register, data, offset, length)
        return this
    }

    public fun update(octet: Int): Crc32c {
        register = (register ushr 8) xor T0[(register xor octet) and 0xFF]
        return this
    }

    /** Current CRC value (does not reset). */
    public fun value(): Int = register.inv()

    public fun reset() {
        register = -1
    }

    public companion object {
        private const val POLY = 0x82F63B78.toInt()
        private val T0 = IntArray(256)
        private val T1 = IntArray(256)
        private val T2 = IntArray(256)
        private val T3 = IntArray(256)
        private val T4 = IntArray(256)
        private val T5 = IntArray(256)
        private val T6 = IntArray(256)
        private val T7 = IntArray(256)

        init {
            for (n in 0 until 256) {
                var c = n
                repeat(8) { c = if (c and 1 != 0) (c ushr 1) xor POLY else c ushr 1 }
                T0[n] = c
            }
            val tables = arrayOf(T0, T1, T2, T3, T4, T5, T6, T7)
            for (n in 0 until 256) {
                for (k in 1 until 8) {
                    val prev = tables[k - 1][n]
                    tables[k][n] = (prev ushr 8) xor T0[prev and 0xFF]
                }
            }
        }

        private fun advance(start: Int, data: ByteArray, offset: Int, length: Int): Int {
            var c = start
            var i = offset
            val end = offset + length
            while (end - i >= 8) {
                val lo = c xor ((data[i].toInt() and 0xFF) or ((data[i + 1].toInt() and 0xFF) shl 8) or
                    ((data[i + 2].toInt() and 0xFF) shl 16) or ((data[i + 3].toInt() and 0xFF) shl 24))
                c = T7[lo and 0xFF] xor T6[(lo ushr 8) and 0xFF] xor T5[(lo ushr 16) and 0xFF] xor
                    T4[lo ushr 24] xor T3[data[i + 4].toInt() and 0xFF] xor T2[data[i + 5].toInt() and 0xFF] xor
                    T1[data[i + 6].toInt() and 0xFF] xor T0[data[i + 7].toInt() and 0xFF]
                i += 8
            }
            while (i < end) {
                c = (c ushr 8) xor T0[(c xor data[i].toInt()) and 0xFF]
                i++
            }
            return c
        }

        /** One-shot CRC-32C of a slice. */
        public fun of(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int =
            Crc32c().update(data, offset, length).value()
    }
}

/** Incremental SHA-256 (FIPS 180-4) using the platform MessageDigest, available on every Android level. */
public class Sha256 {
    private val digest: MessageDigest = MessageDigest.getInstance("SHA-256")

    public fun update(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Sha256 {
        Checked.slice(data.size, offset, length)
        digest.update(data, offset, length)
        return this
    }

    /** Returns the 32-octet digest and resets the hasher. */
    public fun digest(): ByteArray = digest.digest()

    public fun reset() {
        digest.reset()
    }

    public companion object {
        public const val SIZE: Int = 32

        public fun of(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): ByteArray =
            Sha256().update(data, offset, length).digest()

        /** SHA-256 of zero octets. */
        public val EMPTY: ByteArray get() = of(ByteArray(0))
    }
}

/** Constant-content comparison helpers for digests. */
public object Bytes {
    public fun equal(a: ByteArray, aOff: Int, b: ByteArray, bOff: Int, len: Int): Boolean {
        Checked.slice(a.size, aOff, len)
        Checked.slice(b.size, bOff, len)
        var diff = 0
        for (k in 0 until len) diff = diff or (a[aOff + k].toInt() xor b[bOff + k].toInt())
        return diff == 0
    }

    public fun hex(data: ByteArray): String {
        val sb = StringBuilder(data.size * 2)
        for (b in data) {
            sb.append(HEX[(b.toInt() ushr 4) and 0xF]).append(HEX[b.toInt() and 0xF])
        }
        return sb.toString()
    }

    public fun unhex(text: String): ByteArray {
        require(text.length % 2 == 0) { "odd hex length" }
        return ByteArray(text.length / 2) { i ->
            ((Character.digit(text[2 * i], 16) shl 4) or Character.digit(text[2 * i + 1], 16)).also {
                require(it >= 0) { "invalid hex" }
            }.toByte()
        }
    }

    private const val HEX = "0123456789abcdef"
}
