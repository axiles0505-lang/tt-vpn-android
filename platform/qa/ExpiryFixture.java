import com.ttvpn.backup.TTBackupCipher;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/** Synthetic, metadata-only backup for the disposable emulator. */
public final class ExpiryFixture {
    public static void main(String[] args) throws Exception {
        long expiry = Long.parseLong(args[0]);
        if (expiry <= 0 || expiry > 253402300799L) throw new IllegalArgumentException();
        byte[] plain = """
            {"format":"tt-vpn-private","version":1,
             "library":{"version":1,"items":[],"selected":null},
             "sources":[{"source":{"url":"https://deadline.invalid/list",
                        "title":"Deadline QA","autoRefresh":false,
                        "usage":{"expire":%s}},"members":[]}]}
            """.formatted(Long.toString(expiry)).getBytes(StandardCharsets.UTF_8);
        String fixture = new String(System.in.readAllBytes(), StandardCharsets.US_ASCII);
        byte[] sealed = TTBackupCipher.apply(true, plain, fixture.toCharArray());
        if (!Arrays.equals(plain, TTBackupCipher.apply(false, sealed, fixture.toCharArray()))) {
            throw new AssertionError("Fixture round trip failed");
        }
        System.out.write(sealed);
        System.out.flush();
    }
}
