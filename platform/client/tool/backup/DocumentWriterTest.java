package com.ttvpn.backup;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.Arrays;

import static com.ttvpn.backup.TTDocumentWriter.Result.*;

/** A synthetic provider that can report success on a short, stale or damaged write. */
public final class DocumentWriterTest {
    private enum Fault { NONE, SHORT, EXTRA, DIFFERENT, WRITE, NO_OUTPUT, CLOSE_WRITE,
                         DENIED, NO_INPUT, READ, STALL, CLOSE_READ }

    private static final class Provider implements TTDocumentWriter.Document {
        final Fault fault;
        byte[] stored, scratch;
        int reads;
        boolean closed;
        Provider(Fault fault) { this.fault = fault; }

        @Override public OutputStream openWrite() throws IOException {
            if (fault == Fault.NO_OUTPUT) return null;
            if (fault == Fault.WRITE) throw new IOException();
            return new ByteArrayOutputStream() {
                @Override public void close() throws IOException {
                    if (fault == Fault.CLOSE_WRITE) throw new IOException();
                    stored = toByteArray();
                    if (fault == Fault.SHORT) stored = Arrays.copyOf(stored, stored.length - 1);
                    if (fault == Fault.EXTRA) stored = Arrays.copyOf(stored, stored.length + 1);
                    if (fault == Fault.DIFFERENT) stored[stored.length - 1] ^= 1;
                }
            };
        }

        @Override public InputStream openRead() {
            if (stored == null || ++reads != 1) throw new AssertionError("Read before close or repeated read");
            if (fault == Fault.DENIED) throw new SecurityException();
            if (fault == Fault.NO_INPUT) return null;
            return new ByteArrayInputStream(stored) {
                @Override public int read(byte[] b, int offset, int len) {
                    scratch = b;
                    if (fault == Fault.STALL) return 0;
                    if (fault == Fault.READ && pos > 0) throw new IllegalStateException();
                    return super.read(b, offset, Math.min(37, len));
                }
                @Override public void close() throws IOException {
                    closed = true;
                    if (fault == Fault.CLOSE_READ) throw new IOException();
                }
            };
        }
    }

    public static void main(String[] args) {
        for (Fault fault : Fault.values()) {
            Provider provider = new Provider(fault);
            byte[] data = new byte[16387];
            for (int i = 0; i < data.length; i++) data[i] = (byte) (i + 1);
            TTDocumentWriter.Result expected = switch (fault) {
                case NONE -> VERIFIED;
                case SHORT, EXTRA, DIFFERENT -> MISMATCH;
                case WRITE, NO_OUTPUT, CLOSE_WRITE -> WRITE_FAILED;
                default -> UNVERIFIED;
            };
            if (TTDocumentWriter.save(provider, data) != expected) throw new AssertionError(fault);
            if (!Arrays.equals(data, new byte[data.length])) throw new AssertionError("Payload retained");
            if (provider.reads != (expected == WRITE_FAILED ? 0 : 1)) throw new AssertionError(fault);
            if (provider.scratch != null && (!provider.closed ||
                    !Arrays.equals(provider.scratch, new byte[provider.scratch.length])))
                throw new AssertionError("Read buffer retained or stream left open");
        }
        System.out.println("Document readback, provider failures and buffer cleanup passed.");
    }
}
