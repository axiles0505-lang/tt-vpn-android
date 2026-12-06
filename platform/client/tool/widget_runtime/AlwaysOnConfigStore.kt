// SPDX-License-Identifier: GPL-3.0-or-later
package dev.idy.sing_box_flutter

import android.content.Context
import android.os.Build
import android.os.UserManager
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Staged infrastructure for a future system-initiated VPN restart.
 * Not called by the current service. Do not opt in to Always-on in the
 * manifest until service restart and lockdown have been tested on-device.
 * Call only on the serialized native worker, never from an Intent.
 */
internal object AlwaysOnConfigStore {
    private const val ALIAS = "tt-vpn-always-on-v1"
    private const val MAX_BYTES = 1024 * 1024
    private fun file(context: Context) =
        AtomicFile(File(context.noBackupFilesDir, "always-on-v1.enc"))
    private fun unlocked(context: Context): Boolean =
        Build.VERSION.SDK_INT < 24 ||
            context.getSystemService(UserManager::class.java)?.isUserUnlocked == true

    private fun key(create: Boolean): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = ks.getKey(ALIAS, null) as? SecretKey
        if (existing != null) return existing
        check(create) { "Restart profile key unavailable" }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build())
        }.generateKey()
    }

    /** Caller must first verify explicit user consent, active profile and routing. */
    fun save(context: Context, effectiveConfig: String) {
        check(unlocked(context))
        val bytes = effectiveConfig.toByteArray(Charsets.UTF_8)
        require(bytes.size in 1..MAX_BYTES)
        NativeRuntime.requireInitialized()
        NativeRuntime.checkConfig(effectiveConfig)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(true))
        check(cipher.iv.size == 12)
        val data = byteArrayOf(1) + cipher.iv + cipher.doFinal(bytes)
        val store = file(context)
        val output = store.startWrite()
        try {
            output.write(data)
            store.finishWrite(output)
        } catch (failure: Exception) {
            store.failWrite(output)
            throw failure
        }
    }

    /** No plaintext fallback. Missing, locked or invalid storage means no restart. */
    fun load(context: Context): String? {
        if (!unlocked(context)) return null
        return try {
            val store = file(context)
            val bytes = store.openRead().use {
                check(it.channel.size() in 30L..(MAX_BYTES + 29L))
                it.readBytes()
            }
            check(bytes[0] == 1.toByte())
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(false),
                GCMParameterSpec(128, bytes.copyOfRange(1, 13)))
            val config = cipher.doFinal(bytes, 13, bytes.size - 13).toString(Charsets.UTF_8)
            NativeRuntime.requireInitialized()
            NativeRuntime.checkConfig(config)
            config
        } catch (_: Exception) {
            null
        }
    }

    /** Clear before reset, permission revocation or changing restart consent. */
    fun clear(context: Context) {
        file(context).delete()
        KeyStore.getInstance("AndroidKeyStore").apply {
            load(null)
            deleteEntry(ALIAS)
        }
    }
}
