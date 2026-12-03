import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.zip.CRC32C;

/** Independent provider check for tab-separated algorithm, input and expected digest. */
class CheckCrypto {
    public static void main(String[] args) throws Exception {
        HexFormat hex = HexFormat.of();
        MessageDigest sha = MessageDigest.getInstance("SHA-256");
        CRC32C crc = new CRC32C();
        int count = 0;
        var input = new BufferedReader(new InputStreamReader(System.in));
        for (String line; (line = input.readLine()) != null;) {
            String[] fields = line.split("\t", -1);
            if (fields.length != 3) {
                throw new IllegalArgumentException("Expected algorithm, input, digest");
            }
            byte[] bytes = hex.parseHex(fields[1]);
            String actual = switch (fields[0]) {
                case "sha256" -> hex.formatHex(sha.digest(bytes));
                case "crc32c" -> {
                    crc.reset();
                    crc.update(bytes);
                    yield hex.toHexDigits((int) crc.getValue());
                }
                default -> throw new IllegalArgumentException(fields[0]);
            };
            if (!actual.equals(fields[2])) {
                throw new AssertionError("Mismatch at input " + (count + 1));
            }
            count++;
        }
        if (count == 0) {
            throw new AssertionError("No inputs");
        }
        System.out.println("JDK cryptographic and checksum fixture comparisons: " + count);
    }
}
