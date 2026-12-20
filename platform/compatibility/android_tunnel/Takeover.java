package com.ttvpn.tunnelprobe;

import android.app.Activity;
import android.content.Intent;
import android.net.VpnService;
import android.os.Bundle;

/** Ask the OS to transfer VPN consent. This fixture has no VPN service. */
public final class Takeover extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (state != null) return;
        Intent prompt = VpnService.prepare(this);
        if (prompt == null) finish();
        else startActivityForResult(prompt, 1);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        finish();
    }
}
