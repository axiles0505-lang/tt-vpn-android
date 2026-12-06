package com.ttvpn.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import com.wireguard.crypto.Key
import com.wireguard.crypto.KeyPair
import java.io.File
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal object DeviceIdentity {
    private const val alias = "tt-vpn-device-key-v1"
    private const val transformation = "AES/GCM/NoPadding"
    private const val ivLength = 12

    @Synchronized
    fun load(context: Context): KeyPair {
        val file = AtomicFile(File(context.noBackupFilesDir, "device-key-v1"))
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val wrappingKey = store.getKey(alias, null) as SecretKey?
        val cipher = Cipher.getInstance(transformation)
        if (file.baseFile.exists()) {
            val record = file.readFully()
            require(record.size == ivLength + 32 + 16)
            cipher.init(Cipher.DECRYPT_MODE, checkNotNull(wrappingKey),
                GCMParameterSpec(128, record, 0, ivLength))
            val raw = cipher.doFinal(record, ivLength, record.size - ivLength)
            return try { KeyPair(Key.fromBytes(raw)) } finally { raw.fill(0) }
        }

        val key = wrappingKey ?: KeyGenerator.getInstance("AES", "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(alias,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build())
            generateKey()
        }
        val pair = KeyPair()
        cipher.init(Cipher.ENCRYPT_MODE, key)
        require(cipher.iv.size == ivLength)
        val raw = pair.privateKey.bytes
        val encrypted = try { cipher.doFinal(raw) } finally { raw.fill(0) }
        val stream = file.startWrite()
        try {
            stream.write(cipher.iv)
            stream.write(encrypted)
            file.finishWrite(stream)
        } catch (e: Exception) {
            file.failWrite(stream)
            throw e
        }
        return pair
    }
}
