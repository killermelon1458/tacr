package tacr.sim

import tacr.core.ByteDestination
import tacr.core.ByteSource
import tacr.core.Checked
import tacr.core.FatalStorageException
import tacr.core.ShortReadException
import tacr.v1.RestoreIntegrity
import tacr.v1.StorageResolver
import java.io.IOException

/** Thrown by fault hooks to model abrupt process termination at a cut point. Not an Exception: nothing catches it. */
class SimulatedCrash(msg: String) : Error(msg)

/**
 * Simulated storage with an explicit durability model: writes are buffered
 * until sync(); a crash discards unsynced writes. Faults can be injected per
 * operation. Sources are mutable to model substitution or deletion.
 */
open class SimStorage : StorageResolver {
    val sources = HashMap<String, ByteArray>()
    val disks = HashMap<String, Disk>()
    val reports = HashMap<String, RestoreIntegrity>()

    /** Called before a write is buffered; may mutate durable state and throw [SimulatedCrash]. */
    var beforeWrite: ((ref: String, disk: Disk, pos: Long, data: ByteArray) -> Unit)? = null
    var failWrites = 0
    var failSyncs = 0
    var fatalWrites = 0
    var failSourceOpens = 0
    var failSourceReads = 0
    var created = 0

    class Disk(val length: Int) {
        val durable = ByteArray(length)
        val pending = ArrayList<Pair<Long, ByteArray>>()
    }

    fun crash(torn: java.util.Random? = null) {
        for (d in disks.values) {
            if (torn != null) {
                // An interrupted write: an arbitrary prefix of each unsynced write may reach the medium.
                for ((p, b) in d.pending) {
                    val n = torn.nextInt(b.size + 1)
                    System.arraycopy(b, 0, d.durable, p.toInt(), n)
                }
            }
            d.pending.clear()
        }
    }

    fun durable(ref: String): ByteArray = disks[ref]!!.durable

    override fun openSource(ref: String): ByteSource {
        if (failSourceOpens > 0) { failSourceOpens--; throw IOException("injected source open failure") }
        val initial = sources[ref] ?: throw IOException("no source $ref")
        val len = initial.size.toLong()
        return object : ByteSource {
            override val length: Long = len
            override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
                Checked.range(position, count.toLong(), length)
                if (failSourceReads > 0) { failSourceReads--; throw IOException("injected source read failure") }
                val cur = sources[ref] ?: throw IOException("source $ref deleted")
                if (position + count > cur.size) throw ShortReadException("source shortened")
                System.arraycopy(cur, position.toInt(), dst, offset, count)
            }
        }
    }

    override open fun createDestination(ref: String, length: Long): ByteDestination {
        val d = Disk(Checked.toInt(length))
        disks[ref] = d
        created++
        return handle(ref, d)
    }

    override fun openDestination(ref: String, length: Long): ByteDestination {
        val d = disks[ref] ?: throw FatalStorageException("destination $ref missing")
        if (d.length.toLong() != length) throw FatalStorageException("size mismatch")
        return handle(ref, d)
    }

    override fun restoreIntegrity(ref: String): RestoreIntegrity = reports[ref] ?: RestoreIntegrity.Unknown

    private fun handle(ref: String, d: Disk): ByteDestination = object : ByteDestination {
        override val length: Long = d.length.toLong()
        override fun readFully(position: Long, dst: ByteArray, offset: Int, count: Int) {
            Checked.range(position, count.toLong(), length)
            if (disks[ref] !== d) throw ShortReadException("destination removed")
            System.arraycopy(d.durable, position.toInt(), dst, offset, count)
            for ((p, b) in d.pending) {
                val s = maxOf(p, position); val e = minOf(p + b.size, position + count)
                if (s < e) System.arraycopy(b, (s - p).toInt(), dst, offset + (s - position).toInt(), (e - s).toInt())
            }
        }
        override fun write(position: Long, src: ByteArray, offset: Int, count: Int) {
            Checked.range(position, count.toLong(), length)
            if (fatalWrites > 0) { fatalWrites--; throw FatalStorageException("injected fatal write") }
            if (failWrites > 0) { failWrites--; throw IOException("injected write failure") }
            val data = src.copyOfRange(offset, offset + count)
            beforeWrite?.invoke(ref, d, position, data)
            d.pending.add(position to data)
        }
        override fun sync() {
            if (failSyncs > 0) { failSyncs--; throw IOException("injected sync failure") }
            for ((p, b) in d.pending) System.arraycopy(b, 0, d.durable, p.toInt(), b.size)
            d.pending.clear()
        }
    }
}
