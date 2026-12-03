package tacrbench

fun main(argv: Array<String>) {
    require(argv.isNotEmpty()) { "usage: tacr-bench {inproc|peer|null} --key value ..." }
    val a = Args(argv.copyOfRange(1, argv.size))
    when (argv[0]) {
        "inproc" -> InProc.run(a)
        "peer" -> Peer.run(a)
        "null" -> Peer.run(Args(argv.copyOfRange(1, argv.size) + arrayOf("--engine", "null")))
        else -> error("unknown command ${argv[0]}")
    }
}
