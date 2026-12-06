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
    activity.write_text("package " + package + "\n" + """
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var widgetChannel: MethodChannel? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        widgetChannel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger,
            "com.ttvpn.platform/widget").also { channel ->
            channel.setMethodCallHandler { call, result ->
                when (call.method) {
                    "takeAction" -> result.success(WidgetAction.take())
                    "setState" -> {
                        CompactWidgetState.publish(this, call.arguments as? String)
                        result.success(null)
                    }
                    else -> result.notImplemented()
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        widgetChannel?.invokeMethod("actionAvailable", null)
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        CompactWidgetState.publish(this, null)
        widgetChannel?.setMethodCallHandler(null)
        widgetChannel = null
        super.cleanUpFlutterEngine(flutterEngine)
    }
}
""", encoding="utf-8")
    (activity.parent / "TTWidget.kt").write_text("package " + package + "\n" + """
import android.app.Activity
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.Context
import android.content.ComponentName
import android.content.Intent
import android.os.Bundle
import android.os.SystemClock
import android.widget.RemoteViews

// The exported MainActivity never trusts intent extras for VPN commands.
// Only the private widget entry activity can set this one-shot request.
internal object WidgetAction {
    private var at: Long? = null
    fun mark() { at = SystemClock.elapsedRealtime() }
    fun take(): Boolean {
        val value = at
        at = null
        return value != null && SystemClock.elapsedRealtime() - value in 0L..10000L
    }
}

class WidgetToggleActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) {
            WidgetAction.mark()
            startActivity(Intent(this, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            })
        }
        finish()
    }
}

class TTWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        for (id in ids) {
            val views = RemoteViews(context.packageName, R.layout.tt_widget)
            val open = Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            val toggle = Intent(context, WidgetToggleActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            views.setOnClickPendingIntent(R.id.tt_widget_logo,
                PendingIntent.getActivity(context, id, open, flags))
            views.setOnClickPendingIntent(R.id.tt_widget_toggle,
                PendingIntent.getActivity(context, id, toggle, flags))
            manager.updateAppWidget(id, views)
        }
    }
}

// Only native lifecycle observations from the Flutter controller reach this state.
// No profile data or credentials are persisted in the launcher.
internal object CompactWidgetState {
    private var state = "unknown"
    fun publish(context: Context, value: String?) {
        state = when (value) {
            "disconnected", "connecting", "connected", "disconnecting", "error" -> value
            else -> "unknown"
        }
        val manager = AppWidgetManager.getInstance(context)
        val ids = manager.getAppWidgetIds(ComponentName(context, TTCompactWidget::class.java))
        render(context, manager, ids)
    }

    fun render(context: Context, manager: AppWidgetManager, ids: IntArray) {
        val background = when (state) {
            "connected" -> R.drawable.tt_compact_connected
            "connecting", "disconnecting" -> R.drawable.tt_compact_pending
            "disconnected", "error" -> R.drawable.tt_compact_off
            else -> R.drawable.tt_compact_unknown
        }
        val description = when (state) {
            "connected" -> "TT VPN: туннель запущен, трафик не проверен"
            "connecting" -> "TT VPN: подключение"
            "disconnecting" -> "TT VPN: отключение"
            "disconnected" -> "TT VPN: отключён"
            "error" -> "TT VPN: ошибка"
            else -> "TT VPN: состояние неизвестно или профиль не выбран"
        }
        for (id in ids) {
            val views = RemoteViews(context.packageName, R.layout.tt_widget_compact)
            views.setInt(R.id.tt_compact_root, "setBackgroundResource", background)
            views.setContentDescription(R.id.tt_compact_root, description)
            val action = Intent(context, WidgetToggleActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            views.setOnClickPendingIntent(R.id.tt_compact_root,
                PendingIntent.getActivity(context, id, action, flags))
            manager.updateAppWidget(id, views)
        }
    }
}

class TTCompactWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        CompactWidgetState.render(context, manager, ids)
    }
}

""", encoding="utf-8")
    manifest = source / "AndroidManifest.xml"
    xml = manifest.read_text(encoding="utf-8")
    if xml.count("</application>") != 1:
        raise SystemExit("Unexpected Android manifest")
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
        <activity android:name="{package}.WidgetToggleActivity" android:exported="false"
            android:theme="@android:style/Theme.NoDisplay" android:noHistory="true"/>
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
    <ImageView android:id="@+id/tt_widget_logo" android:layout_width="48dp"
        android:layout_height="48dp" android:src="@drawable/tt_launcher_art"
        android:scaleType="fitCenter" android:contentDescription="Открыть TT VPN"/>
    <TextView android:id="@+id/tt_widget_toggle" android:layout_width="0dp"
        android:layout_weight="1" android:layout_height="match_parent" android:minHeight="44dp"
        android:gravity="center" android:text="VPN&#10;Вкл / выкл" android:textColor="#FFFFFF"
        android:textSize="12sp" android:textStyle="bold"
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
        (res / f"drawable/tt_compact_{name}.xml").write_text(f"""<shape xmlns:android="http://schemas.android.com/apk/res/android" android:shape="rectangle">
    <solid android:color="#101114"/>
    <stroke android:width="3dp" android:color="{color}"/>
    <corners android:radius="18dp"/>
</shape>""", encoding="utf-8")
    (res / "layout/tt_widget_compact.xml").write_text("""<FrameLayout xmlns:android="http://schemas.android.com/apk/res/android"
    android:id="@+id/tt_compact_root" android:layout_width="match_parent"
    android:layout_height="match_parent" android:padding="5dp"
    android:background="@drawable/tt_compact_unknown">
    <ImageView android:layout_width="match_parent" android:layout_height="match_parent"
        android:src="@drawable/tt_launcher_art" android:scaleType="fitCenter"
        android:importantForAccessibility="no"/>
</FrameLayout>""", encoding="utf-8")
    (res / "xml/tt_widget_compact_info.xml").write_text("""<appwidget-provider xmlns:android="http://schemas.android.com/apk/res/android"
    android:minWidth="48dp" android:minHeight="48dp"
    android:targetCellWidth="1" android:targetCellHeight="1"
    android:initialLayout="@layout/tt_widget_compact" android:previewImage="@drawable/tt_launcher_art"
    android:updatePeriodMillis="0" android:resizeMode="none" android:widgetCategory="home_screen"/>
""", encoding="utf-8")
