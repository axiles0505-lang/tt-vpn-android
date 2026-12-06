package com.ttvpn.app

import android.content.Context
import android.content.Intent
import android.net.VpnService
import com.wireguard.android.backend.GoBackend
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import java.io.BufferedReader
import java.io.StringReader

/**
 * Adapter around the official WireGuard Android tunnel library.
 *
 * Call connect() and disconnect() from a background thread. The caller must
 * first request Android VPN permission using prepareVpnPermission().
 *
 * No server profile or private key is stored in this app source. A real
 * connection requires a profile issued securely by the TT VPN backend.
 */
data class TunnelMetrics(
    val receivedBytes: Long,
    val sentBytes: Long,
    val lastHandshakeMillis: Long
)

// Network engines share lifecycle and diagnostics; transport-specific data remains private.
interface VpnEngine {
    fun prepareVpnPermission(): Intent?
    fun connect(configuration: String): Tunnel.State
    fun disconnect(): Tunnel.State
    fun state(): Tunnel.State
    fun metrics(): TunnelMetrics
}

class WireGuardController(context: Context) : VpnEngine {
    private val appContext = context.applicationContext
    private val backend = GoBackend(appContext)

    @Volatile
    private var currentState: Tunnel.State = Tunnel.State.DOWN

    private val tunnel = object : Tunnel {
        override fun getName(): String = "tt-vpn"

        override fun onStateChange(newState: Tunnel.State) {
            currentState = newState
        }
    }

    /** Returns an Intent when Android consent is needed, or null if authorized. */
    override fun prepareVpnPermission(): Intent? = VpnService.prepare(appContext)

    /** Starts the tunnel from a server-issued WireGuard configuration. */
    @Throws(Exception::class)
    override fun connect(configuration: String): Tunnel.State {
        require(configuration.isNotBlank()) { "VPN configuration is empty" }
        val parsed = Config.parse(BufferedReader(StringReader(configuration)))
        require(parsed.peers.isNotEmpty()) { "VPN configuration has no peers" }
        return backend.setState(tunnel, Tunnel.State.UP, parsed).also {
            currentState = it
        }
    }

    @Throws(Exception::class)
    override fun disconnect(): Tunnel.State =
        backend.setState(tunnel, Tunnel.State.DOWN, null).also {
            currentState = it
        }

    override fun state(): Tunnel.State = currentState

    override fun metrics(): TunnelMetrics {
        val stats = backend.getStatistics(tunnel)
        val handshake = stats.peers().maxOfOrNull { key ->
            stats.peer(key)?.latestHandshakeEpochMillis() ?: 0L
        } ?: 0L
        return TunnelMetrics(stats.totalRx(), stats.totalTx(), handshake)
    }
}
