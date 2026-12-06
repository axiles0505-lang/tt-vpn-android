package com.ttvpn.app

import android.content.Context
import android.content.Intent
import android.net.VpnService
import com.wireguard.android.backend.GoBackend
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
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
class WireGuardController(context: Context) {
    private val appContext = context.applicationContext
    private val backend = GoBackend(appContext)

    private val currentState = MutableStateFlow(Tunnel.State.DOWN)
    val states = currentState.asStateFlow()

    private val tunnel = object : Tunnel {
        override fun getName(): String = "tt-vpn"

        override fun onStateChange(newState: Tunnel.State) {
            currentState.value = newState
        }
    }

    /** Returns an Intent when Android consent is needed, or null if authorized. */
    fun prepareVpnPermission(): Intent? = VpnService.prepare(appContext)

    /** Starts the tunnel from a server-issued WireGuard configuration. */
    @Throws(Exception::class)
    fun connect(configuration: String): Tunnel.State {
        require(configuration.isNotBlank()) { "VPN configuration is empty" }
        val parsed = Config.parse(BufferedReader(StringReader(configuration)))
        require(parsed.peers.isNotEmpty()) { "VPN configuration has no peers" }
        return connect(parsed)
    }

    fun connect(config: Config): Tunnel.State = backend.setState(tunnel, Tunnel.State.UP, config)

    @Throws(Exception::class)
    fun disconnect(): Tunnel.State =
        backend.setState(tunnel, Tunnel.State.DOWN, null)

    fun state(): Tunnel.State = currentState.value
}
