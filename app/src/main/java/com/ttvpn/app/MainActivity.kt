package com.ttvpn.app

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.wireguard.android.backend.Tunnel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Color(0xFFFF766D),
                background = Color(0xFF101114), surface = Color(0xFF1B1D22))) {
                Surface(Modifier.fillMaxSize()) { HomeScreen(application as TtVpnApp) }
            }
        }
    }
}

@Composable
private fun HomeScreen(app: TtVpnApp) {
    val tunnel by app.controller.states.collectAsState()
    val busy by app.busy.collectAsState()
    val message by app.message.collectAsState()
    val active = tunnel == Tunnel.State.UP
    var requesting by rememberSaveable { mutableStateOf(false) }
    val editable = !active && !busy && !requesting
    val saved = remember { TestGateway.read(app) }
    var endpoint by rememberSaveable { mutableStateOf(saved.endpoint) }
    var serverKey by rememberSaveable { mutableStateOf(saved.publicKey) }
    var address by rememberSaveable { mutableStateOf(saved.address) }
    var dns by rememberSaveable { mutableStateOf(saved.dns) }
    var deviceKey by remember { mutableStateOf("") }
    var keyFailed by remember { mutableStateOf(false) }
    var keyAttempt by remember { mutableIntStateOf(0) }
    LaunchedEffect(keyAttempt) {
        keyFailed = false
        try {
            deviceKey = withContext(Dispatchers.IO) { DeviceIdentity.load(app).publicKey.toBase64() }
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            keyFailed = true
        }
    }
    val gateway = TestGateway(endpoint, serverKey, address, dns)
    val consent = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        val pending = requesting
        requesting = false
        if (pending && it.resultCode == Activity.RESULT_OK) app.changeTunnel(gateway)
        else if (pending) app.message.value = "Разрешение VPN отклонено."
    }

    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()
        .verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("TT VPN", style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
        Text(when {
            busy -> "Изменение состояния туннеля…"
            requesting -> "Ожидаем разрешение Android"
            active -> "VPN-туннель включён на телефоне"
            else -> "VPN выключен"
        }, style = MaterialTheme.typography.titleLarge)
        if (active) Text("Доступность сервера и выход в интернет ещё нужно проверить.")
        if (message.isNotBlank()) Text(message, color = MaterialTheme.colorScheme.error)

        Button(onClick = {
            if (active) app.changeTunnel(null)
            else try {
                val intent = app.controller.prepareVpnPermission()
                if (intent == null) app.changeTunnel(gateway) else {
                    requesting = true
                    consent.launch(intent)
                }
            } catch (e: Exception) {
                requesting = false
                app.message.value = "Android не смог открыть запрос разрешения VPN."
            }
        }, enabled = !busy && !requesting && (active || listOf(deviceKey, endpoint, serverKey, address, dns).all { it.isNotBlank() }),
            modifier = Modifier.fillMaxWidth()) {
            Text(if (active) "Отключиться" else "Подключиться")
        }

        HorizontalDivider()
        Text("Ключ этого телефона", style = MaterialTheme.typography.titleMedium)
        Text("Для регистрации телефона на сервере понадобится его открытый ключ.")
        when {
            keyFailed -> OutlinedButton(onClick = { keyAttempt++ }) { Text("Повторить загрузку ключа") }
            deviceKey.isEmpty() -> Text("Подготовка ключа…")
            else -> {
                Text(deviceKey, style = MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick = {
                    (app.getSystemService(android.content.Context.CLIPBOARD_SERVICE) as ClipboardManager)
                        .setPrimaryClip(ClipData.newPlainText("TT VPN • открытый ключ", deviceKey))
                    if (android.os.Build.VERSION.SDK_INT < 33)
                        Toast.makeText(app, "Открытый ключ скопирован", Toast.LENGTH_SHORT).show()
                }) { Text("Скопировать открытый ключ") }
            }
        }

        HorizontalDivider()
        Text("Тестовый сервер", style = MaterialTheme.typography.titleMedium)
        Text("Введите параметры, полученные от администратора сервера.")
        GatewayField("Адрес сервера и порт", endpoint, editable) { endpoint = it }
        GatewayField("Открытый ключ сервера", serverKey, editable) { serverKey = it }
        GatewayField("VPN-адрес телефона с префиксом", address, editable) { address = it }
        GatewayField("IP-адрес DNS-сервера", dns, editable) { dns = it }
    }
}

@Composable
private fun GatewayField(label: String, value: String, enabled: Boolean, change: (String) -> Unit) {
    OutlinedTextField(value, change, label = { Text(label) }, singleLine = true,
        enabled = enabled, modifier = Modifier.fillMaxWidth())
}
