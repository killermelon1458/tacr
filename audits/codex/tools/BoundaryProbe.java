import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.zip.CRC32C;

public final class BoundaryProbe {
    private static long u32(ByteBuffer buffer) {
        return Integer.toUnsignedLong(buffer.getInt());
    }

    public static void main(String[] args) throws Exception {
        var format = HexFormat.of();
        var crc = new CRC32C();
        crc.update(format.parseHex("313233343536373839"));
        if (crc.getValue() != 0xe3069283L) throw new AssertionError("CRC-32C");
        crc.reset();
        crc.update(format.parseHex("6062636465ca087951"));
        if (crc.getValue() != 0x2ddc99fcL) throw new AssertionError("collision");
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(format.parseHex("616263"));
        if (!format.formatHex(digest).equals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"))
            throw new AssertionError("SHA-256");

        var fields = ByteBuffer.wrap(format.parseHex("ffffffdbffffffffffffffdf ffffffffffffffff"
                .replace(" ", ""))).order(ByteOrder.BIG_ENDIAN);
        long chunk = u32(fields);
        long budget = u32(fields);
        long payload = u32(fields);
        long rawU64 = fields.getLong();
        long n = Math.min((budget - 92) / 4, (budget - 40) / 32);
        if (chunk != budget - 36 || payload != budget - 32 || n != 134217726L
                || Math.multiplyExact(n, chunk) != 576460738747433034L
                || Long.compareUnsigned(rawU64, (1L << 61) - 1) <= 0)
            throw new AssertionError("wire boundaries");
        System.out.println("Java: unsigned wire fields, max product, high-bit u64 rejection, CRC-32C and SHA-256");
    }
}
