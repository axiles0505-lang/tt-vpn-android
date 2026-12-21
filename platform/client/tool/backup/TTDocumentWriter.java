package com.ttvpn.backup;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Arrays;

/** Reopen the chosen document after closing the writer. Never retain a second full copy. */
public final class TTDocumentWriter {
    private TTDocumentWriter() {}

    public interface Document {
        OutputStream openWrite() throws IOException;
        InputStream openRead() throws IOException;
    }

    public enum Result { VERIFIED, MISMATCH, UNVERIFIED, WRITE_FAILED }

    /** Takes ownership of bytes. A successful close alone is not a verified save. */
    public static Result save(Document document, byte[] bytes) {
        byte[] part = new byte[8192];
        try {
            try (OutputStream out = document.openWrite()) {
                if (out == null) return Result.WRITE_FAILED;
                out.write(bytes);
            } catch (IOException | RuntimeException e) {
                return Result.WRITE_FAILED;
            }
            try (InputStream in = document.openRead()) {
                if (in == null) return Result.UNVERIFIED;
                int offset = 0;
                while (offset < bytes.length) {
                    int count = in.read(part, 0, Math.min(part.length, bytes.length - offset));
                    if (count < 0) return Result.MISMATCH;
                    if (count == 0) return Result.UNVERIFIED;
                    for (int i = 0; i < count; ++i) {
                        if (part[i] != bytes[offset + i]) return Result.MISMATCH;
                    }
                    offset += count;
                }
                return in.read() == -1 ? Result.VERIFIED : Result.MISMATCH;
            } catch (IOException | RuntimeException e) {
                return Result.UNVERIFIED;
            }
        } finally {
            Arrays.fill(bytes, (byte) 0);
            Arrays.fill(part, (byte) 0);
        }
    }
}
