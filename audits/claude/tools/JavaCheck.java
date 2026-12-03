import java.nio.ByteBuffer;
import java.util.HexFormat;
import java.util.zip.CRC32C;
/* Cross-language check: JDK CRC32C vs fixtures; signed-int pitfalls for u32 wire fields. */
public class JavaCheck {
  static long crc(byte[] b){ CRC32C c=new CRC32C(); c.update(b); return c.getValue(); }
  public static void main(String[] a){
    HexFormat h=HexFormat.of();
    String[][] v={{"",""+0x00000000L},{"616263","364b3fb7"},{"313233343536373839","e3069283"},
      {"616263646566676869","2ddc99fc"},{"6062636465ca087951","2ddc99fc"}};
    for(String[] x: v){ long got=crc(h.parseHex(x[0])); String want=x[1].equals("0")?"00000000":x[1];
      System.out.println((String.format("%08x",got).equals(want)?"PASS":"FAIL")+" JDK CRC32C "+x[0]+" -> "+String.format("%08x",got)); }
    // u32 field C = 2^32-37 (largest legal C at B=2^32-1) read naively as int
    ByteBuffer bb=ByteBuffer.allocate(8); bb.putInt((int)0xFFFFFFDBL); bb.putInt((int)0xFFFFFFFFL); bb.flip();
    int cSigned=bb.getInt(), bSigned=bb.getInt();
    System.out.println("NOTE naive int C="+cSigned+" B="+bSigned+"; signed check (C>=1)="+(cSigned>=1)+
      " -> a legal manifest is rejected; Integer.toUnsignedLong(C)="+Integer.toUnsignedLong(cSigned));
    // malicious C=0x80000000 read as int is negative: "C <= B-36" passes when compared signed
    int evil=(int)0x80000000L; int b=4096;
    System.out.println("NOTE naive int C=0x80000000 -> "+evil+"; signed (C <= B-36) = "+(evil<=b-36)+" (must be false)");
    System.out.println("NOTE max Java array length ~2^31-9: frames with B > ~2^31 cannot be held in one byte[]; implementations must declare a local cap");
  }
}
