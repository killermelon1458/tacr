package tacr.v1

import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import java.io.File
import java.nio.file.Files
import java.util.Random
import java.util.concurrent.TimeUnit

/**
 * Real process termination: a child JVM is halted (Runtime.halt, no cleanup)
 * at durable boundaries or killed with SIGKILL at random times, then a new
 * child restores from the file stores and completes. This establishes
 * process-restart recovery with real files; it does not establish physical
 * power-loss durability (the OS page cache survives process death).
 */
class ProcessKillTest {
    private val java = File(System.getProperty("java.home"), "bin/java").path
    private val cp = System.getProperty("java.class.path")

    private fun child(dir: File, haltAt: Int, side: String, seed: Long): Process =
        ProcessBuilder(java, "-Xmx256m", "-cp", cp, "tacr.sim.KillDriver", dir.path, haltAt.toString(), side, seed.toString())
            .redirectErrorStream(true).start()

    private fun finish(p: Process, timeoutSec: Long = 120): Pair<Int, String> {
        val out = StringBuilder()
        val t = Thread { out.append(p.inputStream.bufferedReader().readText()) }.also { it.start() }
        assertTrue(p.waitFor(timeoutSec, TimeUnit.SECONDS), "child timed out")
        t.join()
        return p.exitValue() to out.toString()
    }

    private fun verify(dir: File) {
        val src = File(dir, "src/obj.bin").readBytes()
        assertArrayEquals(src, File(dir, "r-out/out.bin").readBytes())
    }

    private fun recoverAndVerify(dir: File, seed: Long) {
        var (code, out) = finish(child(dir, -1, "none", seed))
        assertEquals(0, code, out)
        verify(dir)
    }

    @Test
    fun haltAtDurableBoundaries() {
        val base = Files.createTempDirectory("tacr-kill").toFile()
        try {
            // reference run: count hooks per side
            val ref = File(base, "ref")
            val (code, out) = finish(child(ref, -1, "none", 1))
            assertEquals(0, code, out)
            verify(ref)
            val (sh, rh) = Regex("HOOKS (\\d+) (\\d+)").find(out)!!.destructured.toList().map { it.toInt() }
            assertTrue(sh >= 10 && rh >= 100, out)
            val points = ArrayList<Pair<String, Int>>()
            for (k in 1..sh) points += "S" to k
            // receiver: every early boundary (admission, first chunks) and a spread over the rest
            for (k in 1..minOf(rh, 24)) points += "R" to k
            val rnd = Random(9)
            repeat(12) { points += "R" to (25 + rnd.nextInt(rh - 24)) }
            for (k in listOf(rh - 6, rh - 4, rh - 2, rh)) points += "R" to k
            var halted = 0
            for ((i, pt) in points.withIndex()) {
                val dir = File(base, "k$i")
                val (c, o) = finish(child(dir, pt.second, pt.first, 1))
                if (c == 137) halted++ else assertEquals(0, c, "${pt.first}#${pt.second}: $o")
                recoverAndVerify(dir, 1)
            }
            println("process halt boundaries: sender hooks=$sh receiver hooks=$rh points=${points.size} halted=$halted")
            assertTrue(halted >= points.size - 4, "most planned boundaries must actually halt the process")
        } finally {
            base.deleteRecursively()
        }
    }

    @Test
    fun sigkillAtRandomTimes() {
        val base = Files.createTempDirectory("tacr-sigkill").toFile()
        try {
            val rnd = Random(4)
            var killed = 0
            for (i in 0 until 8) {
                val dir = File(base, "r$i")
                // up to three kills of the same transfer before letting it finish
                repeat(3) {
                    val p = child(dir, -1, "none", 2)
                    Thread.sleep(150L + rnd.nextInt(700))
                    if (p.isAlive) {
                        p.destroyForcibly()
                        killed++
                    }
                    p.waitFor(30, TimeUnit.SECONDS)
                }
                recoverAndVerify(dir, 2)
            }
            println("SIGKILL runs: 8 transfers, $killed kills")
            assertTrue(killed > 0)
        } finally {
            base.deleteRecursively()
        }
    }
}
