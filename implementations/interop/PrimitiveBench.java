import java.util.HexFormat;
import tacr.core.Crc32c;
import tacr.core.Sha256;

class PrimitiveBench {
    private static final int PASSES = 1600;
    private static final int BLOCK_SIZE = 65536;

    private static String run(byte[] block, int passes) {
        long start = System.nanoTime();
        Crc32c crc = new Crc32c();
        for (int i = 0; i < passes; i++) {
            crc.update(block, 0, block.length);
        }
        double crcSeconds = (System.nanoTime() - start) / 1e9;
        start = System.nanoTime();
        Sha256 whole = new Sha256();
        for (int i = 0; i < passes; i++) {
            whole.update(block, 0, block.length);
        }
        String wholeDigest = HexFormat.of().formatHex(whole.digest());
        double wholeSeconds = (System.nanoTime() - start) / 1e9;
        start = System.nanoTime();
        byte[] chunkDigest = null;
        for (int i = 0; i < passes; i++) {
            chunkDigest = Sha256.Companion.of(block, 0, block.length);
        }
        double chunkSeconds = (System.nanoTime() - start) / 1e9;
        return String.format(java.util.Locale.ROOT,
            "{\"crc_s\":%.8f,\"whole_sha_s\":%.8f,\"chunk_sha_s\":%.8f," +
            "\"crc\":\"%08x\",\"whole_sha\":\"%s\",\"last_chunk_sha\":\"%s\"}",
            crcSeconds, wholeSeconds, chunkSeconds, crc.value(), wholeDigest,
            HexFormat.of().formatHex(chunkDigest));
    }

    public static void main(String[] args) {
        byte[] block = new byte[BLOCK_SIZE];
        for (int i = 0; i < block.length; i++) {
            block[i] = (byte) i;
        }
        run(block, 16);
        System.out.println(run(block, PASSES));
    }
}
