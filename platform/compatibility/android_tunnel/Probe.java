package com.ttvpn.tunnelprobe;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.ConnectivityManager;
import android.net.InetAddresses;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.RouteInfo;
import android.os.SystemClock;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.nio.ByteBuffer;
import java.util.Arrays;

import static android.net.NetworkCapabilities.*;

/** Synthetic traffic generator. No configurable destinations, DNS or fallback sockets. */
public final class Probe extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
        String action = intent.getAction();
        PendingResult result = goAsync();
        new Thread(() -> {
            try {
                result.setResultData(measure(cm, action));
            } catch (IOException | RuntimeException error) {
                result.setResultData("ERROR_" + error.getClass().getSimpleName());
            } finally {
                result.finish();
            }
        }).start();
    }

    private static String transport(NetworkCapabilities caps) {
        if (caps == null) return "ABSENT";
        boolean wifi = caps.hasTransport(TRANSPORT_WIFI);
        boolean cell = caps.hasTransport(TRANSPORT_CELLULAR);
        if (wifi && cell) return "BOTH";
        if (wifi) return "WIFI";
        if (cell) return "CELL";
        if (caps.hasTransport(TRANSPORT_ETHERNET)) return "ETHERNET";
        return "OTHER";
    }

    private static String measure(ConnectivityManager cm, String action) throws IOException {
        // Check the emulator -> adb reverse -> host leg separately, before consent.
        // Never use this socket as a fallback for either routed measurement.
        if ("tt.CONTROL".equals(action)) {
            try (Socket local = new Socket()) {
                local.connect(new InetSocketAddress(InetAddresses.parseNumericAddress("127.0.0.1"), 38746), 3000);
                local.setSoTimeout(3000);
                local.getOutputStream().write(new byte[]{'T','T','-','L','O','C','A','L'});
                return local.getInputStream().read() == 'Y' ? "LOCAL" : "INVALID";
            }
        }
        if ("tt.DEFAULT".equals(action)) {
            Network active = cm.getActiveNetwork();
            NetworkCapabilities info = active == null ? null : cm.getNetworkCapabilities(active);
            return info != null && info.hasTransport(TRANSPORT_VPN) ? "VPN" : transport(info);
        }
        if ("tt.PATHS".equals(action)) {
            StringBuilder result = new StringBuilder("PATHS");
            for (Network network : cm.getAllNetworks()) {
                NetworkCapabilities c = cm.getNetworkCapabilities(network);
                if (c == null) continue;
                result.append('_').append(transport(c));
                if (c.hasTransport(TRANSPORT_VPN)) result.append("_VPN");
                if (c.hasCapability(NET_CAPABILITY_INTERNET)) result.append("_INTERNET");
                if (c.hasCapability(NET_CAPABILITY_VALIDATED)) result.append("_VALIDATED");
                if (!c.hasCapability(NET_CAPABILITY_NOT_SUSPENDED)) result.append("_SUSPENDED");
            }
            return result.toString();
        }
        Network vpn = null;
        NetworkCapabilities caps = null;
        for (Network network : cm.getAllNetworks()) {
            NetworkCapabilities info = cm.getNetworkCapabilities(network);
            if (info == null || !info.hasTransport(TRANSPORT_VPN)) continue;
            if (vpn != null) return "MULTIPLE";
            vpn = network;
            caps = info;
        }
        if (vpn == null) return "OFF";
        String status = transport(caps) + "_" + vpn.getNetworkHandle();
        if ("tt.STATE".equals(action)) return status;
        boolean pending = "tt.PENDING".equals(action);
        int family = pending || "tt.V4".equals(action) ? 4 : "tt.V6".equals(action) ? 6 : 0;
        if (family == 0) return "INVALID";
        InetAddress dest = InetAddresses.parseNumericAddress(family == 4 ? "192.0.2.77" : "2001:db8::77");
        LinkProperties link = cm.getLinkProperties(vpn);
        if (link == null) return "NO_LINK";
        boolean explicit = false;
        for (RouteInfo route : link.getRoutes()) {
            if (route.getType() != RouteInfo.RTN_UNICAST) continue;
            if (route.isDefaultRoute()) return "BROAD_ROUTE";
            if (route.matches(dest) && route.getDestination().getPrefixLength() == dest.getAddress().length * 8)
                explicit = true;
        }
        if (!explicit) return "NO_ROUTE";
        long sequence = SystemClock.elapsedRealtimeNanos();
        // Pin to this VPN handle. A missing or lost VPN cannot select another network.
        try (Socket socket = vpn.getSocketFactory().createSocket()) {
            try {
                socket.connect(new InetSocketAddress(dest, 3080), 6000);
            } catch (SocketTimeoutException e) {
                return "CONNECT_TIMEOUT";
            }
            socket.setSoTimeout(pending ? 28000 : 6000);
            byte[] request = ByteBuffer.allocate(17)
                .put(pending ? new byte[]{'T','T','-','L','A','T','E','-'}
                             : new byte[]{'T','T','-','P','A','T','H','-'})
                .put((byte)family).putLong(sequence).array();
            socket.getOutputStream().write(request);
            DataInputStream in = new DataInputStream(socket.getInputStream());
            byte[] answer = new byte[9];
            // Count read failures only after the request was sent. The host
            // separately requires a matching receipt from the chosen peer.
            try {
                in.readFully(answer);
                if (!Arrays.equals(answer, new byte[]{'T','T','-','R','E','P','L','Y','-'})
                        || in.readUnsignedByte() != family || in.readLong() != sequence) return "MISMATCH";
            } catch (SocketTimeoutException e) {
                return (pending ? "EXPIRED_" : "READ_TIMEOUT_") + status;
            } catch (EOFException | SocketException e) {
                return "CLOSED_" + status;
            }
        }
        return "OK_" + status;
    }
}
