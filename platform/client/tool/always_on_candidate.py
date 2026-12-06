"""Prepare the Always-on lifecycle candidate against the pinned SDK.

This patch is NOT installed by the APK workflow. The production SDK still
opts out of Android Always-on. Only source checks exercise the transformation.
"""
from pathlib import Path


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Pinned native source anchor changed")
    return source.replace(old, new, 1)


def patch_runtime(source):
    return replace_once(source,
        "    fun takeStart(): StartRequest? = synchronized(lock) {",
        """    // Called on the worker, only after the service has verified OS Always-on.
    fun restoreSystemStart(context: Context): StartRequest? {
        if (VpnService.prepare(context) != null) return null
        initialize(context, "TT VPN")
        val config = AlwaysOnConfigStore.load(context) ?: return null
        if (!Libbox.hasTunInbound(config)) return null
        val request = synchronized(lock) {
            if (pendingStart != null || snapshot()["state"] == "connected") return null
            generation++
            StartRequest(generation, config, "TT VPN")
        }
        publish("connecting")
        return request
    }

    fun takeStart(): StartRequest? = synchronized(lock) {""")


def patch_service(source):
    source = replace_once(source,
        '    private var sessionName = "sing-box"',
        '''    private var sessionName = "sing-box"
    // The exact config of the running service; worker-owned, not from an Intent.
    private var activeConfig: String? = null

    // Future UI calls this only after explicit restart consent.
    internal fun persistActiveRestartProfile(): Boolean {
        val config = activeConfig ?: return false
        if (NativeRuntime.snapshot()["state"] != "connected" ||
            revoked.get() || destroyed.get() || prepare(this) != null) return false
        AlwaysOnConfigStore.save(this, config)
        return true
    }''')
    source = replace_once(source,
        '''        val request = NativeRuntime.takeStart()
        NativeRuntime.worker.execute {
            if (request == null || !NativeRuntime.isCurrent(request) || destroyed.get() || revoked.get()) {
                if (commandServer == null) shutdownOnWorker()
            } else {
                startOnWorker(request)
            }
        }
        // No configuration is persisted in an Intent; process death must require an explicit new start.''',
        '''        val request = NativeRuntime.takeStart()
        // Never restore on an app's ACTION_START with a missing request.
        val systemRequest = Build.VERSION.SDK_INT >= 29 &&
            (intent == null || intent.action == VpnService.SERVICE_INTERFACE) &&
            isAlwaysOn
        NativeRuntime.worker.execute {
            if (destroyed.get() || revoked.get()) {
                if (commandServer == null) shutdownOnWorker()
                return@execute
            }
            if (commandServer != null && request == null) return@execute
            val effective = request ?: if (systemRequest) {
                try { NativeRuntime.restoreSystemStart(this) }
                catch (_: Exception) { null }
                catch (_: LinkageError) { null }
            } else null
            if (effective == null || !NativeRuntime.isCurrent(effective) ||
                destroyed.get() || revoked.get()) {
                if (commandServer == null) shutdownOnWorker()
            } else {
                startOnWorker(effective)
            }
        }
        // The system owns Always-on restarts, not START_STICKY.''')
    source = replace_once(source,
        '            showNotification("Connected")\n            NativeRuntime.publish("connected")',
        '            showNotification("Connected")\n            activeConfig = request.config\n            NativeRuntime.publish("connected")')
    source = replace_once(source,
        '        if (completion != null) stopCompletions.add(completion)\n        shutdownOnWorker()',
        '''        if (completion != null) stopCompletions.add(completion)
        // Explicit stop cancels restart consent. Failure must not keep the tunnel running.
        try { AlwaysOnConfigStore.clear(this) } catch (_: Exception) {}
        shutdownOnWorker()''')
    source = replace_once(source,
        '        val server = commandServer\n        commandServer = null',
        '        activeConfig = null\n        val server = commandServer\n        commandServer = null')
    source = replace_once(source,
        '        NativeRuntime.worker.execute { shutdownOnWorker("Android revoked VPN permission.") }',
        '''        NativeRuntime.worker.execute {
            try { AlwaysOnConfigStore.clear(this) } catch (_: Exception) {}
            shutdownOnWorker("Android revoked VPN permission.")
        }''')
    return source


def check_pinned_candidate(folder: Path):
    runtime = patch_runtime((folder / "NativeRuntime.kt").read_text(encoding="utf-8"))
    service = patch_service((folder / "SingBoxVpnService.kt").read_text(encoding="utf-8"))
    assert "restoreSystemStart" in runtime
    assert "persistActiveRestartProfile" in service
    assert "AlwaysOnConfigStore.clear(this)" in service
    assert "START_NOT_STICKY" in service
    # Deliberately do not write into the SDK, or change its manifest.
    return runtime, service
