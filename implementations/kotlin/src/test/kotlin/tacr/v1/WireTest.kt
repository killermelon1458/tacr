package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import tacr.Fixtures
import tacr.asList
import tacr.asMap
import tacr.core.ChunkBitmap
import tacr.core.ChunkLayout
import tacr.core.Crc32c
import tacr.core.Sha256
import tacr.hex
import java.util.Random

class WireFixtureTest {
    private val max = Wire.MAX_WIRE_FRAME
    private fun ok(bytes: ByteArray): Frame = (Wire.decode(bytes, max) as Wire.Result.Ok).frame
    private fun manifest(name: String): Manifest =
        (Manifest.parse(ok(Fixtures.frame(name))) as Manifest.ParseResult.Ok).manifest

    @Test
    fun decodeAndReencodeEveryGoldenFrame() {
        val vectors = Fixtures.wire["vectors"].asList().map { it.asMap() }
        var count = 0
        for (v in vectors) {
            val name = v["name"] as String
            val bytes = Fixtures.frame(name)
            val frame = ok(bytes)
            val expected = v["expected"].asMap()
            val reencoded: ByteArray = when (frame.type) {
                MessageType.MANIFEST -> {
                    val m = manifest(name)
                    assertEquals((expected["L"] as Long), m.length, name)
                    assertEquals((expected["C"] as Long), m.chunkSize, name)
                    assertEquals((expected["B"] as Long), m.budget, name)
                    val src = Fixtures.sources[name]!!
                    val layout = ChunkLayout.of(src.size.toLong(), m.chunkSize)
                    val crcs = IntArray(layout.chunkCountInt()) { Crc32c.of(src, layout.offsetLong(it).toInt(), layout.chunkLengthInt(it)) }
                    Wire.encodeManifest(frame.transferId, src.size.toLong(), m.chunkSize, m.budget, Sha256.of(src), crcs)
                }
                MessageType.REQUEST_MANIFEST, MessageType.REQUEST_RECOVERY -> Wire.encodeEmpty(frame.type, frame.transferId)
                MessageType.DATA -> {
                    val m = manifest(v["manifest"] as String)
                    val i = Wire.checkData(frame, m.layout)
                    assertEquals(expected["index"], i.toLong())
                    val src = Fixtures.sources[v["manifest"] as String]!!
                    val off = m.layout.offsetLong(i).toInt(); val len = m.layout.chunkLengthInt(i)
                    val chunk = frame.bytes.copyOfRange(32, 32 + len)
                    assertEquals(expected["different_bytes"] == true, !chunk.contentEquals(src.copyOfRange(off, off + len)))
                    assertEquals(m.crc(i), Crc32c.of(chunk), "collision chunk keeps the CRC")
                    Wire.encodeData(frame.transferId, i, len) { f, o -> System.arraycopy(chunk, 0, f, o, len) }
                }
                MessageType.REQUEST_DATA -> {
                    val m = manifest(v["manifest"] as String)
                    val bm = Wire.checkRequest(frame, m.chunkCount)
                    val idx = expected["indexes"].asList().map { (it as Long).toInt() }
                    assertEquals(ChunkBitmap.of(m.chunkCount, idx), bm)
                    Wire.encodeRequestData(frame.transferId, ChunkBitmap.of(m.chunkCount, idx))
                }
                MessageType.RECOVERY_MANIFEST -> {
                    val m = manifest(v["manifest"] as String)
                    val src = Fixtures.sources[v["manifest"] as String]!!
                    val digests = ByteArray(32 * m.chunkCount)
                    for (i in 0 until m.chunkCount) System.arraycopy(Sha256.of(src, m.layout.offsetLong(i).toInt(), m.layout.chunkLengthInt(i)), 0, digests, 32 * i, 32)
                    assertArrayEquals(digests, Wire.checkRecovery(frame, m.chunkCount, m.tag()))
                    Wire.encodeRecovery(frame.transferId, m.tag(), digests)
                }
                MessageType.COMPLETE, MessageType.COMPLETE_ACK -> {
                    val m = manifest(v["manifest"] as String)
                    Wire.checkCompletion(frame, m.tag())
                    Wire.encodeCompletion(frame.type, frame.transferId, m.tag())
                }
            }
            assertArrayEquals(bytes, reencoded, "byte-exact re-encoding of $name")
            val pre = v["preimage_hex"] as String?
            if (pre != null) {
                val preimage = hex(pre)
                assertArrayEquals(Wire.TAG_PREFIX, preimage.copyOfRange(0, 15))
                assertArrayEquals(bytes.copyOfRange(0, 28), preimage.copyOfRange(15, 43), "H is the exact header")
                assertArrayEquals(Sha256.of(preimage), bytes.copyOfRange(bytes.size - 36, bytes.size - 4), "tag = SHA(preimage)")
            }
            count++
        }
        assertEquals(30, count)
    }

    @Test
    fun statelessInvalidFixtures() {
        for (v in Fixtures.load("invalid-messages.json")["vectors"].asList().map { it.asMap() }) {
            if (v["state"] != null || v["manifest"] != null) continue
            val expected = (v["expected_violation"] ?: v["expected_first_check"]) as String
            val bytes = hex(v["frame_hex"] as String)
            val got = when (val r = Wire.decode(bytes, v["local_cap"] as Long)) {
                is Wire.Result.Rejected -> r.violation
                is Wire.Result.Ok -> if (r.frame.type == MessageType.MANIFEST) (Manifest.parse(r.frame) as? Manifest.ParseResult.Rejected)?.violation else Violation.UNKNOWN
            }
            assertEquals(expected, got?.fixtureName, v["name"] as String)
        }
    }

    @Test
    fun truncationAtEveryBoundaryAndExtraBytes() {
        for ((name, bytes) in Fixtures.frames) {
            for (len in 0 until bytes.size) {
                val r = Wire.decode(bytes.copyOf(len), max)
                assertTrue(r is Wire.Result.Rejected, "$name truncated to $len")
                val v = (r as Wire.Result.Rejected).violation
                assertTrue(v == Violation.FRAME_SIZE || v == Violation.PAYLOAD_LENGTH, "$name/$len -> $v")
            }
            val extra = bytes.copyOf(bytes.size + 1)
            assertEquals(Violation.PAYLOAD_LENGTH, (Wire.decode(extra, max) as Wire.Result.Rejected).violation)
            // local cap boundary
            assertTrue(Wire.decode(bytes, bytes.size.toLong()) is Wire.Result.Ok)
            assertEquals(Violation.FRAME_SIZE, (Wire.decode(bytes, bytes.size - 1L) as Wire.Result.Rejected).violation)
        }
    }

    @Test
    fun independentManifestBoundaryChecks() {
        val id = TransferId(ByteArray(16))
        fun man(l: Long, c: Long, b: Long, n: Int = Capacity.chunkCount(l, c).toInt(), digest: ByteArray = Sha256.EMPTY): ByteArray {
            // hand-built manifest, independent of encodeManifest's precondition
            val f = Wire.allocate(MessageType.MANIFEST, id, 80 + 4 * n)
            Wire.putU64(f, 28, l); Wire.putU32(f, 36, c); Wire.putU32(f, 40, b)
            System.arraycopy(digest, 0, f, 44, 32)
            val bodyLen = 48 + 4 * n
            System.arraycopy(Wire.tag(f, null, 28, bodyLen), 0, f, 28 + bodyLen, 32)
            return Wire.seal(f)
        }
        fun verdict(bytes: ByteArray): Violation? = (Manifest.parse(ok(bytes)) as? Manifest.ParseResult.Rejected)?.violation
        // exactly fitting ordinary and recovery budgets
        assertNull(verdict(man(1, 1, 116, digest = Sha256.of(byteArrayOf(0)))))
        assertEquals(Violation.ORDINARY_BUDGET, verdict(man(1, 1, 115)))
        assertNull(verdict(man(27, 9, 160, digest = ByteArray(32))))
        assertEquals(Violation.RECOVERY_BUDGET, verdict(man(4, 1, 159, digest = ByteArray(32))))
        assertEquals(Violation.DECLARED_BUDGET, verdict(man(0, 1, 111, n = 0)))
        assertEquals(Violation.CHUNK_SIZE, verdict(man(0, 0, 112, n = 0)))
        assertEquals(Violation.CHUNK_SIZE, verdict(man(0, 77, 112, n = 0)))
        assertNull(verdict(man(0, 76, 112, n = 0)))
        assertEquals(Violation.EMPTY_DIGEST, verdict(man(0, 1, 112, n = 0, digest = ByteArray(32))))
        // impossible L: u64 above 2^61-1 caught before arithmetic, even with a huge C
        assertEquals(Violation.OBJECT_LENGTH, verdict(man(-1, 0xFFFFFFFFL - 36, 0xFFFFFFFFL, n = 0)))
        assertEquals(Violation.OBJECT_LENGTH, verdict(man(1L shl 61, 1, 0xFFFFFFFFL, n = 0)))
        // N disagreeing with P (huge decoded L, tiny frame) rejected before any list copy
        assertEquals(Violation.MANIFEST_LENGTH, verdict(man((1L shl 61) - 1, 1, 0xFFFFFFFFL, n = 0)))
        assertEquals(Violation.MANIFEST_LENGTH, verdict(man(10, 3, 200, n = 3)))
        assertEquals(Violation.MANIFEST_LENGTH, verdict(man(10, 3, 200, n = 5)))
        // B larger than C+36
        assertNull(verdict(man(10, 3, 5000, digest = ByteArray(32))))
    }

    @Test
    fun capacityFixtures() {
        val math = Fixtures.load("chunk-math.json")
        for (v in math["capacities"].asList().map { it.asMap() }) {
            val b = (v["B"] as String).toLong(); val c = (v["C"] as String).toLong()
            assertEquals(v["valid"], Capacity.validBudgetAndChunk(b, c), "$v")
            assertEquals((v["Ncap"] as String?)?.toLong(), Capacity.maxChunks(b, c), "$v")
            assertEquals((v["Lcap"] as String?)?.toLong(), Capacity.maxObjectLength(b, c), "$v")
        }
        for (v in math["admissions"].asList().map { it.asMap() }) {
            val l = (v["L"] as String).toLong(); val c = (v["C"] as String).toLong(); val b = (v["B"] as String).toLong()
            assertEquals(v["valid"], Capacity.fits(l, c, b), "$v")
            if (c > 0) assertEquals((v["N"] as String).toLong(), Capacity.chunkCount(l, c))
        }
        // independent enumeration of Ncap by frame-size search
        for (b in 112L..3000L) {
            var n = 0L
            while (maxOf(112 + 4 * (n + 1), 64 + 32 * (n + 1)) <= b) n++
            assertEquals(n, Capacity.maxChunks(b, 1))
        }
        // minimum budget and tight-profile search
        assertEquals(116L, Capacity.minimumBudget(80, 80))
        assertEquals(65536L, Capacity.minimumBudget(134013000, 65500).let { if (it!! <= 65536) 65536L else it })
        for (l in listOf(0L, 1L, 80L, 81L, 1000L, 1_000_000L, 134_013_000L, 1L shl 40, 576460734452465775L)) {
            val (c, b) = Capacity.tightProfile(l)!!
            assertEquals(c + 36, b)
            assertTrue(Capacity.fits(l, c, b))
            if (c > 76) assertFalse(Capacity.fits(l, c - 1, c + 35), "minimal for $l")
            val s = Capacity.smallestChunkSize(l, b)!!
            assertTrue(Capacity.fits(l, s, b) && (s == 1L || !Capacity.fits(l, s - 1, b)))
        }
        assertNull(Capacity.tightProfile(576460734452465776L))
        assertNull(Capacity.smallestChunkSize(1, 115))
        // policy is independent of feasibility: a valid layout can still exceed a local quota
        assertTrue(Capacity.fits(1L shl 30, 65500, 65536 * 16))
    }

    @Test
    fun fuzzNeverThrowsUnexpectedly() {
        val seed = 99L
        val r = Random(seed)
        val bases = Fixtures.frames.values.toList()
        repeat(20000) {
            val bytes = if (r.nextBoolean()) ByteArray(r.nextInt(200)).also { r.nextBytes(it) } else {
                val b = bases[r.nextInt(bases.size)].copyOf()
                repeat(1 + r.nextInt(4)) { b[r.nextInt(b.size)] = r.nextInt(256).toByte() }
                // keep a valid CRC half the time so field checks are exercised
                if (r.nextBoolean() && b.size >= 32) { Wire.putU32(b, 24, (b.size - 32).toLong()); Wire.seal(b) }
                b
            }
            when (val res = Wire.decode(bytes, max)) {
                is Wire.Result.Ok -> if (res.frame.type == MessageType.MANIFEST) Manifest.parse(res.frame)
                is Wire.Result.Rejected -> {}
            }
        }
    }
}
