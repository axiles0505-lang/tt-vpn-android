package com.ttvpn.app

import android.content.Context
import com.wireguard.config.Config
import com.wireguard.config.Interface
import com.wireguard.config.Peer
import com.wireguard.crypto.KeyPair

internal data class TestGateway(
    val endpoint: String,
    val publicKey: String,
    val address: String,
    val dns: String
) {
    fun configuration(device: KeyPair): Config {
        val iface = Interface.Builder()
            .setKeyPair(device)
            .parseAddresses(address.trim())
            .parseDnsServers(dns.trim())
            .build()
        require(iface.addresses.isNotEmpty() && iface.dnsServers.isNotEmpty())
        val peer = Peer.Builder()
            .parseEndpoint(endpoint.trim())
            .parsePublicKey(publicKey.trim())
            .parseAllowedIPs("0.0.0.0/0, ::/0")
            .setPersistentKeepalive(25)
            .build()
        require(peer.publicKey != device.publicKey)
        return Config.Builder().setInterface(iface).addPeer(peer).build()
    }

    fun save(context: Context) {
        context.getSharedPreferences("gateway", Context.MODE_PRIVATE).edit()
            .putString("endpoint", endpoint).putString("publicKey", publicKey)
            .putString("address", address).putString("dns", dns).apply()
    }

    companion object {
        fun read(context: Context): TestGateway {
            val prefs = context.getSharedPreferences("gateway", Context.MODE_PRIVATE)
            fun field(name: String) = prefs.getString(name, "").orEmpty()
            return TestGateway(field("endpoint"), field("publicKey"), field("address"), field("dns"))
        }
    }
}
