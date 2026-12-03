package tacr.store

import tacr.core.ByteDestination
import tacr.core.ByteSource
import tacr.core.FatalStorageException
import tacr.core.FileDestination
import tacr.core.FileSource
import tacr.v1.StorageResolver
import java.io.File
import java.io.FileNotFoundException

/**
 * Application-side file storage resolver. References are plain file names
 * (`[A-Za-z0-9._-]+`, not `.` or `..`) resolved inside [sourceDir] and
 * [destinationDir]; they cannot escape those directories.
 *
 * Sources must be immutable while referenced (contract; changes are detected
 * by length, CRC and SHA-256 checks, not prevented). A missing source is a
 * retryable condition (it may be restored under the same name); a missing or
 * resized destination is fatal. Destinations are never deleted by the engine;
 * the application removes them when the engine reports release eligibility.
 *
 * Failure model: see [FileDestination] — affected ranges after a crash are
 * unknown, so the engine revalidates every validated chunk after an unclean
 * restart.
 */
public class DirectoryStorage(
    private val sourceDir: File,
    private val destinationDir: File = sourceDir,
) : StorageResolver {
    init {
        destinationDir.mkdirs()
    }

    public fun sourceFile(ref: String): File = File(sourceDir, checkRef(ref))
    public fun destinationFile(ref: String): File = File(destinationDir, checkRef(ref))

    override fun openSource(ref: String): ByteSource {
        val f = sourceFile(ref)
        if (!f.isFile) throw FileNotFoundException("source $ref unavailable")
        return FileSource(f)
    }

    override fun createDestination(ref: String, length: Long): ByteDestination {
        val f = destinationFile(ref)
        val created = !f.exists()
        val d = FileDestination.create(f, length)
        if (created) DirSync.sync(destinationDir)
        return d
    }

    override fun openDestination(ref: String, length: Long): ByteDestination {
        val f = destinationFile(ref)
        if (!f.isFile) throw FatalStorageException("destination $ref missing")
        return FileDestination.open(f, length)
    }

    override fun openOutput(ref: String, length: Long): ByteSource {
        val s = FileSource(destinationFile(ref))
        if (s.length != length) {
            s.close()
            throw FatalStorageException("output $ref has length ${s.length}, expected $length")
        }
        return s
    }

    private fun checkRef(ref: String): String {
        require(ref.isNotEmpty() && ref != "." && ref != ".." && ref.all { it.isLetterOrDigit() && it.code < 128 || it == '.' || it == '_' || it == '-' }) {
            "invalid storage reference"
        }
        return ref
    }
}
