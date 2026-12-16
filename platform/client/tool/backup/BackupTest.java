package com.ttvpn.backup;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Arrays;

public final class BackupTest {
    private static char[] password() { return "synthetic-only-ключ".toCharArray(); }
    private static void mustReject(byte[] data, char[] pass) throws Exception {
        try {
            TTBackupCipher.apply(false, data, pass);
            throw new AssertionError("Corruption accepted");
        } catch (GeneralSecurityException expected) {
            if (!Arrays.equals(pass, new char[pass.length])) throw new AssertionError("Password not cleared");
        }
    }
    public static void main(String[] args) throws Exception {
        byte[] input = "TT VPN — тестовый профиль".getBytes(StandardCharsets.UTF_8);
        byte[] sealed = TTBackupCipher.apply(true, input, password());
        if (Arrays.equals(sealed, TTBackupCipher.apply(true, input, password()))) throw new AssertionError();
        if (!Arrays.equals(input, TTBackupCipher.apply(false, sealed, password()))) throw new AssertionError();
        mustReject(sealed, "wrong-synthetic-password".toCharArray());
        mustReject(new byte[50], password());
        mustReject(sealed, "short".toCharArray());
        mustReject(Arrays.copyOf(sealed, sealed.length - 1), password());
        for (int pos : new int[]{0, 8, 24, 36, sealed.length - 1}) {
            byte[] damaged = sealed.clone();
            damaged[pos] ^= 1;
            mustReject(damaged, password());
        }
        System.out.println("Backup round trip, fresh random salt/nonce, wrong password and tamper checks passed.");
    }
}
