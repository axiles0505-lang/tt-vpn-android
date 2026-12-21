import io
import json
import os
from pathlib import Path
import socket
import unittest
from unittest.mock import call, patch
from xml.etree import ElementTree as ET

import exercise as ui
import fixture as f
import widget_checks as widgets


class Fragments(io.BytesIO):
    def recv(self, size):
        return self.read(min(2, size))


def query(family):
    dest = (b"\x01\xc0\x00\x02\x4d" if family == 4 else
            b"\x03\x20\x01\x0d\xb8" + bytes(11) + b"\x77")
    return (b"\x00" + f.IDENTITY.bytes + b"\x00\x01\x0c\x08" + dest +
            b"TT-PATH-" + bytes([family]) + b"12345678")


class TunnelFixture(unittest.TestCase):
    def test_only_one_application_two_host_routes_and_loopback(self):
        items = json.loads(f.profile())["items"]
        self.assertEqual([x["label"] for x in items], [f.LABEL, f.SECOND_LABEL])
        cfg = json.loads(items[0]["config"])
        second = json.loads(items[1]["config"])
        self.assertEqual(second["outbounds"][0]["server_port"], f.SECOND_PORT)
        self.assertNotEqual(f.PORT, f.SECOND_PORT)
        second["outbounds"][0]["server_port"] = f.PORT
        self.assertEqual(cfg, second)
        self.assertEqual(cfg["inbounds"][0]["include_package"], [f.PROBE])
        self.assertEqual(cfg["inbounds"][0]["route_address"], ["192.0.2.77/32", "2001:db8::77/128"])
        self.assertEqual(len(cfg["outbounds"]), 1)
        self.assertEqual(cfg["outbounds"][0]["server"], "127.0.0.1")
        self.assertEqual(cfg["outbounds"][0]["server_port"], f.PORT)
        self.assertEqual([x["server"] for x in cfg["dns"]["servers"]], ["127.0.0.1"])
        manifest = ET.parse(Path(__file__).with_name("AndroidManifest.xml"))
        self.assertEqual(manifest.getroot().get("package"), f.PROBE)
        self.assertIsNone(manifest.find(".//service"))
        self.assertEqual(manifest.find("application").get(
            "{http://schemas.android.com/apk/res/android}testOnly"), "true")

    def test_fragmented_frames_and_wrong_headers(self):
        for family in (4, 6):
            data = query(family)
            self.assertEqual(f.receive(Fragments(data)), (family, b"12345678"))
            for length in range(len(data)):
                with self.assertRaises(ValueError):
                    f.receive(Fragments(data[:length]))
            for index in range(len(data) - 8):
                altered = bytearray(data)
                altered[index] ^= 1
                with self.assertRaises(ValueError):
                    f.receive(Fragments(altered))

    def test_local_reply_and_rejection(self):
        with f.responder(control=True) as peer:
            port = peer.server_address[1]
            receipts = peer.receipts
            with socket.create_connection(peer.server_address, timeout=3) as sock:
                sock.sendall(b"TT-LOCAL")
                self.assertEqual(sock.recv(1), b"Y")
                self.assertEqual(receipts.get(timeout=2), "local")
            for family in (4, 6):
                with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                    sock.sendall(query(family))
                    self.assertEqual(f.read_exact(sock, 20),
                                     b"\0\0TT-REPLY-" + bytes([family]) + b"12345678")
                    self.assertEqual(receipts.get(timeout=2), family)
            with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
                sock.sendall(b"x" * 21)
                self.assertEqual(sock.recv(1), b"")
                self.assertEqual(receipts.get(timeout=2), 0)

    def test_outage_and_recovery_use_real_loopback_streams_and_the_same_handle(self):
        with f.responder() as peer, f.responder() as alternate, \
                patch.object(ui.phone, "adb", return_value="42"), patch.object(ui, "home") as home, \
                patch("builtins.print"):
            requests = []

            def probe(action):
                if action == "STATE":
                    return "WIFI_1"
                family = {"V4": 4, "V6": 6}[action]
                requests.append((family, peer.disconnect.is_set()))
                with socket.create_connection(peer.server_address, timeout=3) as sock:
                    sock.sendall(query(family))
                    if peer.disconnect.is_set():
                        self.assertEqual(sock.recv(1), b"")
                        return "CLOSED_WIFI_1"
                    self.assertEqual(f.read_exact(sock, 20),
                                     b"\0\0TT-REPLY-" + bytes([family]) + b"12345678")
                    return "OK_WIFI_1"

            with patch.object(ui, "measure", side_effect=probe):
                ui.peer_outage(peer, alternate, "1")
            self.assertEqual(requests, [(4, True), (6, True), (4, False), (6, False)])
            self.assertEqual(home.call_args_list, [call(f.LABEL), call(f.LABEL)])
            self.assertFalse(peer.disconnect.is_set())
            self.assertTrue(peer.receipts.empty() and alternate.receipts.empty())

    def test_bad_frame_during_outage_does_not_count_as_a_lost_reply(self):
        with f.responder() as peer:
            peer.disconnect.set()
            with socket.create_connection(peer.server_address, timeout=3) as sock:
                sock.sendall(query(4)[:-1])
                sock.shutdown(socket.SHUT_WR)
                self.assertEqual(sock.recv(1), b"")
                self.assertEqual(peer.receipts.get(timeout=2), 0)

    def test_outage_rejects_success_connect_failure_wrong_peer_or_network_and_restarts(self):
        for problem in ("success", "connect", "wrong_network", "wrong_family", "alternate",
                        "lost", "restart", "recovery_failed", None):
            with self.subTest(problem=problem), patch.object(ui, "home"), patch("builtins.print"), \
                    patch.object(ui.phone, "adb", side_effect=["42", "43" if problem == "restart" else "42"]), \
                    patch.object(ui, "verify_path") as verify:
                peer, alternate = unittest.mock.Mock(), unittest.mock.Mock()
                peer.receipts.empty.return_value = True
                alternate.receipts.empty.side_effect = [True, problem != "alternate", True, True]
                peer.receipts.get.side_effect = [("disconnect", 6 if problem == "wrong_family" else 4),
                                                  ("disconnect", 6)]
                outcome = {"success": "OK_WIFI_1", "connect": "CONNECT_TIMEOUT",
                           "wrong_network": "CLOSED_WIFI_2"}.get(problem, "READ_TIMEOUT_WIFI_1")
                if problem == "recovery_failed":
                    verify.side_effect = RuntimeError("no response after recovery")
                with patch.object(ui, "measure", side_effect=[outcome, "OFF" if problem == "lost" else
                                                              "WIFI_1", "CLOSED_WIFI_1", "WIFI_1"]):
                    if problem is None:
                        ui.peer_outage(peer, alternate, "1")
                        verify.assert_called_once_with("WIFI", peer, "1")
                    else:
                        with self.assertRaises(RuntimeError):
                            ui.peer_outage(peer, alternate, "1")
                peer.disconnect.clear.assert_called_once_with()

    def test_pending_request_cannot_be_a_regular_probe_or_receive_an_early_reply(self):
        frame = query(4).replace(b"TT-PATH-", b"TT-LATE-")
        with self.assertRaises(ValueError):
            f.receive(Fragments(frame))
        with self.assertRaises(ValueError):
            f.receive(Fragments(query(4)), delayed=True)
        with f.responder() as first, f.responder() as second:
            first.hold_next.set()
            with socket.create_connection(first.server_address, timeout=3) as old:
                old.sendall(frame)
                self.assertTrue(first.waiting.wait(2))
                with socket.create_connection(second.server_address, timeout=3) as new:
                    new.sendall(query(6))
                    self.assertEqual(f.read_exact(new, 20), b"\0\0TT-REPLY-\x0612345678")
                    self.assertEqual(second.receipts.get(timeout=2), 6)
                self.assertTrue(first.receipts.empty())
                old.settimeout(0.1)
                with self.assertRaises(socket.timeout):
                    old.recv(1)
                old.settimeout(3)
                first.release.set()
                self.assertEqual(f.read_exact(old, 20), b"\0\0TT-REPLY-\x0412345678")
                self.assertEqual(first.receipts.get(timeout=2), "late send attempted")

    def test_switch_requires_the_alternate_shortcut_and_warning(self):
        root = ET.Element("hierarchy")
        props = {"package": ui.phone.APP, "clickable": "true", "enabled": "true"}
        ET.SubElement(root, "node", package=ui.phone.APP, text="VPN подключён")
        ET.SubElement(root, "node", props, text=f.LABEL)
        ET.SubElement(root, "node", package=ui.phone.APP, text="БЫСТРЫЙ ВЫБОР")
        shortcut = ET.SubElement(root, "node", props, text=f.SECOND_LABEL + "\nVLESS")
        self.assertIs(ui.selection(root, f.LABEL, "VPN подключён"), shortcut)
        self.assertIsNone(ui.selection(root, f.SECOND_LABEL, "VPN подключён"))
        self.assertIsNone(ui.selection(root, f.LABEL, "VPN отключён"))
        button = ET.SubElement(root, "node", props, text="Переподключиться")
        ET.SubElement(root, "node", package=ui.phone.APP, text="Сменить сервер?")
        self.assertIsNone(ui.selection(root, f.LABEL, "VPN подключён"))
        self.assertIsNone(ui.switch_button(root, "Переподключиться"))
        ET.SubElement(root, "node", package=ui.phone.APP, text="VPN будет временно отключён.")
        self.assertIs(ui.switch_button(root, "Переподключиться"), button)
        self.assertIsNone(ui.switch_button(root, f.LABEL))

    def test_android_15_merges_heading_with_alternate_but_not_selected_card(self):
        root = ET.Element("hierarchy")
        props = {"package": ui.phone.APP, "clickable": "true", "enabled": "true"}
        ET.SubElement(root, "node", package=ui.phone.APP, text="VPN ПОДКЛЮЧЁН")
        card = ET.SubElement(root, "node", props)
        shortcut = ET.SubElement(root, "node", props)
        for selected, other in ((f.LABEL, f.SECOND_LABEL), (f.SECOND_LABEL, f.LABEL)):
            card.set("content-desc", "СЕРВЕР\n" + selected + "\nVLESS")
            shortcut.set("content-desc", "БЫСТРЫЙ ВЫБОР\n" + other)
            self.assertIs(ui.selection(root, selected, "VPN подключён"), shortcut)
            self.assertIsNone(ui.selection(root, other, "VPN подключён"))
            card.set("content-desc", "")
            shortcut.set("content-desc", selected + "\nБЫСТРЫЙ ВЫБОР\n" + other)
            self.assertIsNone(ui.selection(root, selected, "VPN подключён"))

    def test_mobile_recovery_only_before_consent_and_only_for_an_absent_network(self):
        for missing in (False, True):
            with patch.object(ui, "wait_state", side_effect=[RuntimeError(), "CELL", "WIFI"]
                              if missing else ["CELL", "WIFI"]) as wait, \
                    patch.object(ui, "measure", return_value="ABSENT"), patch.object(ui, "radio_state"), \
                    patch.object(ui.phone, "adb") as adb, patch.object(ui, "sleep"), patch("builtins.print"):
                self.assertTrue(ui.prepare_networks())
                self.assertEqual(wait.call_count, 3 if missing else 2)
                self.assertEqual(call("shell", "cmd", "connectivity", "airplane-mode", "enable")
                                 in adb.call_args_list, missing)
        with patch.object(ui, "wait_state", side_effect=RuntimeError), patch("builtins.print"), \
                patch.object(ui, "measure", return_value="VPN"), patch.object(ui.phone, "adb"):
            with self.assertRaises(RuntimeError):
                ui.prepare_networks()

    def test_switch_rejects_late_success_wrong_network_and_reuse(self):
        for read, handle, passed in (("OK_WIFI_1", "2", False), ("CLOSED_WIFI_9", "2", False),
                                     ("CLOSED_WIFI_1", "1", False), ("CLOSED_WIFI_1", "2", True)):
            with self.subTest(read=read, handle=handle), patch.object(ui, "choose_alternate"), \
                    patch.object(ui, "phone"), patch.object(ui, "home") as home, \
                    patch.object(ui, "verify_path", side_effect=["1", handle]) as verify, \
                    patch("builtins.print"), f.responder() as first, f.responder() as second:
                def pending(action):
                    self.assertEqual(action, "PENDING")
                    self.assertTrue(first.hold_next.is_set())
                    first.waiting.set()
                    self.assertTrue(first.release.wait(2))
                    home.assert_called_with(f.SECOND_LABEL, timeout=16)
                    first.receipts.put("old stream closed")
                    return read
                with patch.object(ui, "measure", side_effect=pending):
                    if passed:
                        self.assertEqual(ui.switch_profile(first, second, "1"), "2")
                        self.assertEqual(verify.call_args_list, [call("WIFI", first, "1"),
                                                               call("WIFI", second)])
                    else:
                        with self.assertRaises(RuntimeError):
                            ui.switch_profile(first, second, "1")

    def test_control_cannot_replace_a_routed_response(self):
        with f.responder() as peer:
            with socket.create_connection(peer.server_address, timeout=3) as sock:
                sock.sendall(b"TT-LOCAL")
                sock.shutdown(socket.SHUT_WR)
                self.assertEqual(sock.recv(1), b"")
                self.assertEqual(peer.receipts.get(timeout=2), 0)

    def test_refuse_nonisolated_host_and_real_device(self):
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "TT_TUNNEL_AVD": "tt_smoke"}), \
                patch.object(ui.phone, "adb") as adb:
            with patch.object(socket, "if_nameindex", return_value=[(1, "lo"), (2, "eth0")]):
                with self.assertRaises(RuntimeError):
                    ui.device()
                adb.assert_not_called()
            with patch.object(socket, "if_nameindex", return_value=[(1, "lo")]):
                adb.return_value = "physical"
                with self.assertRaises(RuntimeError):
                    ui.device()
                adb.assert_called_once_with("get-serialno")

    def test_modem_requires_both_literal_loopbacks_in_a_private_namespace(self):
        with patch.object(ui, "isolated", side_effect=RuntimeError), patch.object(socket, "getaddrinfo") as get:
            with self.assertRaises(RuntimeError):
                ui.modem_loopback()
            get.assert_not_called()
        def result(address):
            return [(None, None, None, None, (address, 0))]
        for ipv6 in ([], result("2001:db8::1"), result("::1")):
            with patch.object(ui, "isolated"), patch("builtins.print"), \
                    patch.object(socket, "getaddrinfo", side_effect=[result("127.0.0.1"), ipv6]) as get:
                if ipv6 == result("::1"):
                    ui.modem_loopback()
                else:
                    with self.assertRaises(RuntimeError):
                        ui.modem_loopback()
                self.assertEqual([c.args[0] for c in get.call_args_list], ["127.0.0.1", "::1"])
                for c in get.call_args_list:
                    self.assertEqual(c.args[-1], socket.AI_ADDRCONFIG | socket.AI_NUMERICHOST)

    def test_only_expected_system_prompt(self):
        root = ET.Element("hierarchy")
        label = ET.SubElement(root, "node", package=ui.DIALOG, text=ui.TEST_LABEL + " wants permission")
        props = {"package": ui.DIALOG, "resource-id": "android:id/button1",
                 "class": "android.widget.Button", "text": "OK", "enabled": "true", "clickable": "true"}
        btn = ET.SubElement(root, "node", props)
        self.assertIs(ui.consent_button(root, ui.TEST_LABEL, True), btn)
        self.assertIsNone(ui.consent_button(root, ui.TEST_LABEL, False))
        self.assertIsNone(ui.consent_button(root, ui.OTHER_LABEL, True))
        label.set("text", ui.TEST_LABEL + "1")
        self.assertIsNone(ui.consent_button(root, ui.TEST_LABEL, True))
        label.set("text", ui.TEST_LABEL)
        for key, wrong in (("text", "Allow all"), ("enabled", "false"), ("package", ui.phone.APP),
                           ("clickable", "false"), ("resource-id", "android:id/button2")):
            btn.set(key, wrong)
            self.assertIsNone(ui.consent_button(root, ui.TEST_LABEL, True))
            btn.set(key, props[key])
        ET.SubElement(root, "node", props)
        self.assertIsNone(ui.consent_button(root, ui.TEST_LABEL, True))

    def test_lost_tunnel_does_not_send_probe(self):
        with patch.object(ui, "measure", return_value="OFF") as measure, patch("builtins.print"), \
                patch.object(ui, "monotonic", side_effect=[0, 60]):
            with self.assertRaisesRegex(RuntimeError, "observed OFF"):
                ui.verify_path("WIFI", None)
            self.assertEqual(measure.call_args_list, [call("STATE"), call("PATHS")])

    def test_recreated_or_wrong_underlay_cannot_pass_handoff(self):
        with patch.object(ui, "measure", return_value="CELL_2") as measure:
            with self.assertRaisesRegex(RuntimeError, "recreated"):
                ui.verify_path("CELL", None, "1")
            measure.assert_called_once_with("STATE")
        with patch.object(ui, "measure", return_value="WIFI_1"), patch("builtins.print"):
            with self.assertRaisesRegex(RuntimeError, "Expected CELL"):
                ui.wait_state("CELL", timeout=0)

    def test_baseline_requires_an_independent_non_vpn_default(self):
        for observed in ("WIFI", "ABSENT", "VPN", "CELL_1", "BOTH"):
            with patch.object(ui, "measure", return_value=observed), patch("builtins.print"):
                with self.assertRaisesRegex(RuntimeError, "Expected CELL"):
                    ui.wait_state("CELL", timeout=0, baseline=True)
        with patch.object(ui, "measure", return_value="CELL") as measure:
            self.assertEqual(ui.wait_state("CELL", timeout=0, baseline=True), "CELL")
            measure.assert_called_once_with("DEFAULT")

    def test_revocation_requires_a_visible_terminal_state_in_the_preview(self):
        root = ET.Element("hierarchy")
        self.assertIsNone(ui.revoked_status(root))
        node = ET.SubElement(root, "node", package=f.PROBE, text="VPN отключён")
        self.assertIsNone(ui.revoked_status(root))
        node.set("package", ui.phone.APP)
        for label in ("VPN отключён", "Ошибка подключения"):
            node.set("text", label)
            self.assertIs(ui.revoked_status(root), node)
        ET.SubElement(root, "node", {"package": ui.phone.APP, "content-desc": "VPN подключён"})
        self.assertIsNone(ui.revoked_status(root))

    def test_radio_diagnostics_do_not_echo_arbitrary_properties(self):
        with patch.object(ui.phone, "adb", return_value="SYNTHETIC-private-value"), \
                patch("builtins.print") as output:
            ui.radio_state()
            self.assertNotIn("SYNTHETIC", str(output.call_args_list))

    def test_widget_access_must_be_single_use_for_the_ephemeral_host(self):
        root = ET.Element("hierarchy")
        ET.SubElement(root, "node", package=widgets.SETTINGS, text="Create widget and allow access?")
        box = ET.SubElement(root, "node", {"package": widgets.SETTINGS, "class": "android.widget.CheckBox",
                            "checked": "false", "text": "Always allow TT Loopback Probe to create widgets"})
        btn = ET.SubElement(root, "node", {"package": widgets.SETTINGS, "class": "android.widget.Button",
                            "resource-id": "android:id/button1", "text": "CREATE",
                            "clickable": "true", "enabled": "true"})
        self.assertIs(widgets.create_button(root), btn)
        for node, attr, wrong in ((box, "checked", "true"), (box, "text", "Different host"),
                                  (btn, "package", f.PROBE), (btn, "text", "Always"),
                                  (btn, "enabled", "false")):
            old = node.get(attr)
            node.set(attr, wrong)
            self.assertIsNone(widgets.create_button(root))
            node.set(attr, old)
        root.remove(box)
        self.assertIsNone(widgets.create_button(root))

    def test_both_remote_views_need_distinct_agreeing_actions(self):
        root = ET.Element("hierarchy")
        buttons = []
        for name in widgets.PROVIDERS:
            self.assertIsNone(widgets.pair(root, [widgets.ON]))
            slot = ET.SubElement(root, "node", {"package": f.PROBE, "content-desc": name})
            buttons.append(ET.SubElement(slot, "node", {"package": ui.phone.APP,
                           "content-desc": widgets.ON, "clickable": "true", "enabled": "true"}))
        self.assertEqual(widgets.pair(root, [widgets.ON]), buttons)
        for attr, wrong in (("package", "other"), ("enabled", "false"), ("content-desc", widgets.OFF)):
            old = buttons[0].get(attr)
            buttons[0].set(attr, wrong)
            self.assertIsNone(widgets.pair(root, [widgets.ON, widgets.OFF]))
            buttons[0].set(attr, old)
        ET.SubElement(slot, "node", dict(buttons[-1].attrib))
        self.assertIsNone(widgets.pair(root, [widgets.ON]))

    def test_widget_cycle_requires_two_fresh_networks(self):
        with patch.object(ui, "device"), patch.object(ui, "widgets") as host, \
                patch.object(ui, "verify_path", side_effect=["2", "2"]), \
                patch.object(ui, "wait_state") as state, patch("builtins.print"):
            host.PROVIDERS = widgets.PROVIDERS
            with self.assertRaisesRegex(RuntimeError, "reused"):
                ui.widget_cycle(None, "1")
            self.assertEqual(state.call_args_list, [call("OFF"), call("OFF")])
            self.assertEqual(host.click.call_count, 4)

    def test_mobile_missing_before_vpn_still_checks_lifecycle_and_fails(self):
        state = "OTHER_1"
        with patch.object(ui, "prepare_networks", return_value=False), \
                patch.object(ui, "measure", return_value="LOCAL"), \
                patch.object(ui, "import_pair"), patch.object(ui, "connected"), \
                patch.object(ui, "switch_profile"), patch.object(ui, "home"), patch.object(ui, "peer_outage"), \
                patch.object(ui, "consent"), patch.object(ui, "sleep"), \
                patch.object(ui, "phone") as phone, patch("builtins.print"), \
                patch.object(ui, "widget_cycle"), patch.object(ui, "widgets"), \
                patch.object(ui, "wait_state", return_value=state), \
                patch.object(ui, "verify_path", side_effect=["1", "1", "2"]) as verify:
            peer = unittest.mock.Mock()
            peer.receipts.get.return_value = "local"
            peer.receipts.empty.return_value = True
            with self.assertRaisesRegex(RuntimeError, "cellular baseline unavailable"):
                ui.run(peer, unittest.mock.Mock())
            self.assertEqual(verify.call_args_list, [call("WIFI", peer), call("WIFI", peer, "1"),
                                                     call("WIFI", peer)])
            phone.adb.assert_any_call("shell", "am", "force-stop", phone.APP)


if __name__ == "__main__":
    unittest.main()
