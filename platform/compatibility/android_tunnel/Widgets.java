package com.ttvpn.tunnelprobe;

import android.app.Activity;
import android.appwidget.AppWidgetHost;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProviderInfo;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.LinearLayout;

/** Disposable launcher surface. Android binds one provider per system prompt.
 *  Only the provider's RemoteViews supply actions and connection status. */
public final class Widgets extends Activity {
    private static final String[] CLASSES = {"TTWidget", "TTCompactWidget"};
    private final int[] ids = new int[CLASSES.length];
    private AppWidgetHost host;
    private AppWidgetManager manager;
    private String preview;
    private LinearLayout surface;
    private int index;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        preview = getIntent().getStringExtra("preview");
        if (state != null || preview == null || !preview.matches("com\\.ttvpn\\.platform\\.preview[0-9]+")) {
            finish();
            return;
        }
        host = new AppWidgetHost(this, 1);
        manager = AppWidgetManager.getInstance(this);
        surface = new LinearLayout(this);
        surface.setPadding(0, dp(80), 0, 0);
        surface.setOrientation(LinearLayout.VERTICAL);
        setContentView(surface);
        requestWidget();
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    private ComponentName provider() {
        return new ComponentName(preview, "com.ttvpn.tt_vpn." + CLASSES[index]);
    }

    private void requestWidget() {
        ids[index] = host.allocateAppWidgetId();
        Intent request = new Intent(AppWidgetManager.ACTION_APPWIDGET_BIND)
            .setPackage("com.android.settings")
            .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, ids[index])
            .putExtra(AppWidgetManager.EXTRA_APPWIDGET_PROVIDER, provider());
        startActivityForResult(request, 10 + index);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (index >= ids.length || request != 10 + index || result != RESULT_OK || data == null
                || data.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, -1) != ids[index]) {
            finish();
            return;
        }
        AppWidgetProviderInfo info = manager.getAppWidgetInfo(ids[index]);
        if (info == null || !provider().equals(info.provider)) {
            finish();
            return;
        }
        FrameLayout slot = new FrameLayout(this);
        slot.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
        slot.setContentDescription(CLASSES[index]);
        slot.addView(host.createView(this, ids[index], info));
        surface.addView(slot, dp(index == 0 ? 176 : 88), dp(88));
        if (++index < ids.length) requestWidget();
    }

    @Override protected void onStart() {
        super.onStart();
        if (host != null) host.startListening();
    }

    @Override protected void onStop() {
        if (host != null) host.stopListening();
        super.onStop();
    }

    @Override protected void onDestroy() {
        if (host != null) host.deleteHost();
        super.onDestroy();
    }
}
