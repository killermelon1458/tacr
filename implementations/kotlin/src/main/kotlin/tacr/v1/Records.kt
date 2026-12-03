package tacr.v1

import tacr.core.Bytes
import tacr.core.ChunkBitmap
import tacr.core.Crc32c
import java.io.ByteArrayOutputStream

/**
 * Durable per-transfer state ("s" blob). Self-describing, versioned,
 * CRC-32C protected and strictly parsed: any malformed record fails closed.
 *
 * Large immutable content lives in separate blobs written before the state
 * record that binds them by SHA-256: "m" (exact MANIFEST frame) and "r"
 * (recovery digest list). A blob not bound by the current state record is
 * an orphan and is ignored or removed on restore.
 */
internal class StateRecord(
    val role: Role,
    val phase: Phase,
    val reason: Reason?,
    val context: String,
    val transferId: TransferId,
    val storageRef: String,
    val policyTag: String,
    val length: Long,
    val chunkSize: Long,
    val budget: Long,
    val tag: ByteArray?,
    val wholeDigest: ByteArray?,
    val manifestBinding: ByteArray?,
    val recoveryBinding: ByteArray?,
    /** Receiver validated bitmap V for active receiver phases; exactly N bits. */
    val validated: ChunkBitmap?,
) {
    val key: TransferKey get() = TransferKey(context, transferId)

    fun encode(): ByteArray {
        val out = ByteArrayOutputStream(128 + (validated?.let { ChunkBitmap.byteCount(it.size) } ?: 0))
        out.write(MAGIC)
        out.write(VERSION)
        out.write(role.ordinal)
        out.write(phase.ordinal)
        out.write(reason?.let { it.ordinal + 1 } ?: 0)
        str(out, context)
        out.write(transferId.toByteArray())
        str(out, storageRef)
        str(out, policyTag)
        u64(out, length)
        u64(out, chunkSize)
        u64(out, budget)
        opt(out, tag)
        opt(out, wholeDigest)
        opt(out, manifestBinding)
        opt(out, recoveryBinding)
        if (validated == null) {
            out.write(0)
        } else {
            out.write(1)
            u64(out, validated.size.toLong())
            out.write(validated.toBytes())
        }
        val body = out.toByteArray()
        val crc = Crc32c.of(body)
        return body + byteArrayOf((crc ushr 24).toByte(), (crc ushr 16).toByte(), (crc ushr 8).toByte(), crc.toByte())
    }

    companion object {
        private val MAGIC = byteArrayOf(0x54, 0x4B, 0x53, 0x31) // "TKS1"
        private const val VERSION = 1
        const val MAX_STRING = 1024
        private const val MAX_BITS = Int.MAX_VALUE.toLong()

        /** Fixed fields, three strings at their maximum, four optional digests and the trailer. */
        private const val MAX_FIXED = 4 + 4 + 3 * (2 + MAX_STRING) + 16 + 3 * 8 + 4 * 33 + 1 + 8 + 4

        /**
         * Largest V1 chunk count: the recovery list must fit one frame, 64 + 32N <= 2^32 - 1.
         * A fixed parser capability, independent of local service limits, so lowering
         * limits never makes a valid retained record unreadable (RESOURCE_LIMITS restore).
         */
        const val MAX_V1_CHUNKS: Long = (0xFFFFFFFFL - 64) / 32

        /** Bound for restore reads of a state record: about 16 MiB plus fixed fields. */
        const val MAX_V1_ENCODED: Int = MAX_FIXED + ((MAX_V1_CHUNKS + 7) / 8).toInt()

        private fun str(out: ByteArrayOutputStream, s: String) {
            val b = s.toByteArray(Charsets.UTF_8)
            require(b.size <= MAX_STRING)
            out.write(b.size ushr 8); out.write(b.size and 0xFF); out.write(b)
        }

        private fun u64(out: ByteArrayOutputStream, v: Long) {
            for (k in 7 downTo 0) out.write((v ushr (8 * k)).toInt() and 0xFF)
        }

        private fun opt(out: ByteArrayOutputStream, b: ByteArray?) {
            if (b == null) out.write(0) else {
                require(b.size == 32); out.write(1); out.write(b)
            }
        }

        /** Strict decode. Returns null for any malformation. */
        fun decode(bytes: ByteArray): StateRecord? = try {
            decodeOrThrow(bytes)
        } catch (e: RuntimeException) {
            null
        }

        private fun decodeOrThrow(bytes: ByteArray): StateRecord? {
            if (bytes.size < 8) return null
            val end = bytes.size - 4
            if (Crc32c.of(bytes, 0, end) != Wire.u32(bytes, end).toInt()) return null
            val r = Reader(bytes, end)
            if (!Bytes.equal(r.take(4), 0, MAGIC, 0, 4)) return null
            if (r.u8() != VERSION) return null
            val role = Role.values().getOrNull(r.u8()) ?: return null
            val phase = Phase.values().getOrNull(r.u8()) ?: return null
            val rc = r.u8()
            val reason = if (rc == 0) null else Reason.values().getOrNull(rc - 1) ?: return null
            val context = r.str()
            val id = TransferId(r.take(16))
            val ref = r.str()
            val policy = r.str()
            val length = r.u64()
            val chunk = r.u64()
            val budget = r.u64()
            val tag = r.opt()
            val digest = r.opt()
            val mb = r.opt()
            val rb = r.opt()
            val validated = when (r.u8()) {
                0 -> null
                1 -> {
                    val n = r.u64()
                    if (n < 0 || n > MAX_BITS) return null
                    val nb = ChunkBitmap.byteCount(n.toInt())
                    ChunkBitmap.fromBytes(n.toInt(), r.take(nb)) ?: return null
                }
                else -> return null
            }
            if (!r.atEnd()) return null
            if (length < 0 || chunk < 0 || budget < 0) return null
            return StateRecord(role, phase, reason, context, id, ref, policy, length, chunk, budget, tag, digest, mb, rb, validated)
        }
    }

    private class Reader(val b: ByteArray, val end: Int) {
        var p = 0
        fun take(n: Int): ByteArray {
            if (n < 0 || n > end - p) throw IndexOutOfBoundsException()
            return b.copyOfRange(p, p + n).also { p += n }
        }
        fun u8(): Int { if (p >= end) throw IndexOutOfBoundsException(); return b[p++].toInt() and 0xFF }
        fun u64(): Long { var v = 0L; repeat(8) { v = (v shl 8) or u8().toLong() }; return v }
        fun str(): String {
            val n = (u8() shl 8) or u8()
            if (n > MAX_STRING) throw IndexOutOfBoundsException()
            val raw = take(n)
            val s = String(raw, Charsets.UTF_8)
            if (!s.toByteArray(Charsets.UTF_8).contentEquals(raw)) throw IllegalArgumentException("bad utf-8")
            return s
        }
        fun opt(): ByteArray? = when (u8()) { 0 -> null; 1 -> take(32); else -> throw IllegalArgumentException() }
        fun atEnd() = p == end
    }
}

/** Store key for (context, ID): hex(UTF-8 context) "-" hex(ID). Contexts are limited to 64 UTF-8 bytes. */
internal object Keys {
    const val MAX_CONTEXT_BYTES = 64

    fun valid(context: String): Boolean {
        val b = context.toByteArray(Charsets.UTF_8)
        return b.size <= MAX_CONTEXT_BYTES && String(b, Charsets.UTF_8) == context
    }

    fun storeKey(key: TransferKey): String =
        "k" + Bytes.hex(key.context.toByteArray(Charsets.UTF_8)) + "-" + key.transferId.toString()

    /** Inverse of [storeKey], or null if [sk] is not a well-formed store key. */
    fun parse(sk: String): TransferKey? = try {
        val dash = sk.lastIndexOf('-')
        if (!sk.startsWith("k") || dash < 1 || sk.length - dash - 1 != 32) null else {
            val ctx = String(Bytes.unhex(sk.substring(1, dash)), Charsets.UTF_8)
            val key = TransferKey(ctx, TransferId.fromHex(sk.substring(dash + 1)))
            if (valid(ctx) && storeKey(key) == sk) key else null
        }
    } catch (e: IllegalArgumentException) {
        null
    }
}
