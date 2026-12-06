package com.ttvpn.app

import android.app.Activity
import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.wireguard.android.backend.Tunnel
import com.wireguard.config.Config
import java.io.BufferedReader
import java.io.StringReader
import java.util.concurrent.Executors
import kotlinx.coroutines.delay

private val Bg = Color(0xFF101114)
private val Panel = Color(0xFF1B1D22)
private val Red = Color(0xFFE53935)
private val Amber = Color(0xFFFFB74D)
private val Green = Color(0xFF39C781)
private val Muted = Color(0xFFADB0B9)
private val White = Color(0xFFF7F7F8)

// Test profiles live only in process memory; never log or persist private keys.
private object Session {
    private lateinit var controller: VpnEngine
    private var polling = false
    private var startedAt = 0L
    var elapsedSeconds by mutableStateOf(0L)
        private set
    var metrics by mutableStateOf<TunnelMetrics?>(null)
        private set
    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var profile: String? = null
    var hasProfile by mutableStateOf(false)
        private set
    var busy by mutableStateOf(false)
        private set
    var up by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
        private set

    fun init(context: Context) {
        if (!::controller.isInitialized) controller = WireGuardController(context.applicationContext)
    }

    fun refresh() {
        val active = controller.state() == Tunnel.State.UP
        if (active && !up) startedAt = SystemClock.elapsedRealtime()
        if (!active) {
            metrics = null
            elapsedSeconds = 0L
            startedAt = 0L
        }
        up = active
        if (active) elapsedSeconds = (SystemClock.elapsedRealtime() - startedAt).coerceAtLeast(0L) / 1000
    }

    fun pollMetrics() {
        refresh()
        if (!up || busy || polling) return
        polling = true
        val sessionStart = startedAt
        worker.execute {
            val result = try { controller.metrics() } catch (_: Exception) { null }
            main.post {
                polling = false
                if (up && !busy && sessionStart == startedAt) metrics = result
            }
        }
    }

    val handshakeAgeSeconds: Long?
        get() = metrics?.lastHandshakeMillis?.takeIf { it > 0L }?.let {
            (System.currentTimeMillis() - it).coerceAtLeast(0L) / 1000
        }

    val recentHandshake: Boolean
        get() = handshakeAgeSeconds?.let { it <= 180L } == true

    fun importProfile(context: Context, uri: Uri) {
        if (busy || up) return
        busy = true
        message = ""
        val resolver = context.applicationContext.contentResolver
        worker.execute {
            try {
                val bytes = resolver.openInputStream(uri)?.use { stream ->
                    val out = java.io.ByteArrayOutputStream()
                    val buffer = ByteArray(4096)
                    while (true) {
                        val n = stream.read(buffer)
                        if (n < 0) break
                        require(out.size() + n <= 65536)
                        out.write(buffer, 0, n)
                    }
                    out.toByteArray()
                } ?: error("No file")
                val value = bytes.toString(Charsets.UTF_8)
                val parsed = Config.parse(BufferedReader(StringReader(value)))
                require(parsed.peers.isNotEmpty())
                main.post {
                    profile = value
                    hasProfile = true
                    busy = false
                    message = "Профиль загружен. Можно подключиться."
                }
            } catch (_: Exception) {
                main.post { busy = false; message = "Не удалось прочитать профиль WireGuard." }
            }
        }
    }

    fun requestConsent() = controller.prepareVpnPermission()

    fun denied() { message = "Разрешение VPN не предоставлено." }

    fun toggle() {
        if (busy) return
        refresh()
        val disconnect = up
        val value = profile
        if (!disconnect && value == null) return
        busy = true
        message = ""
        worker.execute {
            try {
                if (disconnect) controller.disconnect() else controller.connect(requireNotNull(value))
                main.post {
                    refresh()
                    busy = false
                    message = if (up) "" else "VPN отключён."
                }
            } catch (_: Exception) {
                main.post {
                    refresh()
                    busy = false
                    message = "Не удалось изменить состояние VPN. Проверьте профиль и сеть."
                }
            }
        }
    }

    fun clear() {
        if (busy || up) return
        profile = null
        hasProfile = false
        message = "Профиль удалён из памяти."
    }
}

class MainActivity : ComponentActivity() {
    private val picker = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) Session.importProfile(this, uri)
    }
    private val consent = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) Session.toggle() else Session.denied()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Session.init(this)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Red, surface = Panel, background = Bg)) {
                Surface(color = Bg, modifier = Modifier.fillMaxSize()) {
                    HomeScreen(
                        onImport = { picker.launch(arrayOf("*/*")) },
                        onToggle = {
                            Session.refresh()
                            if (Session.up) Session.toggle()
                            else {
                                val intent = Session.requestConsent()
                                if (intent == null) Session.toggle() else consent.launch(intent)
                            }
                        }
                    )
                }
            }
        }
    }
}

@Composable
private fun HomeScreen(onImport: () -> Unit, onToggle: () -> Unit) {
    LaunchedEffect(Unit) {
        while (true) { Session.pollMetrics(); delay(1000) }
    }
    val color = when {
        !Session.up -> Red
        Session.recentHandshake -> Green
        else -> Amber
    }
    val status = when {
        !Session.up -> "VPN отключён"
        Session.recentHandshake -> "Сервер ответил"
        Session.handshakeAgeSeconds != null -> "Давно нет ответа сервера"
        Session.elapsedSeconds >= 15L -> "Нет ответа сервера"
        else -> "Ожидаем ответ сервера"
    }
    val enabled = !Session.busy && (Session.up || Session.hasProfile)
    val action = if (Session.up) "ОТКЛЮЧИТЬСЯ" else "ПОДКЛЮЧИТЬСЯ"
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(42.dp).background(Red, RoundedCornerShape(12.dp)), contentAlignment = Alignment.Center) {
                Text("TT", color = White, fontWeight = FontWeight.Black, fontSize = 17.sp)
            }
            Text("  VPN", color = White, fontWeight = FontWeight.Bold, fontSize = 22.sp)
            Spacer(Modifier.weight(1f))
            Text("BETA 0.4", color = Muted, fontSize = 12.sp)
        }
        Text("ВАШЕ СОЕДИНЕНИЕ", color = Muted, fontSize = 12.sp, letterSpacing = 2.sp)
        Surface(
            onClick = onToggle, enabled = enabled, shape = CircleShape,
            color = color.copy(alpha = 0.09f),
            border = BorderStroke(2.dp, color.copy(alpha = if (enabled) 1f else 0.45f)),
            modifier = Modifier.size(148.dp)
        ) {
            Box(contentAlignment = Alignment.Center) {
                if (Session.busy) CircularProgressIndicator(color = color, modifier = Modifier.size(36.dp))
                else Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("TT", color = color, fontSize = 40.sp, fontWeight = FontWeight.Black)
                    Text("VPN", color = White, fontSize = 14.sp, letterSpacing = 3.sp)
                }
            }
        }
        Text(status, color = White, fontSize = 19.sp, fontWeight = FontWeight.Bold)
        Text(
            if (Session.up) {
                if (Session.recentHandshake) "Handshake подтверждён • интернет отдельно не проверен"
                else if (Session.metrics == null) "Статистика пока недоступна"
                else "Туннель запущен, защищённый обмен не подтверждён"
            } else if (Session.hasProfile) "Профиль готов к подключению" else "Импортируйте профиль WireGuard (.conf)",
            color = Muted, textAlign = TextAlign.Center, fontSize = 14.sp
        )
        Button(onClick = onToggle, enabled = enabled, modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp),
            colors = ButtonDefaults.buttonColors(containerColor = color, contentColor = Color.Black),
            shape = RoundedCornerShape(14.dp)) { Text(action, fontWeight = FontWeight.Bold) }
        if (Session.up) {
            Surface(color = Panel, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("ДИАГНОСТИКА WIREGUARD", color = Muted, fontSize = 12.sp)
                    Text("Время туннеля: ${Session.elapsedSeconds} с", color = White)
                    Text("Принято: ${Session.metrics?.receivedBytes?.let { formatBytes(it) } ?: "—"}", color = White)
                    Text("Передано: ${Session.metrics?.sentBytes?.let { formatBytes(it) } ?: "—"}", color = White)
                    Text("Последний handshake: ${Session.handshakeAgeSeconds?.let { "$it с назад" } ?: "не подтверждён"}", color = color)
                    Text("Счётчики относятся к туннелю. Handshake не доказывает доступность сайтов или отсутствие утечек.", color = Muted, fontSize = 12.sp)
                }
            }
        }
        if (Session.message.isNotEmpty()) Text(Session.message, color = Muted, fontSize = 13.sp, textAlign = TextAlign.Center)
        Surface(color = Panel, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("СЕРВЕР / ПРОФИЛЬ", color = Muted, fontSize = 12.sp)
                Text(if (Session.hasProfile) "Пользовательский WireGuard" else "Сервер не настроен", color = White, fontWeight = FontWeight.SemiBold)
                OutlinedButton(onClick = onImport, enabled = !Session.busy && !Session.up, modifier = Modifier.fillMaxWidth()) {
                    Text(if (Session.hasProfile) "Заменить профиль" else "Импортировать .conf", color = White)
                }
                if (Session.hasProfile) TextButton(onClick = { Session.clear() }, enabled = !Session.busy && !Session.up) {
                    Text("Удалить профиль", color = Muted)
                }
                Text("Ключи хранятся только в памяти приложения. После перезапуска процесса импорт потребуется снова.", color = Muted, fontSize = 12.sp)
            }
        }
        Surface(color = Panel, shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("TT VPN Premium", color = White, fontWeight = FontWeight.Bold)
                Text("Выбор стран и дополнительные возможности появятся после подключения серверной инфраструктуры.", color = Muted, fontSize = 13.sp)
            }
        }
        Text("WireGuard • Тестовая версия • 0.4.0", color = Muted, fontSize = 11.sp)
    }
}

private fun formatBytes(bytes: Long): String = when {
    bytes >= 1024L * 1024 -> String.format(java.util.Locale.US, "%.2f МиБ", bytes / 1048576.0)
    bytes >= 1024 -> String.format(java.util.Locale.US, "%.2f КиБ", bytes / 1024.0)
    else -> "$bytes Б"
}
