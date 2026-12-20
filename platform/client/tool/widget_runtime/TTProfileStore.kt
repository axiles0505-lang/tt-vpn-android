import android.content.Context
import android.os.Handler
import android.os.Looper
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.security.KeyStore
import java.security.MessageDigest
import java.util.Arrays
import java.util.concurrent.Executors
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// One reader per Flutter engine, one serial executor for the entire process.
// The revision is over ciphertext only. No sidecar or new on-disk format.
internal class TTProfileStore {
    private companion object {
        const val ALIAS = "tt-vpn-profiles-v1"
        const val MAX_BYTES = 32 * 1024 * 1024
        val worker = Executors.newSingleThreadExecutor()
        val main = Handler(Looper.getMainLooper())
    }

    private class Changed : Exception()
    private var observed = false
    private var readable = false
    private var expected: ByteArray? = null

    private fun file(context: Context) =
        AtomicFile(File(context.noBackupFilesDir, "profiles-v1.enc"))

    private fun backup(file: AtomicFile) = File(file.baseFile.path + ".bak")
    private fun present(file: AtomicFile) = file.baseFile.exists() || backup(file).exists()
    private fun digest(data: ByteArray) = MessageDigest.getInstance("SHA-256").digest(data)

    private fun revision(file: AtomicFile): ByteArray? {
        if (!present(file)) return null
        val hash = MessageDigest.getInstance("SHA-256")
        file.openRead().use { input ->
            // openRead must have completed legacy AtomicFile recovery.
            check(!backup(file).exists())
            val buffer = ByteArray(16384)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                hash.update(buffer, 0, count)
            }
        }
        return hash.digest()
    }

    private fun key(create: Boolean): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = ks.getKey(ALIAS, null) as? SecretKey
        if (existing != null) return existing
        if (!create) throw Changed()
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build())
        }.generateKey()
    }

    private fun complete(result: MethodChannel.Result, block: () -> Any?) {
        worker.execute {
            try {
                val value = block()
                main.post { result.success(value) }
            } catch (_: Changed) {
                readable = false
                main.post { result.error("profile_changed", "Reload profiles", null) }
            } catch (_: Exception) {
                main.post { result.error("profile_storage", "Profile storage unavailable", null) }
            }
        }
    }

    fun load(context: Context, result: MethodChannel.Result) = complete(result) {
        val encrypted = file(context)
        observed = false
        readable = false
        expected = revision(encrypted)
        observed = true
        val raw = if (expected == null) null else {
            val data = encrypted.openRead().use {
                check(it.channel.size() in 29L..(MAX_BYTES + 29L))
                it.readBytes()
            }
            if (!Arrays.equals(expected, digest(data))) throw Changed()
            check(data[0] == 1.toByte())
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(false),
                GCMParameterSpec(128, data.copyOfRange(1, 13)))
            cipher.doFinal(data.copyOfRange(13, data.size)).toString(Charsets.UTF_8)
        }
        readable = true
        raw
    }

    fun save(context: Context, value: String?, result: MethodChannel.Result,
             resetUnreadable: Boolean = false) = complete(result) {
        val encrypted = file(context)
        // Even a confirmed reset cannot replace a different reader's newer file.
        if (!observed || (!readable && !resetUnreadable) ||
            !Arrays.equals(expected, revision(encrypted))) throw Changed()
        val bytes = requireNotNull(value).toByteArray(Charsets.UTF_8)
        require(bytes.size <= MAX_BYTES)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(expected == null || resetUnreadable))
        check(cipher.iv.size == 12)
        val data = byteArrayOf(1) + cipher.iv + cipher.doFinal(bytes)
        val next = digest(data)
        val stream = encrypted.startWrite()
        try {
            stream.write(data)
            stream.fd.sync()
            encrypted.finishWrite(stream)
        } catch (e: Exception) {
            encrypted.failWrite(stream)
            throw e
        }
        // finishWrite returns no success flag. Read the committed path,
        // never the temporary file, before publishing a selection to Flutter.
        val committed = try { revision(encrypted) } catch (_: Exception) { throw Changed() }
        if (!Arrays.equals(next, committed)) throw Changed()
        expected = next
        readable = true
        true
    }
}
