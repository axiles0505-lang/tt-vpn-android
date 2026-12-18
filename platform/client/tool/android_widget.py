"""Generate Android-only home-screen widgets and a private quick-action bridge."""
from pathlib import Path
import re


def install_widget(target):
    source = target / "app/src/main"
    activities = list((source / "kotlin").rglob("MainActivity.kt"))
    if len(activities) != 1:
        raise SystemExit("Unexpected Flutter activity layout")
    activity = activities[0]
    original = activity.read_text(encoding="utf-8")
    match = re.search(r"(?m)^package\s+([\w.]+)\s*$", original)
    if not match or not re.search(r"class MainActivity\s*:\s*FlutterActivity\(\)", original):
        raise SystemExit("Unexpected Flutter activity template")
    package = match.group(1)
    java = source / "java/com/ttvpn/backup"
    java.mkdir(parents=True, exist_ok=True)
    (java / "TTBackupCipher.java").write_bytes(
        (Path(__file__).parent / "backup/TTBackupCipher.java").read_bytes())
    activity.write_text("package " + package + "\n" + """
import android.content.Intent
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import dev.idy.sing_box_flutter.TTWidgetRuntime
import dev.idy.sing_box_flutter.TTTrafficReader

class MainActivity : FlutterActivity() {
    private var widgetChannel: MethodChannel? = null
    private var pendingExport: Pair<ByteArray, MethodChannel.Result>? = null

    @Deprecated("Android document picker callback")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 7041) return
        val pending = pendingExport ?: return
        pendingExport = null
        val uri = data?.data
        if (resultCode != android.app.Activity.RESULT_OK || uri == null) {
            pending.second.success(false)
            return
        }
        Thread {
            try {
                contentResolver.openOutputStream(uri, "wt")?.use {
                    it.write(pending.first)
                } ?: error("No document stream")
                runOnUiThread { pending.second.success(true) }
            } catch (_: Exception) {
                runOnUiThread { pending.second.error("export_failed", "Could not save JSON", null) }
            }
        }.start()
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        CompactWidgetState.observe(applicationContext)
        widgetChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger,
            "com.ttvpn.platform/widget").also { channel ->
            channel.setMethodCallHandler { call, result ->
                when (call.method) {
                    "selectProfile" -> TTWidgetRuntime.select(call.arguments as? String) {
                        result.success(it)
                    }
                    "readTraffic" -> result.success(TTTrafficReader.read())
                    "stopTraffic" -> {
                        TTTrafficReader.stop()
                        result.success(true)
                    }
                    "vpnProtectionStatus" -> TTWidgetRuntime.protectionStatus {
                        result.success(it)
                    }
                    "openAppSettings" -> {
                        try {
                            startActivity(Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                                android.net.Uri.parse("package:" + packageName)))
                            result.success(true)
                        } catch (_: Exception) {
                            result.error("app_settings", "App settings unavailable", null)
                        }
                    }
                    "shareSensitive" -> {
                        try {
                            val value = requireNotNull(call.arguments as? String)
                            require(value.toByteArray(Charsets.UTF_8).size <= 512 * 1024)
                            startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).apply {
                                type = "text/plain"
                                putExtra(Intent.EXTRA_TEXT, value)
                            }, "TT VPN"))
                            result.success(true)
                        } catch (_: Exception) {
                            result.error("share_failed", "Could not open share chooser", null)
                        }
                    }
                    "openVpnSettings" -> {
                        try {
                            startActivity(Intent(android.provider.Settings.ACTION_VPN_SETTINGS))
                            result.success(true)
                        } catch (_: Exception) {
                            result.error("vpn_settings", "VPN settings unavailable", null)
                        }
                    }
                    "listApps" -> {
                        try {
                            val pm = packageManager
                            val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
                            val includeIcons = call.arguments == true
                            val apps = pm.queryIntentActivities(launcher, 0)
                                .distinctBy { it.activityInfo.packageName }
                                .filter { it.activityInfo.packageName != packageName }
                                .map { info ->
                                    val entry = mutableMapOf<String, Any>(
                                        "package" to info.activityInfo.packageName,
                                        "label" to info.loadLabel(pm).toString(),
                                        "system" to ((info.activityInfo.applicationInfo.flags and
                                            android.content.pm.ApplicationInfo.FLAG_SYSTEM) != 0))
                                    if (includeIcons) {
                                        try {
                                            val drawable = info.loadIcon(pm)
                                            val bitmap = android.graphics.Bitmap.createBitmap(48, 48, android.graphics.Bitmap.Config.ARGB_8888)
                                            drawable.setBounds(0, 0, 48, 48)
                                            drawable.draw(android.graphics.Canvas(bitmap))
                                            val output = java.io.ByteArrayOutputStream()
                                            bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, output)
                                            bitmap.recycle()
                                            entry["icon"] = output.toByteArray()
                                        } catch (_: Exception) {}
                                    }
                                    entry
                                }
                                .sortedBy { (it["label"] as String).lowercase() }
                            result.success(apps)
                        } catch (_: Exception) {
                            result.error("app_list", "App list unavailable", null)
                        }
                    }
                    "copySensitive" -> {
                        try {
                            val value = requireNotNull(call.arguments as? String)
                            require(value.toByteArray(Charsets.UTF_8).size <= 1024 * 1024)
                            val clip = android.content.ClipData.newPlainText("TT VPN", value)
                            if (android.os.Build.VERSION.SDK_INT >= 24) {
                                clip.description.extras = android.os.PersistableBundle().apply {
                                    putBoolean("android.content.extra.IS_SENSITIVE", true)
                                }
                            }
                            (getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager).setPrimaryClip(clip)
                            result.success(true)
                        } catch (_: Exception) {
                            result.error("copy_failed", "Could not copy data", null)
                        }
                    }
                    "protectScreen" -> {
                        if (call.arguments == true) {
                            window.addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE)
                        } else {
                            window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE)
                        }
                        result.success(true)
                    }
                    "backupSupported" -> result.success(android.os.Build.VERSION.SDK_INT >= 26)
                    "sealBackup", "openBackup" -> {
                        val input = call.argument<ByteArray>("data")
                        val pass = call.argument<String>("password")
                        if (android.os.Build.VERSION.SDK_INT < 26 || input == null || pass == null) {
                            result.error("unsupported", "Backup unavailable", null)
                        } else {
                            val encrypt = call.method == "sealBackup"
                            Thread {
                                try {
                                    val output = com.ttvpn.backup.TTBackupCipher.apply(encrypt, input, pass.toCharArray())
                                    runOnUiThread {
                                        try {
                                            result.success(output)
                                        } finally {
                                            output.fill(0)
                                        }
                                    }
                                } catch (_: Exception) {
                                    runOnUiThread { result.error("backup_failed", "Backup failed", null) }
                                } finally {
                                    input.fill(0)
                                }
                            }.start()
                        }
                    }
                    "exportJson", "exportBackup" -> {
                        try {
                            check(pendingExport == null)
                            val name = requireNotNull(call.argument<String>("name"))
                            val backup = call.method == "exportBackup"
                            val value = if (backup) {
                                require(name == "TT-VPN.ttvpn")
                                val bytes = requireNotNull(call.argument<ByteArray>("data"))
                                require(bytes.size in 53..(27 * 1024 * 1024 + 52))
                                bytes
                            } else {
                                require(name == "tt-vpn-server.json" || name == "tt-vpn-servers.json")
                                val bytes = requireNotNull(call.argument<String>("data")).toByteArray(Charsets.UTF_8)
                                require(bytes.size <= 25 * 1024 * 1024)
                                bytes
                            }
                            pendingExport = Pair(value, result)
                            startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                                addCategory(Intent.CATEGORY_OPENABLE)
                                type = if (backup) "application/octet-stream" else "application/json"
                                putExtra(Intent.EXTRA_TITLE, name)
                            }, 7041)
                        } catch (_: Exception) {
                            if (pendingExport?.second === result) pendingExport = null
                            result.error("export_failed", "Could not open document picker", null)
                        }
                    }
                    "loadProfiles" -> TTProfileStore.load(applicationContext, result)
                    "saveProfiles" -> TTProfileStore.save(applicationContext, call.arguments as? String, result)
                    else -> result.notImplemented()
                }
            }
        }
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        TTTrafficReader.stop()
        pendingExport?.second?.success(false)
        pendingExport = null
        widgetChannel?.setMethodCallHandler(null)
        widgetChannel = null
        super.cleanUpFlutterEngine(flutterEngine)
    }
}
""", encoding="utf-8")
    (activity.parent / "TTProfileStore.kt").write_text("package " + package + "\n" + """
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.security.KeyStore
import java.util.concurrent.Executors
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// App-private, excluded from Android backup. No plaintext profile files.
internal object TTProfileStore {
    private const val ALIAS = "tt-vpn-profiles-v1"
    private const val MAX_BYTES = 32 * 1024 * 1024
    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private fun file(context: Context) =
        AtomicFile(File(context.noBackupFilesDir, "profiles-v1.enc"))
    private fun key(create: Boolean): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = ks.getKey(ALIAS, null) as? SecretKey
        if (existing != null) return existing
        check(create) { "Profile storage key missing" }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).build())
        }.generateKey()
    }
    private fun complete(result: MethodChannel.Result, block: () -> Any?) {
        worker.execute {
            try {
                val value = block()
                main.post { result.success(value) }
            } catch (_: Exception) {
                main.post { result.error("profile_storage", "Profile storage unavailable", null) }
            }
        }
    }
    fun load(context: Context, result: MethodChannel.Result) = complete(result) {
        val encrypted = file(context)
        if (!encrypted.baseFile.exists() &&
            !File(encrypted.baseFile.path + ".bak").exists()) null
        else {
            val data = encrypted.openRead().use {
                check(it.channel.size() in 29L..(MAX_BYTES + 29L))
                it.readBytes()
            }
            check(data[0] == 1.toByte())
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(false),
                GCMParameterSpec(128, data.copyOfRange(1, 13)))
            cipher.doFinal(data.copyOfRange(13, data.size)).toString(Charsets.UTF_8)
        }
    }
    fun save(context: Context, value: String?, result: MethodChannel.Result) = complete(result) {
        val bytes = requireNotNull(value).toByteArray(Charsets.UTF_8)
        require(bytes.size <= MAX_BYTES)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(true))
        check(cipher.iv.size == 12)
        val data = byteArrayOf(1) + cipher.iv + cipher.doFinal(bytes)
        val encrypted = file(context)
        val stream = encrypted.startWrite()
        try {
            stream.write(data)
            encrypted.finishWrite(stream)
        } catch (e: Exception) {
            encrypted.failWrite(stream)
            throw e
        }
        true
    }
}
""", encoding="utf-8")
    (activity.parent / "TTWidget.kt").write_text("package " + package + "\n" + """
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.BroadcastReceiver
import android.content.Context
import android.content.ComponentName
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.widget.RemoteViews
import android.widget.Toast
import dev.idy.sing_box_flutter.TTWidgetRuntime
import java.util.concurrent.atomic.AtomicBoolean

// Only the immutable PendingIntent installed on a widget can reach this
// private receiver from the launcher. No VPN secrets are placed in intents.
class WidgetToggleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_TOGGLE) return
        val app = context.applicationContext
        val pending = goAsync()
        val finished = AtomicBoolean(false)
        val main = Handler(Looper.getMainLooper())
        fun finish() { if (finished.compareAndSet(false, true)) pending.finish() }
        main.postDelayed({ finish() }, 8000)
        CompactWidgetState.observe(app)
        TTWidgetRuntime.toggle(app) { outcome ->
            val message = when (outcome) {
                "profile_required" -> "Выберите профиль в TT VPN"
                "permission_required" -> "Разрешите VPN в приложении TT VPN"
                "error" -> "Не удалось переключить VPN"
                "unknown" -> "Состояние VPN неизвестно"
                else -> null
            }
            if (message != null) Toast.makeText(app, message, Toast.LENGTH_SHORT).show()
            finish()
        }
    }
    companion object {
        const val ACTION_TOGGLE = "com.ttvpn.platform.WIDGET_TOGGLE"
        fun pendingIntent(context: Context, id: Int): PendingIntent =
            PendingIntent.getBroadcast(context, id,
                Intent(context, WidgetToggleReceiver::class.java).setAction(ACTION_TOGGLE),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    }
}

class TTWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        CompactWidgetState.renderWide(context, manager, ids)
        CompactWidgetState.observe(context.applicationContext)
    }
}

internal object CompactWidgetState {
    private var state = "unknown"
    private var observing = false
    fun observe(app: Context) {
        if (observing) return
        observing = true
        TTWidgetRuntime.observe { publish(app.applicationContext, it) }
    }
    fun publish(context: Context, value: String?) {
        state = when (value) {
            "disconnected", "connecting", "connected", "disconnecting", "error" -> value
            else -> "unknown"
        }
        val manager = AppWidgetManager.getInstance(context)
        render(context, manager, manager.getAppWidgetIds(ComponentName(context, TTCompactWidget::class.java)))
        renderWide(context, manager, manager.getAppWidgetIds(ComponentName(context, TTWidget::class.java)))
    }

    private fun background(): Int = when (state) {
        "connected" -> R.drawable.tt_compact_connected
        "connecting", "disconnecting" -> R.drawable.tt_compact_pending
        "disconnected", "error" -> R.drawable.tt_compact_off
        else -> R.drawable.tt_compact_unknown
    }
    private fun description(): String = when (state) {
        "connected" -> "TT VPN: туннель запущен, трафик не проверен"
        "connecting" -> "TT VPN: подключение"
        "disconnecting" -> "TT VPN: отключение"
        "disconnected" -> "TT VPN: отключён"
        "error" -> "TT VPN: ошибка"
        else -> "TT VPN: состояние неизвестно или профиль не выбран"
    }
    private fun powerIcon(): Int = when (state) {
        "connected" -> R.drawable.tt_power_connected
        "connecting", "disconnecting" -> R.drawable.tt_power_pending
        "disconnected", "error" -> R.drawable.tt_power_off
        else -> R.drawable.tt_power_unknown
    }

    fun render(context: Context, manager: AppWidgetManager, ids: IntArray) {
        for (id in ids) {
            val views = RemoteViews(context.packageName, R.layout.tt_widget_compact)
            views.setImageViewResource(R.id.tt_compact_frame, background())
            views.setContentDescription(R.id.tt_compact_root, description())
            views.setOnClickPendingIntent(R.id.tt_compact_root, WidgetToggleReceiver.pendingIntent(context, id))
            manager.updateAppWidget(id, views)
        }
    }
    fun renderWide(context: Context, manager: AppWidgetManager, ids: IntArray) {
        for (id in ids) {
            val views = RemoteViews(context.packageName, R.layout.tt_widget)
            val open = Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            views.setOnClickPendingIntent(R.id.tt_widget_logo,
                PendingIntent.getActivity(context, id, open,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
            views.setOnClickPendingIntent(R.id.tt_widget_toggle, WidgetToggleReceiver.pendingIntent(context, id))
            views.setImageViewResource(R.id.tt_widget_toggle, powerIcon())
            views.setContentDescription(R.id.tt_widget_toggle, description())
            manager.updateAppWidget(id, views)
        }
    }
}

class TTCompactWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        CompactWidgetState.render(context, manager, ids)
        CompactWidgetState.observe(context.applicationContext)
    }
}
""", encoding="utf-8")
    manifest = source / "AndroidManifest.xml"
    xml = manifest.read_text(encoding="utf-8")
    if xml.count("</application>") != 1:
        raise SystemExit("Unexpected Android manifest")
    # Query launchable apps only; do not request QUERY_ALL_PACKAGES.
    if "<queries>" in xml:
        xml = xml.replace("<queries>", """<queries>
        <intent><action android:name="android.intent.action.MAIN"/>
            <category android:name="android.intent.category.LAUNCHER"/></intent>""", 1)
    else:
        xml = xml.replace("</manifest>", """<queries>
        <intent><action android:name="android.intent.action.MAIN"/>
            <category android:name="android.intent.category.LAUNCHER"/></intent>
    </queries></manifest>""", 1)
    xml = xml.replace("</application>", f"""
        <receiver android:name="{package}.TTWidget" android:exported="false"
            android:label="TT VPN — управление">
            <intent-filter><action android:name="android.appwidget.action.APPWIDGET_UPDATE"/></intent-filter>
            <meta-data android:name="android.appwidget.provider" android:resource="@xml/tt_widget_info"/>
        </receiver>
        <receiver android:name="{package}.TTCompactWidget" android:exported="false"
            android:label="TT VPN — иконка">
            <intent-filter><action android:name="android.appwidget.action.APPWIDGET_UPDATE"/></intent-filter>
            <meta-data android:name="android.appwidget.provider" android:resource="@xml/tt_widget_compact_info"/>
        </receiver>
        <receiver android:name="{package}.WidgetToggleReceiver" android:exported="false"/>
    </application>""")
    manifest.write_text(xml, encoding="utf-8")
    res = source / "res"
    for folder in ("layout", "xml", "drawable"):
        (res / folder).mkdir(parents=True, exist_ok=True)
    (res / "drawable/tt_widget_bg.xml").write_text("""<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <solid android:color="#17191E"/>
    <stroke android:width="1dp" android:color="#30323B"/>
    <corners android:radius="20dp"/>
</shape>""", encoding="utf-8")
    (res / "layout/tt_widget.xml").write_text("""<LinearLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:layout_width="match_parent" android:layout_height="match_parent"
    android:orientation="horizontal" android:gravity="center_vertical" android:padding="8dp"
    android:background="@drawable/tt_widget_bg">
    <ImageView android:id="@+id/tt_widget_logo" android:layout_width="56dp"
        android:layout_height="56dp" android:src="@drawable/tt_launcher_art"
        android:scaleType="fitCenter" android:contentDescription="Открыть TT VPN"/>
    <ImageView android:id="@+id/tt_widget_toggle" android:layout_width="0dp"
        android:layout_weight="1" android:layout_height="match_parent" android:minHeight="44dp"
        android:src="@drawable/tt_power_unknown" android:scaleType="centerInside"
        android:padding="6dp"
        android:contentDescription="Управление VPN: включить или отключить"/>
</LinearLayout>""", encoding="utf-8")
    (res / "xml/tt_widget_info.xml").write_text("""<appwidget-provider xmlns:android="http://schemas.android.com/apk/res/android"
    android:minWidth="110dp" android:minHeight="48dp"
    android:targetCellWidth="2" android:targetCellHeight="1"
    android:initialLayout="@layout/tt_widget" android:previewImage="@drawable/tt_launcher_art"
    android:updatePeriodMillis="0" android:resizeMode="none" android:widgetCategory="home_screen"/>
""", encoding="utf-8")

    for name, color in (("connected", "#35C780"), ("pending", "#FFB74D"),
                        ("off", "#E53935"), ("unknown", "#757B85")):
        (res / f"drawable/tt_power_{name}.xml").write_text(f"""<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="36dp" android:height="36dp"
    android:viewportWidth="24" android:viewportHeight="24">
    <path android:fillColor="#00000000" android:strokeColor="{color}"
        android:strokeWidth="2.4" android:strokeLineCap="round"
        android:pathData="M12,2.5 L12,11 M6.2,5.7 A9,9 0,1 0,17.8 5.7"/>
</vector>""", encoding="utf-8")
        (res / f"drawable/tt_compact_{name}.xml").write_text(f"""<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="72dp" android:height="72dp"
    android:viewportWidth="72" android:viewportHeight="72">
    <path android:fillColor="#101114" android:strokeColor="{color}"
        android:strokeWidth="1.8"
        android:pathData="M19,3 H53 Q69,3 69,19 V53 Q69,69 53,69 H19 Q3,69 3,53 V19 Q3,3 19,3 Z"/>
</vector>""", encoding="utf-8")
    (res / "layout/tt_widget_compact.xml").write_text("""<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:id="@+id/tt_compact_root" android:layout_width="match_parent"
    android:layout_height="match_parent">
    <ImageView android:id="@+id/tt_compact_frame"
        android:layout_width="match_parent" android:layout_height="match_parent"
        android:padding="2dp" android:src="@drawable/tt_compact_unknown"
        android:scaleType="fitCenter" android:importantForAccessibility="no"/>
    <ImageView android:layout_width="match_parent" android:layout_height="match_parent"
        android:padding="10dp" android:src="@drawable/tt_launcher_art"
        android:scaleType="fitCenter" android:importantForAccessibility="no"/>
</FrameLayout>""", encoding="utf-8")
    (res / "xml/tt_widget_compact_info.xml").write_text("""<appwidget-provider xmlns:android="http://schemas.android.com/apk/res/android"
    android:minWidth="48dp" android:minHeight="48dp"
    android:targetCellWidth="1" android:targetCellHeight="1"
    android:initialLayout="@layout/tt_widget_compact" android:previewImage="@drawable/tt_launcher_art"
    android:updatePeriodMillis="0" android:resizeMode="none" android:widgetCategory="home_screen"/>
""", encoding="utf-8")
