package com.ttvpn.app

import android.app.Application
import com.wireguard.android.backend.Tunnel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class TtVpnApp : Application() {
    internal val controller by lazy { WireGuardController(this) }
    internal val busy = MutableStateFlow(false)
    internal val message = MutableStateFlow("")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    // The operation belongs to the process so rotating or closing the screen cannot orphan it.
    internal fun changeTunnel(gateway: TestGateway?) {
        if (!busy.compareAndSet(false, true)) return
        message.value = ""
        scope.launch {
            try {
                withContext(Dispatchers.IO) {
                    if (gateway == null) {
                        check(controller.disconnect() == Tunnel.State.DOWN)
                    } else {
                        val config = gateway.configuration(DeviceIdentity.load(this@TtVpnApp))
                        check(controller.connect(config) == Tunnel.State.UP)
                        gateway.save(this@TtVpnApp)
                    }
                }
            } catch (e: Exception) {
                message.value = if (gateway == null) "Не удалось выключить туннель. Повторите попытку."
                    else "Не удалось запустить туннель. Проверьте параметры сервера и разрешение VPN."
            } finally {
                busy.value = false
            }
        }
    }
}
