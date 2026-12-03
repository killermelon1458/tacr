package tacr.v1

import tacr.core.Bytes
import tacr.core.ChunkBitmap
import tacr.core.ChunkLayout
import tacr.core.Crc32c
import tacr.core.Sha256

/** 16-octet transfer identifier. Raw bytes; no UUID layout. The all-zero value is legal. */
public class TransferId(bytes: ByteArray) : Comparable<TransferId> {
    private val raw: ByteArray = bytes.copyOf()

    init {
        require(bytes.size == SIZE) { "transfer ID must be 16 bytes" }
    }

    public fun toByteArray(): ByteArray = raw.copyOf()
    internal fun copyInto(dst: ByteArray, offset: Int) = System.arraycopy(raw, 0, dst, offset, SIZE)

    override fun equals(other: Any?): Boolean = other is TransferId && other.raw.contentEquals(raw)
    override fun hashCode(): Int = raw.contentHashCode()
    override fun toString(): String = Bytes.hex(raw)
    override fun compareTo(other: TransferId): Int {
        for (k in 0 until SIZE) {
            val d = (raw[k].toInt() and 0xFF) - (other.raw[k].toInt() and 0xFF)
            if (d != 0) return d
        }
        return 0
    }

    public companion object {
        public const val SIZE: Int = 16
        public fun fromHex(hex: String): TransferId = TransferId(Bytes.unhex(hex))
        internal fun read(src: ByteArray, offset: Int): TransferId = TransferId(src.copyOfRange(offset, offset + SIZE))
    }
}

/** The eight Draft 2 message types. */
public enum class MessageType(public val code: Int, internal val senderToReceiver: Boolean) {
    MANIFEST(1, true),
    REQUEST_MANIFEST(2, false),
    DATA(3, true),
    REQUEST_DATA(4, false),
    REQUEST_RECOVERY(5, false),
    RECOVERY_MANIFEST(6, true),
    COMPLETE(7, false),
    COMPLETE_ACK(8, true);

    public companion object {
        private val byCode = values().associateBy { it.code }
        public fun of(code: Int): MessageType? = byCode[code]
    }
}

/**
 * Reasons a frame is rejected or not acted upon. The first group carries the
 * check names used by the shared fixtures (`fixtureName`); the rest are local
 * engine dispositions. No reason produces a wire reply.
 */
public enum class Violation {
    FRAME_SIZE, MAGIC, VERSION, TYPE, RESERVED, PAYLOAD_LENGTH, CRC,
    MANIFEST_LENGTH, DECLARED_BUDGET, CHUNK_SIZE, OBJECT_LENGTH, ORDINARY_BUDGET, RECOVERY_BUDGET,
    EMPTY_DIGEST, MANIFEST_TAG,
    UNKNOWN, TRANSFER_BUDGET, PHASE,
    CONTROL_LENGTH, DATA_INDEX_LENGTH, DATA_INDEX, DATA_LENGTH, CHUNK_CRC,
    BITMAP_LENGTH, BITMAP_PADDING, BITMAP_EMPTY,
    RECOVERY_LENGTH, RECOVERY_TAG, COMPLETION_LENGTH, COMPLETION_TAG,

    /** Repair phase: CRC matched but SHA-256 did not (or both failed with SHA present). */
    CHUNK_SHA,
    /** Frame direction does not match the local role at this key. */
    DIRECTION,
    /** MANIFEST at a key held by a local sender. */
    ROLE_COLLISION,
    /** Transfer is restoring, revalidating or paused; input dropped (D2R-11 local choice). */
    UNAVAILABLE,
    /** FAILED or ABANDONED record: all wire input is dropped. */
    TERMINAL,
    /** New offer refused by local admission limits (budget cap, quotas, sizes). */
    ADMISSION,
    /** Context string invalid for this engine. */
    CONTEXT;

    /** Name used by the shared fixtures (`frame_size`, `manifest_tag`, ...). */
    public val fixtureName: String get() = name.lowercase()
}

/** Internal control-flow exception carrying a [Violation]; no stack trace. */
internal class WireException(val violation: Violation) : Exception(violation.name, null, false, false)

internal fun fail(v: Violation): Nothing = throw WireException(v)

/** A frame that passed envelope validation (WIRE_FORMAT §4 step 1). Holds the caller's array without copying. */
public class Frame internal constructor(
    public val bytes: ByteArray,
    public val type: MessageType,
    public val transferId: TransferId,
) {
    public val payloadLength: Int get() = bytes.size - Wire.OVERHEAD
    public val size: Int get() = bytes.size
}

/** V1 wire constants, envelope codec and encoders. Only this layer knows the binary layout. */
public object Wire {
    public const val HEADER: Int = 28
    public const val OVERHEAD: Int = 32
    public const val VERSION: Int = 1
    public const val MAX_WIRE_FRAME: Long = 0xFFFFFFFFL
    internal val MAGIC = byteArrayOf(0x54, 0x41, 0x43, 0x52)
    internal val TAG_PREFIX: ByteArray = "TACR-V1-SHA256".toByteArray(Charsets.US_ASCII) + byteArrayOf(0)

    /**
     * Envelope validation in the normative order: size against the hard local
     * cap, magic, version, type, reserved, payload length, CRC. Nothing is
     * allocated from header fields.
     */
    public fun decode(bytes: ByteArray, hardCap: Long): Result {
        return try {
            Result.Ok(decodeOrThrow(bytes, hardCap))
        } catch (e: WireException) {
            Result.Rejected(e.violation)
        }
    }

    internal fun decodeOrThrow(bytes: ByteArray, hardCap: Long): Frame {
        if (bytes.size < OVERHEAD || bytes.size.toLong() > hardCap || bytes.size.toLong() > MAX_WIRE_FRAME) fail(Violation.FRAME_SIZE)
        for (k in 0 until 4) if (bytes[k] != MAGIC[k]) fail(Violation.MAGIC)
        if (bytes[4].toInt() != VERSION) fail(Violation.VERSION)
        val type = MessageType.of(bytes[5].toInt() and 0xFF) ?: fail(Violation.TYPE)
        if (bytes[6].toInt() != 0 || bytes[7].toInt() != 0) fail(Violation.RESERVED)
        if (u32(bytes, 24) != (bytes.size - OVERHEAD).toLong()) fail(Violation.PAYLOAD_LENGTH)
        val end = bytes.size - 4
        if (Crc32c.of(bytes, 0, end) != u32(bytes, end).toInt()) fail(Violation.CRC)
        return Frame(bytes, type, TransferId.read(bytes, 8))
    }

    public sealed class Result {
        public class Ok(public val frame: Frame) : Result()
        public class Rejected(public val violation: Violation) : Result()
    }

    // ---------------------------------------------------------------- encoders

    internal fun allocate(type: MessageType, id: TransferId, payload: Int): ByteArray {
        val total = OVERHEAD.toLong() + payload
        require(payload >= 0 && total <= Int.MAX_VALUE) { "frame too large for a JVM array" }
        val f = ByteArray(total.toInt())
        System.arraycopy(MAGIC, 0, f, 0, 4)
        f[4] = VERSION.toByte()
        f[5] = type.code.toByte()
        id.copyInto(f, 8)
        putU32(f, 24, payload.toLong())
        return f
    }

    internal fun seal(frame: ByteArray): ByteArray {
        val end = frame.size - 4
        putU32(frame, end, Crc32c.of(frame, 0, end).toLong() and 0xFFFFFFFFL)
        return frame
    }

    /** Transfer-bound SHA-256: prefix ‖ H ‖ binding ‖ body (WIRE_FORMAT §2.1). */
    internal fun tag(frame: ByteArray, binding: ByteArray?, bodyOffset: Int, bodyLength: Int): ByteArray {
        val sha = Sha256()
        sha.update(TAG_PREFIX)
        sha.update(frame, 0, HEADER)
        if (binding != null) sha.update(binding)
        if (bodyLength > 0) sha.update(frame, bodyOffset, bodyLength)
        return sha.digest()
    }

    public fun encodeManifest(id: TransferId, length: Long, chunkSize: Long, budget: Long, wholeSha: ByteArray, crcs: IntArray): ByteArray {
        require(wholeSha.size == 32)
        val layout = Capacity.requireLayout(length, chunkSize, budget)
        require(layout.chunkCountInt() == crcs.size) { "CRC count must equal N" }
        val p = 80 + 4 * crcs.size
        val f = allocate(MessageType.MANIFEST, id, p)
        putU64(f, HEADER, length)
        putU32(f, HEADER + 8, chunkSize)
        putU32(f, HEADER + 12, budget)
        System.arraycopy(wholeSha, 0, f, HEADER + 16, 32)
        for (k in crcs.indices) putU32(f, HEADER + 48 + 4 * k, crcs[k].toLong() and 0xFFFFFFFFL)
        val bodyLen = 48 + 4 * crcs.size
        System.arraycopy(tag(f, null, HEADER, bodyLen), 0, f, HEADER + bodyLen, 32)
        return seal(f)
    }

    public fun encodeEmpty(type: MessageType, id: TransferId): ByteArray {
        require(type == MessageType.REQUEST_MANIFEST || type == MessageType.REQUEST_RECOVERY)
        return seal(allocate(type, id, 0))
    }

    /** DATA frame whose chunk bytes are filled by [fill] directly into the frame (no extra copy). */
    public inline fun encodeData(id: TransferId, index: Int, chunkLength: Int, fill: (frame: ByteArray, offset: Int) -> Unit): ByteArray {
        val f = dataFrame(id, index, chunkLength)
        fill(f, HEADER + 4)
        return sealFrame(f)
    }

    @PublishedApi internal fun dataFrame(id: TransferId, index: Int, chunkLength: Int): ByteArray {
        require(index >= 0 && chunkLength > 0)
        val f = allocate(MessageType.DATA, id, 4 + chunkLength)
        putU32(f, HEADER, index.toLong())
        return f
    }

    @PublishedApi internal fun sealFrame(f: ByteArray): ByteArray = seal(f)

    public fun encodeRequestData(id: TransferId, selection: ChunkBitmap): ByteArray {
        require(!selection.isEmpty) { "an empty request is invalid" }
        val f = allocate(MessageType.REQUEST_DATA, id, ChunkBitmap.byteCount(selection.size))
        selection.writeBytes(f, HEADER)
        return seal(f)
    }

    /** RECOVERY_MANIFEST from N concatenated digests and the ordinary tag M. */
    public fun encodeRecovery(id: TransferId, manifestTag: ByteArray, digests: ByteArray): ByteArray {
        require(manifestTag.size == 32 && digests.size % 32 == 0)
        val f = allocate(MessageType.RECOVERY_MANIFEST, id, digests.size + 32)
        System.arraycopy(digests, 0, f, HEADER, digests.size)
        System.arraycopy(tag(f, manifestTag, HEADER, digests.size), 0, f, HEADER + digests.size, 32)
        return seal(f)
    }

    /** Allocates a RECOVERY_MANIFEST frame for N digests, to be filled at `28 + 32·i` and then [sealRecovery]ed. */
    internal fun recoveryFrame(id: TransferId, chunkCount: Int): ByteArray =
        allocate(MessageType.RECOVERY_MANIFEST, id, Math.addExact(Math.multiplyExact(32, chunkCount), 32))

    internal fun sealRecovery(frame: ByteArray, manifestTag: ByteArray): ByteArray {
        val bodyLen = frame.size - OVERHEAD - 32
        System.arraycopy(tag(frame, manifestTag, HEADER, bodyLen), 0, frame, HEADER + bodyLen, 32)
        return seal(frame)
    }

    /** COMPLETE or COMPLETE_ACK bound to M. */
    public fun encodeCompletion(type: MessageType, id: TransferId, manifestTag: ByteArray): ByteArray {
        require(type == MessageType.COMPLETE || type == MessageType.COMPLETE_ACK)
        require(manifestTag.size == 32)
        val f = allocate(type, id, 32)
        System.arraycopy(tag(f, manifestTag, 0, 0), 0, f, HEADER, 32)
        return seal(f)
    }

    // ------------------------------------------------- known-transfer shape checks

    /** REQUEST_MANIFEST / REQUEST_RECOVERY: empty payload. */
    internal fun checkControl(frame: Frame) {
        if (frame.payloadLength != 0) fail(Violation.CONTROL_LENGTH)
    }

    /** DATA shape against the accepted layout; returns the index. */
    internal fun checkData(frame: Frame, layout: ChunkLayout): Int {
        if (frame.payloadLength < 4) fail(Violation.DATA_INDEX_LENGTH)
        val i = u32(frame.bytes, HEADER)
        if (i.toULong() >= layout.chunkCount) fail(Violation.DATA_INDEX)
        val index = i.toInt()
        if ((frame.payloadLength - 4).toLong() != layout.chunkLength(index.toULong()).toLong()) fail(Violation.DATA_LENGTH)
        return index
    }

    /** REQUEST_DATA bitmap for N chunks. */
    internal fun checkRequest(frame: Frame, chunkCount: Int): ChunkBitmap {
        if (frame.payloadLength != ChunkBitmap.byteCount(chunkCount)) fail(Violation.BITMAP_LENGTH)
        val bm = ChunkBitmap.fromBytes(chunkCount, frame.bytes, HEADER, frame.payloadLength) ?: fail(Violation.BITMAP_PADDING)
        if (bm.isEmpty) fail(Violation.BITMAP_EMPTY)
        return bm
    }

    /** RECOVERY_MANIFEST length and tag; returns the N·32 digest list (copied once, bounded by the frame). */
    internal fun checkRecovery(frame: Frame, chunkCount: Int, manifestTag: ByteArray): ByteArray {
        if (frame.payloadLength.toLong() != 32L * (chunkCount + 1L)) fail(Violation.RECOVERY_LENGTH)
        val bodyLen = 32 * chunkCount
        val t = tag(frame.bytes, manifestTag, HEADER, bodyLen)
        if (!Bytes.equal(t, 0, frame.bytes, HEADER + bodyLen, 32)) fail(Violation.RECOVERY_TAG)
        return frame.bytes.copyOfRange(HEADER, HEADER + bodyLen)
    }

    /** COMPLETE / COMPLETE_ACK length and tag. */
    internal fun checkCompletion(frame: Frame, manifestTag: ByteArray) {
        if (frame.payloadLength != 32) fail(Violation.COMPLETION_LENGTH)
        val t = tag(frame.bytes, manifestTag, 0, 0)
        if (!Bytes.equal(t, 0, frame.bytes, HEADER, 32)) fail(Violation.COMPLETION_TAG)
    }

    // ---------------------------------------------------------------- numbers

    internal fun u32(b: ByteArray, o: Int): Long =
        ((b[o].toLong() and 0xFF) shl 24) or ((b[o + 1].toLong() and 0xFF) shl 16) or
            ((b[o + 2].toLong() and 0xFF) shl 8) or (b[o + 3].toLong() and 0xFF)

    internal fun u64(b: ByteArray, o: Int): ULong = ((u32(b, o) shl 32) or u32(b, o + 4)).toULong()

    internal fun putU32(b: ByteArray, o: Int, v: Long) {
        b[o] = (v ushr 24).toByte(); b[o + 1] = (v ushr 16).toByte(); b[o + 2] = (v ushr 8).toByte(); b[o + 3] = v.toByte()
    }

    internal fun putU64(b: ByteArray, o: Int, v: Long) {
        putU32(b, o, v ushr 32)
        putU32(b, o + 4, v)
    }
}
