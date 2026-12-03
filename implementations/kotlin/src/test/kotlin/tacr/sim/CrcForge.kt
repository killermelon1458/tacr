package tacr.sim

import tacr.core.Crc32c
import java.util.Random

/**
 * Test-only CRC-32C collision construction. CRC is affine over GF(2) in the
 * message bits, and any 32 consecutive message bits map bijectively onto the
 * CRC, so a 4-byte window can be solved to restore any target CRC.
 */
object CrcForge {
    /** A same-length variant of [orig] with a different SHA-256 but identical CRC-32C. Needs ≥ 5 bytes. */
    fun collide(orig: ByteArray, rnd: Random): ByteArray {
        require(orig.size >= 5)
        val fixAt = rnd.nextInt(orig.size - 3)
        var p: Int
        do p = rnd.nextInt(orig.size) while (p in fixAt until fixAt + 4)
        val x = orig.copyOf()
        x[p] = (x[p].toInt() xor (1 + rnd.nextInt(255))).toByte()
        solveWindow(x, fixAt, Crc32c.of(orig))
        check(Crc32c.of(x) == Crc32c.of(orig) && !x.contentEquals(orig))
        return x
    }

    /** Sets bytes [at, at+4) of [x] so that CRC-32C(x) == [target]. */
    fun solveWindow(x: ByteArray, at: Int, target: Int) {
        fun crcWith(v: Int): Int {
            for (k in 0 until 4) x[at + k] = (v ushr (8 * k)).toByte()
            return Crc32c.of(x)
        }
        val base = crcWith(0)
        // columns: effect of each window bit on the CRC
        val cols = IntArray(32) { crcWith(1 shl it) xor base }
        // Gaussian elimination: find v with XOR of cols[bits of v] == target xor base
        val rows = IntArray(32) // augmented: for each pivot, combination of input bits
        val vecs = cols.copyOf()
        val combo = IntArray(32) { 1 shl it }
        var rank = 0
        val pivotOf = IntArray(32) { -1 }
        for (bit in 31 downTo 0) {
            var r = rank
            while (r < 32 && (vecs[r] ushr bit) and 1 == 0) r++
            if (r == 32) continue
            vecs[r] = vecs[rank].also { vecs[rank] = vecs[r] }
            combo[r] = combo[rank].also { combo[rank] = combo[r] }
            for (o in 0 until 32) if (o != rank && (vecs[o] ushr bit) and 1 == 1) {
                vecs[o] = vecs[o] xor vecs[rank]; combo[o] = combo[o] xor combo[rank]
            }
            pivotOf[rank] = bit
            rank++
        }
        check(rank == 32) { "window not invertible" }
        var want = target xor base
        var v = 0
        for (r in 0 until 32) if ((want ushr pivotOf[r]) and 1 == 1) { v = v xor combo[r]; want = want xor vecs[r] }
        check(want == 0)
        crcWith(v)
        rows.size
    }
}
