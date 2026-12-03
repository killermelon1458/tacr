package tacr.core

import java.io.Closeable
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.channels.FileChannel

/**
 * Read-only byte range of exact logical [length]. Reads are positional, bounded
 * and exact. Implementations must reject any range outside `[0, length)`.
 */
public interface ByteSource : Closeable {
    public val length: Long

    /** Reads exactly [count] bytes at [position] into [dst]; throws [ShortReadException] if unavailable. */
    @Throws(IOException::class)
    public fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int)

    override fun close() {}
}

/**
 * Writable byte range of exact logical [length] with a durability barrier.
 * Bytes written are durable only after [sync] returns normally.
 */
public interface ByteDestination : ByteSource {
    @Throws(IOException::class)
    public fun write(position: Long, src: ByteArray, offset: Int, count: Int)

    /** Durability barrier: all prior writes are durable when this returns. */
    @Throws(IOException::class)
    public fun sync()
}

/** The source or destination ended before the requested range was read. */
public class ShortReadException(message: String) : IOException(message)

/** A non-retryable storage failure. Active work on the affected transfer ends. */
public open class FatalStorageException(message: String, cause: Throwable? = null) : IOException(message, cause)

/** Bounded read-only view `[start, start+length)` of another source; no copy. */
public open class SourceView(
    private val base: ByteSource,
    private val start: Long,
    final override val length: Long,
) : ByteSource {
    init {
        Checked.range(start, length, base.length)
    }

    override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        base.readFully(Checked.add(start, position), dst, offset, count)
    }
}

/** Bounded writable view of another destination; translation is checked and never escapes the view. */
public class DestinationView(
    private val base: ByteDestination,
    private val start: Long,
    override val length: Long,
) : ByteDestination {
    init {
        Checked.range(start, length, base.length)
    }

    override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        base.readFully(Checked.add(start, position), dst, offset, count)
    }

    override fun write(position: Long, src: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        base.write(Checked.add(start, position), src, offset, count)
    }

    override fun sync(): Unit = base.sync()
}

/** In-memory source. Not durable. */
public class MemorySource(private val bytes: ByteArray) : ByteSource {
    override val length: Long get() = bytes.size.toLong()

    override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        Checked.slice(dst.size, offset, count)
        System.arraycopy(bytes, position.toInt(), dst, offset, count)
    }
}

/** In-memory destination of bounded size. [sync] is a no-op: this adapter makes no crash-persistence claim. */
public class MemoryDestination(size: Int) : ByteDestination {
    private val bytes = ByteArray(size)
    override val length: Long get() = bytes.size.toLong()

    override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        Checked.slice(dst.size, offset, count)
        System.arraycopy(bytes, position.toInt(), dst, offset, count)
    }

    override fun write(position: Long, src: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        Checked.slice(src.size, offset, count)
        System.arraycopy(src, offset, bytes, position.toInt(), count)
    }

    override fun sync() {}

    public fun snapshot(): ByteArray = bytes.copyOf()
}

/**
 * File-backed source using positional [FileChannel] reads (available on all
 * Android API levels). The logical length is fixed at open; a file that
 * shrinks later produces [ShortReadException] rather than short data.
 */
public class FileSource(file: File) : ByteSource {
    private val raf = RandomAccessFile(file, "r")
    private val channel: FileChannel = raf.channel
    override val length: Long = raf.length()

    override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        FileIo.readFully(channel, position, dst, offset, count)
    }

    override fun close() {
        raf.close()
    }
}

/**
 * File-backed destination of exact logical length. Creation sizes the file
 * (sparse where supported). [sync] calls `FileChannel.force(true)`, so data
 * and size metadata are durable under the platform's fsync contract.
 *
 * Failure model: a write interrupted by a crash or power loss may damage
 * bytes in the same device sectors as the written range, including bytes of
 * neighbouring chunks. The adapter cannot bound the affected ranges, so the
 * engine revalidates every validated chunk after an unclean restart.
 */
public class FileDestination private constructor(
    private val raf: RandomAccessFile,
    override val length: Long,
) : ByteDestination {
    private val channel: FileChannel = raf.channel

    override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        FileIo.readFully(channel, position, dst, offset, count)
    }

    override fun write(position: Long, src: ByteArray, offset: Int, count: Int) {
        Checked.range(position, count.toLong(), length)
        Checked.slice(src.size, offset, count)
        val buffer = ByteBuffer.wrap(src, offset, count)
        var at = position
        while (buffer.hasRemaining()) {
            val n = channel.write(buffer, at)
            at += n
        }
    }

    override fun sync() {
        channel.force(true)
    }

    override fun close() {
        raf.close()
    }

    public companion object {
        /** Creates or truncates/extends [file] to exactly [length] bytes. */
        public fun create(file: File, length: Long): FileDestination {
            require(length >= 0)
            val raf = RandomAccessFile(file, "rw")
            try {
                raf.setLength(length)
                raf.channel.force(true)
            } catch (e: IOException) {
                raf.close()
                throw e
            }
            return FileDestination(raf, length)
        }

        /** Reopens an existing destination; its size must equal [length]. */
        public fun open(file: File, length: Long): FileDestination {
            if (!file.isFile) throw FatalStorageException("destination missing: $file")
            val raf = RandomAccessFile(file, "rw")
            if (raf.length() != length) {
                raf.close()
                throw FatalStorageException("destination size ${file.length()} != $length")
            }
            return FileDestination(raf, length)
        }
    }
}

internal object FileIo {
    fun readFully(channel: FileChannel, position: Long, dst: ByteArray, offset: Int, count: Int) {
        Checked.slice(dst.size, offset, count)
        val buffer = ByteBuffer.wrap(dst, offset, count)
        var at = position
        while (buffer.hasRemaining()) {
            val n = channel.read(buffer, at)
            if (n < 0) throw ShortReadException("end of file at $at")
            at += n
        }
    }
}
