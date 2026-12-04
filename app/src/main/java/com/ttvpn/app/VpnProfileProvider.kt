package com.ttvpn.app

/**
 * Supplies a WireGuard profile issued by the TT VPN backend.
 *
 * Implementations must retrieve profiles over authenticated TLS, must never
 * log the returned configuration, and must not persist private keys in plain
 * text. Keep the profile in memory only for the connection lifecycle.
 *
 * The production implementation is intentionally not included until the
 * backend URL, authentication model, and server provisioning are defined.
 */
interface VpnProfileProvider {
    /**
     * Returns a server-issued WireGuard configuration, or null when the user
     * has no provisioned profile. This is a suspend function so network I/O
     * can be performed without blocking the Android main thread.
     */
    suspend fun fetchProfile(): String?
}

/** Safe default used while no VPN backend has been provisioned. */
class UnconfiguredVpnProfileProvider : VpnProfileProvider {
    override suspend fun fetchProfile(): String? = null
}
