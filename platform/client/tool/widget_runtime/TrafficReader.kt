// SPDX-License-Identifier: GPL-3.0-or-later
package dev.idy.sing_box_flutter

import android.os.SystemClock
import io.nekohasekai.libbox.CommandClient
import io.nekohasekai.libbox.CommandClientHandler
import io.nekohasekai.libbox.CommandClientOptions
import io.nekohasekai.libbox.ConnectionEvents
import io.nekohasekai.libbox.Libbox
import io.nekohasekai.libbox.LogIterator
import io.nekohasekai.libbox.OutboundGroupIterator
import io.nekohasekai.libbox.OutboundGroupItemIterator
import io.nekohasekai.libbox.StatusMessage
import io.nekohasekai.libbox.StringIterator
import java.util.concurrent.Executors

/** Read-only local IPC. No logs, connection metadata or remote endpoint access.
 * All client connect/disconnect calls run off the UI and VPN lifecycle worker.
 */
object TTTrafficReader {
    private val lock = Any()
    private val io = Executors.newSingleThreadExecutor()
    private var epoch = 0L
    private var owner: SingBoxVpnService? = null
    private var client: CommandClient? = null
    private var starting = false
    private var latest: Map<String, Long>? = null
    private var receivedAt = 0L
    private var nextStart = 0L

    private fun resetLocked() {
        epoch++
        val previous = client
        client = null
        owner = null
        starting = false
        latest = null
        receivedAt = 0L
        nextStart = 0L
        if (previous != null) io.execute { runCatching { previous.disconnect() } }
    }

    fun stop() = synchronized(lock) { resetLocked() }

    fun read(): Map<String, Long>? = synchronized(lock) {
        val service = NativeRuntime.service
        if (service == null || NativeRuntime.snapshot()["state"] != "connected") {
            if (owner != null) resetLocked()
            return@synchronized null
        }
        if (owner !== service) {
            resetLocked()
            owner = service
        }
        val now = SystemClock.elapsedRealtime()
        if (client == null && !starting && now >= nextStart) {
            starting = true
            val token = epoch
            io.execute { connect(token) }
        }
        if (now - receivedAt <= 4000L) latest else null
    }

    private fun connect(token: Long) {
        var candidate: CommandClient? = null
        try {
            val options = CommandClientOptions().apply {
                addCommand(Libbox.CommandStatus)
                statusInterval = 1_000_000_000L
            }
            val created = CommandClient(Handler(token), options)
            candidate = created
            synchronized(lock) {
                if (token != epoch) return
                client = created
            }
            created.connect()
            synchronized(lock) {
                if (token == epoch) starting = false
            }
        } catch (_: Exception) {
            failed(token)
        } catch (_: LinkageError) {
            failed(token)
        } finally {
            val stale = synchronized(lock) { token != epoch || client !== candidate }
            if (stale) runCatching { candidate?.disconnect() }
        }
    }

    private fun failed(token: Long) = synchronized(lock) {
        if (token != epoch) return@synchronized
        val previous = client
        epoch++ // Reject queued callbacks from the failed stream.
        client = null
        starting = false
        latest = null
        receivedAt = 0L
        nextStart = SystemClock.elapsedRealtime() + 5000L
        if (previous != null) io.execute { runCatching { previous.disconnect() } }
    }

    private class Handler(private val token: Long) : CommandClientHandler {
        override fun connected() {}
        override fun disconnected(message: String?) { failed(token) }
        override fun setDefaultLogLevel(level: Int) {}
        override fun clearLogs() {}
        override fun writeLogs(messageList: LogIterator?) {}
        override fun writeGroups(message: OutboundGroupIterator?) {}
        override fun writeOutbounds(message: OutboundGroupItemIterator?) {}
        override fun initializeClashMode(modeList: StringIterator, currentMode: String) {}
        override fun updateClashMode(newMode: String) {}
        override fun writeConnectionEvents(events: ConnectionEvents?) {}
        override fun writeStatus(message: StatusMessage) = synchronized(lock) {
            if (token != epoch || owner !== NativeRuntime.service ||
                NativeRuntime.snapshot()["state"] != "connected") return@synchronized
            if (!message.trafficAvailable || message.uplinkTotal < 0 || message.downlinkTotal < 0) {
                latest = null
                return@synchronized
            }
            receivedAt = SystemClock.elapsedRealtime()
            latest = mapOf("uploaded" to message.uplinkTotal,
                "downloaded" to message.downlinkTotal, "monotonicMs" to receivedAt,
                "session" to token)
        }
    }
}
