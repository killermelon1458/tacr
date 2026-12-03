package tacr.core

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import tacr.Fixtures
import tacr.asList
import tacr.asMap
import tacr.hex
import java.io.File
import java.math.BigInteger
import java.nio.file.Files
import java.util.Random

class ChunkMathTest {
    private fun u(s: Any?): ULong = (s as String).toULong()

    @Test
    fun fixtureLayouts() {
        val math = Fixtures.load("chunk-math.json")
        for (v in math["layouts"].asList()) {
            val m = v.asMap()
            val layout = ChunkLayout(u(m["L"]), u(m["C"]))
            assertEquals(u(m["N"]), layout.chunkCount, "N for $m")
            assertEquals(u(m["bitmap_bytes"]), layout.bitmapBytes)
            for (r in m["ranges"].asList()) {
                val rr = r.asMap()
                val i = u(rr["i"])
                assertEquals(u(rr["offset"]), layout.offset(i))
                assertEquals(u(rr["length"]), layout.chunkLength(i))
            }
        }
        for (v in math["invalid_layouts"].asList()) {
            val m = v.asMap()
            assertThrows<IllegalArgumentException> {
                ChunkLayout.of((m["L"] as String).toLong(), (m["C"] as String).toLong())
            }
        }
    }

    @Test
    fun boundaries() {
        for (c in listOf(1uL, 2uL, 7uL, 9uL, 17uL, 64uL, 1000uL, 65537uL)) {
            for (l in listOf(0uL, 1uL, c - 1uL, c, c + 1uL, 3uL * c, 3uL * c + 1uL, 3uL * c - 1uL)) {
                checkLayout(ChunkLayout(l, c))
            }
        }
        // C > L
        assertEquals(1uL, ChunkLayout(5uL, 100uL).chunkCount)
        assertEquals(5uL, ChunkLayout(5uL, 100uL).chunkLength(0uL))
        // Representable maximums and layouts far beyond any V1 cap.
        val max = ULong.MAX_VALUE
        val l1 = ChunkLayout(max, max)
        assertEquals(1uL, l1.chunkCount)
        val l2 = ChunkLayout(max, 2uL)
        assertEquals(max / 2uL + 1uL, l2.chunkCount)
        assertEquals(1uL, l2.chunkLength(l2.chunkCount - 1uL))
        assertEquals(max - 1uL, l2.offset(l2.chunkCount - 1uL))
        // V1 rejects N > Ncap; generic math does not care.
        val beyondV1 = ChunkLayout(1uL shl 40, 3uL)
        assertEquals(((1uL shl 40) + 2uL) / 3uL, beyondV1.chunkCount)
        // invalid indexes
        assertThrows<IndexOutOfBoundsException> { ChunkLayout(10uL, 3uL).offset(4uL) }
        assertThrows<IndexOutOfBoundsException> { ChunkLayout(0uL, 3uL).offset(0uL) }
        assertThrows<IllegalArgumentException> { ChunkLayout(10uL, 0uL) }
        assertThrows<IllegalArgumentException> { ChunkLayout.of(10, -3) }
        assertThrows<IllegalArgumentException> { ChunkLayout.of(-10, 3) }
        // checked native conversions
        assertThrows<ArithmeticException> { ChunkLayout(max, 1uL).chunkCountInt() }
        assertThrows<ArithmeticException> { ChunkLayout(max, 1uL).lengthLong() }
        assertThrows<IndexOutOfBoundsException> { ChunkLayout(10uL, 1uL).offsetLong(-1) }
        assertThrows<ArithmeticException> { Checked.add(Long.MAX_VALUE, 1) }
        assertThrows<IndexOutOfBoundsException> { Checked.range(Long.MAX_VALUE, 2, Long.MAX_VALUE) }
        assertThrows<IndexOutOfBoundsException> { Checked.range(-1, 0, 10) }
        assertThrows<IndexOutOfBoundsException> { Checked.range(5, 6, 10) }
    }

    /** Partition property checked with BigInteger as an independent derivation. */
    private fun checkLayout(layout: ChunkLayout) {
        val l = BigInteger(layout.length.toString())
        val c = BigInteger(layout.chunkSize.toString())
        val n = l.add(c).subtract(BigInteger.ONE).divide(c)
        assertEquals(n.toString(), layout.chunkCount.toString())
        if (layout.chunkCount > 100_000uL) return
        var expect = 0uL
        var i = 0uL
        while (i < layout.chunkCount) {
            assertEquals(expect, layout.offset(i), "contiguous")
            val len = layout.chunkLength(i)
            assertTrue(len > 0uL && len <= layout.chunkSize)
            if (i + 1uL < layout.chunkCount) assertEquals(layout.chunkSize, len, "only last may be short")
            expect += len
            i++
        }
        assertEquals(layout.length, expect, "coverage")
    }

    @Test
    fun randomizedProperties() {
        val seed = 20261203L
        val r = Random(seed)
        repeat(2000) {
            val c = (when (r.nextInt(3)) { 0 -> 1 + r.nextInt(16); 1 -> 1 + r.nextInt(5000); else -> 1 + r.nextInt(Int.MAX_VALUE) }).toULong()
            val l = (when (r.nextInt(3)) { 0 -> r.nextInt(100).toLong(); 1 -> r.nextInt(1_000_000).toLong(); else -> r.nextLong() ushr 1 }).toULong()
            checkLayout(ChunkLayout(l, c))
            // big random layouts: check the boundary indexes only
            val big = ChunkLayout(r.nextLong().toULong(), (r.nextLong().toULong() % 1_000_000uL) + 1uL)
            if (big.chunkCount > 0uL) {
                val last = big.chunkCount - 1uL
                assertEquals(big.length, big.offset(last) + big.chunkLength(last), "seed $seed")
            }
        }
    }
}

class IntegrityTest {
    @Test
    fun fixtureVectors() {
        val integrity = Fixtures.load("integrity.json")
        for (v in integrity["vectors"].asList()) {
            val m = v.asMap()
            val data = hex(m["input_hex"] as String)
            assertEquals(m["crc32c"], "%08x".format(Crc32c.of(data)))
            assertEquals(m["sha256"], Bytes.hex(Sha256.of(data)))
        }
        val col = integrity["collision"].asMap()
        val a = hex(col["original_hex"] as String)
        val b = hex(col["modified_hex"] as String)
        assertEquals(Crc32c.of(a), Crc32c.of(b))
        assertFalse(Sha256.of(a).contentEquals(Sha256.of(b)))
        assertEquals(0xE3069283.toInt(), Crc32c.of("123456789".toByteArray()))
        assertEquals(0, Crc32c.of(ByteArray(0)))
    }

    /** Independent derivation: compare against the JDK's java.util.zip.CRC32C (test JVM only). */
    @Test
    fun matchesJdkCrc32cAcrossSplits() {
        val r = Random(7)
        repeat(300) {
            val data = ByteArray(r.nextInt(3000)).also { r.nextBytes(it) }
            val jdk = java.util.zip.CRC32C().apply { update(data) }.value.toInt()
            assertEquals(jdk, Crc32c.of(data))
            val inc = Crc32c()
            var p = 0
            while (p < data.size) {
                val n = minOf(data.size - p, r.nextInt(37) + 1)
                if (r.nextBoolean()) inc.update(data, p, n) else for (k in p until p + n) inc.update(data[k].toInt() and 0xFF)
                p += n
            }
            assertEquals(jdk, inc.value())
            val sha = Sha256()
            p = 0
            while (p < data.size) { val n = minOf(data.size - p, r.nextInt(100) + 1); sha.update(data, p, n); p += n }
            assertArrayEquals(java.security.MessageDigest.getInstance("SHA-256").digest(data), sha.digest())
        }
    }
}

class StorageTest {
    @Test
    fun viewsTranslateAndBound() {
        val base = ByteArray(100) { it.toByte() }
        val src = MemorySource(base)
        val view = SourceView(src, 10, 20)
        val out = ByteArray(5)
        view.readFully(15, out, 0, 5)
        assertArrayEquals(byteArrayOf(25, 26, 27, 28, 29), out)
        assertThrows<IndexOutOfBoundsException> { view.readFully(16, out, 0, 5) }
        assertThrows<IndexOutOfBoundsException> { view.readFully(-1, out, 0, 1) }
        assertThrows<IndexOutOfBoundsException> { view.readFully(Long.MAX_VALUE, out, 0, 1) }
        assertThrows<IndexOutOfBoundsException> { SourceView(src, 90, 11) }
        assertThrows<IndexOutOfBoundsException> { SourceView(src, Long.MAX_VALUE, 1) }
        val dest = MemoryDestination(50)
        val dv = DestinationView(dest, 40, 10)
        dv.write(0, byteArrayOf(1, 2, 3), 0, 3)
        assertEquals(1, dest.snapshot()[40])
        assertThrows<IndexOutOfBoundsException> { dv.write(8, byteArrayOf(1, 2, 3), 0, 3) }
        assertThrows<IndexOutOfBoundsException> { dv.write(0, byteArrayOf(1, 2, 3), 2, 3) }
        // nested view
        val nested = DestinationView(dv, 5, 5)
        nested.write(4, byteArrayOf(9), 0, 1)
        assertEquals(9, dest.snapshot()[49])
        assertThrows<IndexOutOfBoundsException> { nested.write(5, byteArrayOf(9), 0, 1) }
    }

    @Test
    fun fileAdapters() {
        val dir = Files.createTempDirectory("tacr-core").toFile()
        try {
            val f = File(dir, "d")
            val d = FileDestination.create(f, 1000)
            d.write(990, ByteArray(10) { 7 }, 0, 10)
            d.sync()
            d.close()
            val s = FileSource(f)
            assertEquals(1000, s.length)
            val buf = ByteArray(10)
            s.readFully(990, buf, 0, 10)
            assertTrue(buf.all { it == 7.toByte() })
            assertThrows<IndexOutOfBoundsException> { s.readFully(995, buf, 0, 10) }
            s.close()
            // view of a file: no copy
            val v = SourceView(FileSource(f), 990, 10)
            v.readFully(0, buf, 0, 10)
            v.close()
            assertThrows<FatalStorageException> { FileDestination.open(f, 999) }
            // shortened file -> short read
            val s2 = FileSource(f)
            java.io.RandomAccessFile(f, "rw").use { it.setLength(500) }
            assertThrows<ShortReadException> { s2.readFully(900, buf, 0, 10) }
            s2.close()
        } finally {
            dir.deleteRecursively()
        }
    }
}

class BitmapTest {
    @Test
    fun lsbFirstAndPadding() {
        val b = ChunkBitmap.of(10, listOf(0, 3, 8))
        assertArrayEquals(hex("0901"), b.toBytes())
        assertEquals(b, ChunkBitmap.fromBytes(10, hex("0901")))
        assertNull(ChunkBitmap.fromBytes(10, hex("0904")), "high bit")
        assertNull(ChunkBitmap.fromBytes(10, hex("09")), "short")
        assertNull(ChunkBitmap.fromBytes(10, hex("090100")), "long")
        assertEquals(0, ChunkBitmap.fromBytes(0, ByteArray(0))!!.size)
        val r = Random(3)
        repeat(200) {
            val n = r.nextInt(300)
            val set = (0 until n).filter { r.nextInt(3) == 0 }
            val bm = ChunkBitmap.of(n, set)
            assertEquals(set.size, bm.cardinality)
            assertEquals(bm, ChunkBitmap.fromBytes(n, bm.toBytes()))
            val got = ArrayList<Int>(); var i = bm.nextSet(0); while (i >= 0) { got.add(i); i = bm.nextSet(i + 1) }
            assertEquals(set, got)
            val comp = bm.complement()
            assertEquals(n - set.size, comp.cardinality)
            var j = bm.nextClear(0); val clear = ArrayList<Int>(); while (j >= 0) { clear.add(j); j = bm.nextClear(j + 1) }
            assertEquals((0 until n).filter { it !in set }, clear)
        }
    }
}

class ReconstructionTest {
    @Test
    fun arbitraryOrderReconstructionAndBoundedPass() {
        val r = Random(11)
        repeat(50) {
            val size = r.nextInt(5000)
            val c = 1 + r.nextInt(700)
            val obj = ByteArray(size).also { r.nextBytes(it) }
            val layout = ChunkLayout.of(size.toLong(), c.toLong())
            val n = layout.chunkCountInt()
            // sender side: per-chunk CRC + whole SHA, small steps
            val crcs = IntArray(n)
            val pass = ChunkPass(MemorySource(obj), layout, null, true, false, true, ByteArray(1 + r.nextInt(64))) { i, crc, _ -> crcs[i] = crc }
            while (!pass.step(1 + r.nextInt(200).toLong())) { }
            assertArrayEquals(Sha256.of(obj), pass.wholeDigest())
            // receiver side: arbitrary order with duplicates and corruption
            val dest = MemoryDestination(size)
            val rec = Reconstructor(layout, dest, ChunkBitmap(n))
            val commits = ArrayList<Int>()
            val pub = object : ProgressPublisher { override fun commit(index: Int) { commits.add(index) } }
            val order = (0 until n).shuffled(r) + (0 until n).shuffled(r)
            for (i in order) {
                val off = layout.offsetLong(i).toInt()
                val len = layout.chunkLengthInt(i)
                if (r.nextInt(4) == 0 && !rec.validated[i]) {
                    val bad = obj.copyOfRange(off, off + len); bad[0] = (bad[0] + 1).toByte()
                    assertEquals(ChunkOutcome.CRC_MISMATCH, rec.offer(i, bad, 0, len, ChunkExpectation(crcs[i]), pub))
                }
                val expectOutcome = if (rec.validated[i]) ChunkOutcome.ALREADY_VALID else ChunkOutcome.STORED
                assertEquals(expectOutcome, rec.offer(i, obj, off, len, ChunkExpectation(crcs[i]), pub))
            }
            assertTrue(rec.validated.isFull)
            assertEquals(n, commits.size)
            assertArrayEquals(obj, dest.snapshot())
            if (n > 0 && size > layout.chunkLengthInt(0)) {
                assertTrue(rec.invalidate(0))
                assertEquals(ChunkOutcome.LENGTH_MISMATCH, rec.offer(0, obj, 0, layout.chunkLengthInt(0) + 1, ChunkExpectation(crcs[0]), pub))
                assertEquals(ChunkOutcome.LENGTH_MISMATCH, rec.offer(0, obj, 0, layout.chunkLengthInt(0) - 1, ChunkExpectation(crcs[0]), pub))
                assertFalse(rec.validated[0])
            }
        }
    }

    @Test
    fun shaChecksAndCollisionFixture() {
        val a = hex("616263646566676869")
        val b = hex("6062636465ca087951")
        val layout = ChunkLayout.of(9, 9)
        val rec = Reconstructor(layout, MemoryDestination(9), ChunkBitmap(1))
        val pub = object : ProgressPublisher { override fun commit(index: Int) {} }
        // CRC alone cannot detect the collision
        assertEquals(ChunkOutcome.STORED, rec.classify(0, b, 0, 9, ChunkExpectation(Crc32c.of(a))))
        assertEquals(ChunkOutcome.SHA_MISMATCH, rec.classify(0, b, 0, 9, ChunkExpectation(Crc32c.of(a), Sha256.of(a))))
        assertEquals(ChunkOutcome.INCONSISTENT, rec.classify(0, a, 0, 9, ChunkExpectation(Crc32c.of(a) xor 1, Sha256.of(a))))
        assertEquals(ChunkOutcome.CRC_MISMATCH, rec.classify(0, a, 0, 9, ChunkExpectation(Crc32c.of(a) xor 1, Sha256.of(b))))
        assertEquals(ChunkOutcome.STORED, rec.offer(0, a, 0, 9, ChunkExpectation(Crc32c.of(a), Sha256.of(a)), pub))
        // a failing commit leaves the bit clear
        val rec2 = Reconstructor(layout, MemoryDestination(9), ChunkBitmap(1))
        val failing = object : ProgressPublisher { override fun commit(index: Int) { throw java.io.IOException("x") } }
        assertThrows<java.io.IOException> { rec2.offer(0, a, 0, 9, ChunkExpectation(Crc32c.of(a)), failing) }
        assertFalse(rec2.validated[0])
    }

    @Test
    fun scanSubsetWithPerChunkSha() {
        val obj = ByteArray(100) { it.toByte() }
        val layout = ChunkLayout.of(100, 17)
        val sel = ChunkBitmap.of(6, listOf(1, 5))
        val seen = ArrayList<Int>()
        val pass = ChunkPass(MemorySource(obj), layout, sel, true, true, false, ByteArray(4)) { i, crc, sha ->
            seen.add(i)
            val off = i * 17; val len = layout.chunkLengthInt(i)
            assertEquals(Crc32c.of(obj, off, len), crc)
            assertArrayEquals(Sha256.of(obj, off, len), sha)
        }
        while (!pass.step(3)) { }
        assertEquals(listOf(1, 5), seen)
        assertEquals(17L + 15L, pass.bytesRead)
        // empty object pass completes immediately with the empty digest
        val empty = ChunkPass(MemorySource(ByteArray(0)), ChunkLayout.of(0, 5), null, true, false, true, ByteArray(8)) { _, _, _ -> fail<Unit>() }
        assertTrue(empty.isFinished)
        assertArrayEquals(Sha256.EMPTY, empty.wholeDigest())
    }
}
