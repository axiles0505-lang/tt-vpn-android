// SPDX-License-Identifier: GPL-3.0-or-later
// Integration candidate for the pinned idy/sing-box-flutter Android module.
// Must be compiled in that module: NativeRuntime is Kotlin-internal.
// No Flutter activity, Intent credentials, reflection or persistent secret storage.
package dev.idy.sing_box_flutter

import android.content.Context
import android.net.VpnService

object TTWidgetRuntime {
    // All selection and toggle operations are serialized on the existing worker.
    @Volatile private var selectedConfig: String? = null
    private var listener: ((Map<String, String>) -> Unit)? = null

    private fun displayState(state: String): String =
        if ((state == "disconnected" || state == "error") && selectedConfig == null) "unknown" else state

    private fun refresh() {
        val current = NativeRuntime.snapshot()
        val callback = listener
        if (callback != null) NativeRuntime.main.post { callback(current) }
    }

    fun select(config: String?, completed: (Boolean) -> Unit) {
        NativeRuntime.worker.execute {
            try {
                if (config != null) {
                    require(config.toByteArray(Charsets.UTF_8).size <= 1024 * 1024)
                    NativeRuntime.requireInitialized()
                    NativeRuntime.checkConfig(config)
                }
                selectedConfig = config
                refresh()
                NativeRuntime.main.post { completed(true) }
            } catch (_: Exception) {
                selectedConfig = null
                refresh()
                NativeRuntime.main.post { completed(false) }
            } catch (_: LinkageError) {
                selectedConfig = null
                refresh()
                NativeRuntime.main.post { completed(false) }
            }
        }
    }

    // Only a private, explicitly user-triggered widget receiver may call toggle.
    // No permission dialog or activity launch happens here.
    fun toggle(context: Context, completed: (String) -> Unit) {
        val app = context.applicationContext
        NativeRuntime.worker.execute {
            fun finish(outcome: String) {
                NativeRuntime.main.post { completed(outcome) }
            }
            try {
                when (NativeRuntime.snapshot()["state"]) {
                    "connected" -> { NativeRuntime.stop(); finish("stop_requested") }
                    "connecting", "disconnecting" -> finish("busy")
                    "disconnected", "error" -> {
                        val config = selectedConfig
                        if (config == null || !NativeRuntime.initialized) {
                            finish("profile_required")
                        } else if (VpnService.prepare(app) != null) {
                            finish("permission_required")
                        } else {
                            NativeRuntime.start(app, config, "TT VPN")
                            finish("start_requested")
                        }
                    }
                    else -> finish("unknown")
                }
            } catch (_: Exception) {
                finish("error")
            } catch (_: LinkageError) {
                finish("error")
            }
        }
    }

    // Never infer lockdown from a connected tunnel or a saved UI preference.
    // These OS methods describe the live service on Android 10 and newer.
    fun protectionStatus(completed: (Map<String, Boolean?>) -> Unit) {
        NativeRuntime.worker.execute {
            val service = NativeRuntime.service
            val state = NativeRuntime.snapshot()["state"]
            val known = android.os.Build.VERSION.SDK_INT >= 29 &&
                service != null && state == "connected"
            val result: Map<String, Boolean?> = if (known) {
                try {
                    mapOf("alwaysOn" to service!!.isAlwaysOn,
                        "lockdown" to service!!.isLockdownEnabled)
                } catch (_: Exception) {
                    mapOf("alwaysOn" to null, "lockdown" to null)
                }
            } else mapOf("alwaysOn" to null, "lockdown" to null)
            NativeRuntime.main.post { completed(result) }
        }
    }

    // Native status events are delivered on main; callbacks must not retain an Activity.
    fun observe(callback: (String) -> Unit) {
        NativeRuntime.worker.execute {
            listener?.let { NativeRuntime.unsubscribe(it) }
            val next: (Map<String, String>) -> Unit = { event ->
                callback(displayState(event["state"] ?: "unknown"))
            }
            listener = next
            NativeRuntime.subscribe(next)
        }
    }
}
