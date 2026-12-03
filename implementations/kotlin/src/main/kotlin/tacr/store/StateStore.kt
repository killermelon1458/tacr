package tacr.store

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.RandomAccessFile

/**
 * Durable, per-key store of small named blobs. Each [write] and [delete] is
 * an atomic, durable publication when it returns: after a crash, a blob holds
 * either its previous or its new content, never a mixture. The engine builds
 * its recoverable commit ordering on this primitive. Content is opaque.
 */
public interface StateStore {
    public fun keys(): List<String>
    public fun names(key: String): List<String>

    @Throws(IOException::class)
    public fun read(key: String, name: String): ByteArray?

    /**
     * Bounded read: throws [BlobTooLargeException] instead of returning (or
     * allocating) more than [maxBytes] bytes. Stores backed by untrusted media
     * must override this to check the size before allocating.
     */
    @Throws(IOException::class)
    public fun read(key: String, name: String, maxBytes: Int): ByteArray? {
        val b = read(key, name) ?: return null
        if (b.size > maxBytes) throw BlobTooLargeException("$key/$name exceeds $maxBytes bytes")
        return b
    }

    @Throws(IOException::class)
    public fun write(key: String, name: String, data: ByteArray)

    @Throws(IOException::class)
    public fun delete(key: String, name: String)

    /** Removes an empty key container. */
    @Throws(IOException::class)
    public fun deleteKey(key: String)

    /**
     * Starts a session: returns true when the previous session ended with [endSession]
     * (or the store is new), then durably marks the session open.
     */
    @Throws(IOException::class)
    public fun beginSession(): Boolean

    /** Durably records an orderly shutdown. */
    @Throws(IOException::class)
    public fun endSession()
}

/** A stored blob is larger than the reader's bound (treated as corrupt local metadata). */
public class BlobTooLargeException(message: String) : IOException(message)

/** In-memory store for tests and non-persistent use. It survives an engine "restart" only within one process. */
public class MemoryStateStore : StateStore {
    private val data = LinkedHashMap<String, LinkedHashMap<String, ByteArray>>()
    private var sessionOpen = false

    /** Number of blob writes (instrumentation for tests). */
    public var writes: Int = 0
        private set

    @Synchronized override fun keys(): List<String> = data.keys.toList()
    @Synchronized override fun names(key: String): List<String> = data[key]?.keys?.toList() ?: emptyList()
    @Synchronized override fun read(key: String, name: String): ByteArray? = data[key]?.get(name)?.copyOf()

    @Synchronized override fun write(key: String, name: String, data: ByteArray) {
        writes++
        this.data.getOrPut(key) { LinkedHashMap() }[name] = data.copyOf()
    }

    @Synchronized override fun delete(key: String, name: String) {
        data[key]?.remove(name)
    }

    @Synchronized override fun deleteKey(key: String) {
        if (data[key]?.isEmpty() == true) data.remove(key)
    }

    @Synchronized override fun beginSession(): Boolean {
        val clean = !sessionOpen
        sessionOpen = true
        return clean
    }

    @Synchronized override fun endSession() {
        sessionOpen = false
    }

    /** Test helper: replace a blob without engine involvement (corruption injection). */
    @Synchronized public fun poke(key: String, name: String, bytes: ByteArray) {
        data.getOrPut(key) { LinkedHashMap() }[name] = bytes.copyOf()
    }
}

/**
 * File-system store. Layout: `root/<key>/<name>`. A write goes to
 * `<name>.tmp`, is fsynced, renamed over `<name>` and the directory is
 * fsynced. Rename within one directory is atomic on POSIX filesystems.
 *
 * Requires POSIX rename-over-existing semantics (Linux, Android, macOS);
 * Windows is not supported by this adapter.
 *
 * Directory fsync uses `java.nio.channels.FileChannel.open(Path)` when the
 * runtime provides `java.nio.file` (desktop JVM, Android API 26+). Without it
 * (Android < 26) [directorySyncSupported] is false and rename durability
 * relies on the filesystem's own ordering; that weaker guarantee is documented.
 */
public class FileStateStore(private val root: File) : StateStore {
    init {
        if (!root.isDirectory && !root.mkdirs()) throw IOException("cannot create $root")
        DirSync.sync(root.parentFile ?: root)
    }

    public val directorySyncSupported: Boolean get() = DirSync.supported

    private fun dir(key: String): File {
        require(key.isNotEmpty() && key.all { it in SAFE }) { "unsafe key" }
        return File(root, key)
    }

    private fun checkName(name: String) {
        require(name.isNotEmpty() && name.all { it in SAFE } && !name.endsWith(".tmp")) { "unsafe name" }
    }

    @Synchronized override fun keys(): List<String> =
        (root.listFiles() ?: emptyArray()).filter { it.isDirectory }.map { it.name }.sorted()

    @Synchronized override fun names(key: String): List<String> {
        val d = dir(key)
        val files = d.listFiles() ?: return emptyList()
        // Leftover temporary files are never published content.
        files.filter { it.name.endsWith(".tmp") }.forEach { it.delete() }
        return files.filter { it.isFile && !it.name.endsWith(".tmp") }.map { it.name }.sorted()
    }

    @Synchronized override fun read(key: String, name: String): ByteArray? {
        checkName(name)
        val f = File(dir(key), name)
        return if (f.isFile) f.readBytes() else null
    }

    /** Checks the length before allocating and never reads more than [maxBytes] + 1 bytes. */
    @Synchronized override fun read(key: String, name: String, maxBytes: Int): ByteArray? {
        checkName(name)
        require(maxBytes >= 0)
        val f = File(dir(key), name)
        if (!f.isFile) return null
        return boundedRead(f, maxBytes) ?: throw BlobTooLargeException("$key/$name exceeds $maxBytes bytes")
    }

    @Synchronized override fun write(key: String, name: String, data: ByteArray) {
        checkName(name)
        val d = dir(key)
        if (!d.isDirectory) {
            if (!d.mkdir() && !d.isDirectory) throw IOException("cannot create $d")
            DirSync.sync(root)
        }
        val tmp = File(d, "$name.tmp")
        FileOutputStream(tmp).use { out ->
            out.write(data)
            out.flush()
            out.fd.sync()
        }
        if (!tmp.renameTo(File(d, name))) throw IOException("rename failed in $d")
        DirSync.sync(d)
    }

    @Synchronized override fun delete(key: String, name: String) {
        checkName(name)
        val f = File(dir(key), name)
        if (f.exists()) {
            if (!f.delete()) throw IOException("cannot delete $f")
            DirSync.sync(f.parentFile)
        }
    }

    @Synchronized override fun deleteKey(key: String) {
        val d = dir(key)
        (d.listFiles() ?: emptyArray()).filter { it.name.endsWith(".tmp") }.forEach { it.delete() }
        if (d.isDirectory && (d.list()?.isEmpty() == true)) {
            if (!d.delete()) throw IOException("cannot delete $d")
            DirSync.sync(root)
        }
    }

    @Synchronized override fun beginSession(): Boolean {
        val marker = File(root, SESSION)
        // A missing marker is clean only for an empty store; a damaged marker is unclean.
        // An oversized marker is damaged: it is never read in full.
        val clean = if (!marker.exists()) keys().isEmpty() else
            boundedRead(marker, 16)?.let { String(it, Charsets.US_ASCII) == "clean" } ?: false
        writeMarker("open")
        return clean
    }

    @Synchronized override fun endSession() {
        writeMarker("clean")
    }

    private fun writeMarker(text: String) {
        val tmp = File(root, "$SESSION.tmp")
        FileOutputStream(tmp).use { it.write(text.toByteArray()); it.flush(); it.fd.sync() }
        if (!tmp.renameTo(File(root, SESSION))) throw IOException("rename failed in $root")
        DirSync.sync(root)
    }

    /**
     * Reads a whole file of at most [maxBytes] bytes, or returns null if it is
     * larger, including when it grows between the length check and the read.
     */
    private fun boundedRead(f: File, maxBytes: Int): ByteArray? {
        RandomAccessFile(f, "r").use { raf ->
            val len = raf.length()
            if (len > maxBytes) return null
            val buf = ByteArray(len.toInt())
            var n = 0
            while (n < buf.size) {
                val r = raf.read(buf, n, buf.size - n)
                if (r < 0) throw IOException("${f.name} shrank during read")
                n += r
            }
            if (raf.read() >= 0) return null // grew after the length check
            return buf
        }
    }

    private companion object {
        const val SESSION = "SESSION"
        val SAFE: Set<Char> = (('a'..'z') + ('A'..'Z') + ('0'..'9') + listOf('-', '_', '.')).toSet()
    }
}

/** Directory fsync where the runtime supports it. Isolated so a missing java.nio.file only disables this helper. */
internal object DirSync {
    @Volatile var supported: Boolean = true
        private set

    fun sync(dir: File) {
        if (!supported) return
        try {
            NioDirSync.force(dir)
        } catch (e: LinkageError) {
            supported = false
        } catch (e: UnsupportedOperationException) {
            supported = false
        }
    }
}

internal object NioDirSync {
    fun force(dir: File) {
        java.nio.channels.FileChannel.open(dir.toPath(), java.nio.file.StandardOpenOption.READ).use { it.force(true) }
    }
}
