package com.ttvpn.backup;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/** Password-protected portable backup. Version 1 has fixed KDF cost and bounds.
 * Format = magic || salt(16) || nonce(12) || ciphertext || tag(16).
 * The whole fixed-size header is authenticated as additional data.
 * Android API 26+ only. This class has no Android or file-system dependencies.
 */
public final class TTBackupCipher {
    private static final byte[] MAGIC = "TTVPN01\n".getBytes(StandardCharsets.US_ASCII);
    private static final int LIMIT = 27 * 1024 * 1024;
    private static final int HEADER = MAGIC.length + 16 + 12;
    private TTBackupCipher() {}

    public static byte[] apply(boolean encrypt, byte[] input, char[] password)
            throws GeneralSecurityException {
        byte[] key = null;
        PBEKeySpec spec = null;
        try {
            if (password.length < 12 || password.length > 256 || input.length == 0 ||
                    input.length > LIMIT + (encrypt ? 0 : HEADER + 16)) {
                throw new GeneralSecurityException("Invalid backup size or password length");
            }
            byte[] salt = new byte[16];
            byte[] nonce = new byte[12];
            if (encrypt) {
                SecureRandom rng = new SecureRandom();
                rng.nextBytes(salt);
                rng.nextBytes(nonce);
            } else {
                if (input.length <= HEADER + 16 ||
                        !Arrays.equals(MAGIC, Arrays.copyOf(input, MAGIC.length))) {
                    throw new GeneralSecurityException("Unsupported backup");
                }
                ByteBuffer.wrap(input, MAGIC.length, 28).get(salt).get(nonce);
            }
            byte[] header = ByteBuffer.allocate(HEADER).put(MAGIC).put(salt).put(nonce).array();
            spec = new PBEKeySpec(password, salt, 600000, 256);
            key = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(encrypt ? Cipher.ENCRYPT_MODE : Cipher.DECRYPT_MODE,
                    new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce));
            cipher.updateAAD(header);
            if (!encrypt) return cipher.doFinal(input, HEADER, input.length - HEADER);
            byte[] output = new byte[HEADER + cipher.getOutputSize(input.length)];
            System.arraycopy(header, 0, output, 0, HEADER);
            int written = cipher.doFinal(input, 0, input.length, output, HEADER);
            if (written != output.length - HEADER) throw new GeneralSecurityException("Incomplete backup");
            return output;
        } finally {
            if (key != null) Arrays.fill(key, (byte) 0);
            if (spec != null) spec.clearPassword();
            Arrays.fill(password, '\0');
        }
    }
}
