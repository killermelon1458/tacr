package tacr

import tacr.core.Bytes
import java.io.File

/** Minimal JSON reader for the checked-in fixtures (test-only; no dependency). */
object Json {
    fun parse(text: String): Any? = Parser(text).run { val v = value(); ws(); require(i == s.length); v }

    private class Parser(val s: String) {
        var i = 0
        fun ws() { while (i < s.length && s[i].isWhitespace()) i++ }
        fun value(): Any? {
            ws()
            return when (s[i]) {
                '{' -> obj()
                '[' -> arr()
                '"' -> str()
                't' -> { expect("true"); true }
                'f' -> { expect("false"); false }
                'n' -> { expect("null"); null }
                else -> num()
            }
        }
        fun expect(w: String) { require(s.startsWith(w, i)); i += w.length }
        fun obj(): Map<String, Any?> {
            val m = LinkedHashMap<String, Any?>(); i++; ws()
            if (s[i] == '}') { i++; return m }
            while (true) {
                ws(); val k = str(); ws(); require(s[i] == ':'); i++
                m[k] = value(); ws()
                if (s[i] == ',') { i++; continue }
                require(s[i] == '}'); i++; return m
            }
        }
        fun arr(): List<Any?> {
            val l = ArrayList<Any?>(); i++; ws()
            if (s[i] == ']') { i++; return l }
            while (true) {
                l.add(value()); ws()
                if (s[i] == ',') { i++; continue }
                require(s[i] == ']'); i++; return l
            }
        }
        fun str(): String {
            require(s[i] == '"'); i++
            val sb = StringBuilder()
            while (s[i] != '"') {
                if (s[i] == '\\') {
                    i++
                    when (s[i]) {
                        'n' -> sb.append('\n'); 't' -> sb.append('\t'); 'u' -> { sb.append(s.substring(i + 1, i + 5).toInt(16).toChar()); i += 4 }
                        else -> sb.append(s[i])
                    }
                } else sb.append(s[i])
                i++
            }
            i++
            return sb.toString()
        }
        fun num(): Long {
            val st = i
            if (s[i] == '-') i++
            while (i < s.length && s[i].isDigit()) i++
            return s.substring(st, i).toLong()
        }
    }
}

@Suppress("UNCHECKED_CAST")
object Fixtures {
    val specDir: File = File(System.getProperty("tacr.spec.dir") ?: "../../spec/v1")
    fun load(name: String): Map<String, Any?> =
        Json.parse(File(specDir, "test-vectors/$name").readText()) as Map<String, Any?>

    val wire: Map<String, Any?> by lazy { load("wire-messages.json") }
    /** Valid golden frames. */
    val frames: Map<String, ByteArray> by lazy {
        (wire["vectors"] as List<Map<String, Any?>>).associate { it["name"] as String to Bytes.unhex(it["frame_hex"] as String) }
    }
    /** Negative fixture frames by name. */
    val invalidFrames: Map<String, ByteArray> by lazy {
        (load("invalid-messages.json")["vectors"] as List<Map<String, Any?>>).associate { it["name"] as String to Bytes.unhex(it["frame_hex"] as String) }
    }
    val sources: Map<String, ByteArray> by lazy {
        (wire["sources"] as Map<String, String>).mapValues { Bytes.unhex(it.value) }
    }
    fun frame(name: String): ByteArray = (frames[name] ?: invalidFrames[name])?.copyOf() ?: error("no frame $name")
}

fun Any?.asMap(): Map<String, Any?> = @Suppress("UNCHECKED_CAST") (this as Map<String, Any?>)
fun Any?.asList(): List<Any?> = @Suppress("UNCHECKED_CAST") (this as List<Any?>)
fun hex(s: String): ByteArray = Bytes.unhex(s)
