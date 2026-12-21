"""Real Android VpnService lifecycle, only on the network-isolated CI emulator."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path
import re
import socket
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fixture import LABEL, PORT, PROBE, SECOND_LABEL, SECOND_PORT, profile, responder

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "qa"))
import android_smoke as phone
from backup_smoke import pick_download
from removal_smoke import exact_button
import widget_checks as widgets

DIALOG = "com.android.vpndialogs"
TEST_LABEL = "TT VPN Test " + phone.APP.removeprefix("com.ttvpn.platform.preview")
OTHER_LABEL = "TT Loopback Probe"


def isolated():
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("TT_TUNNEL_AVD") != "tt_smoke"
            or [name for _, name in socket.if_nameindex()] != ["lo"]
            or not re.fullmatch(r"com\.ttvpn\.platform\.preview[0-9]+", phone.APP)):
        raise RuntimeError("Requires a private network namespace on CI")


def modem_loopback():
    isolated()
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        info = socket.getaddrinfo(address, 0, family, socket.SOCK_STREAM, 0,
                                  socket.AI_ADDRCONFIG | socket.AI_NUMERICHOST)
        if not info or any(item[4][0] != address for item in info):
            raise RuntimeError("Virtual modem cannot resolve its own loopback")
    print("Emulated modem IPv4 and IPv6 loopback available, no uplink", flush=True)


def device():
    isolated()
    if (not re.fullmatch(r"emulator-[0-9]+", phone.adb("get-serialno"))
            or phone.adb("shell", "getprop", "ro.kernel.qemu") != "1"
            or phone.adb("shell", "getprop", "ro.build.version.sdk") != "35"
            or phone.adb("shell", "getprop", "ro.product.cpu.abi") != "x86_64"
            or phone.adb("emu", "avd", "name").splitlines()[:1] != ["tt_smoke"]):
        raise RuntimeError("Requires fresh Android 15 x86_64 emulator")


def consent_button(root, title, accept):
    if title not in (TEST_LABEL, OTHER_LABEL):
        return None
    nodes = [n for n in root.iter("node") if n.get("package") == DIALOG]
    if not any(re.search(r"(?<!\w)" + re.escape(title) + r"(?!\w)", n.get("text", ""))
               for n in nodes):
        return None
    button = "android:id/button1" if accept else "android:id/button2"
    answers = {"ok", "разрешить", "ок"} if accept else {"cancel", "отмена"}
    choices = [n for n in nodes if n.get("resource-id") == button
               and n.get("text", "").strip().lower() in answers
               and n.get("class") == "android.widget.Button"
               and n.get("enabled") == n.get("clickable") == "true"]
    return choices[0] if len(choices) == 1 else None


def consent(title, accept):
    device()
    seen = set()

    def select(root):
        for n in root.iter("node"):
            if n.get("package") == DIALOG:
                seen.add("dialog")
                if title in n.get("text", ""):
                    seen.add("label")
                if n.get("resource-id") in ("android:id/button1", "android:id/button2"):
                    seen.add(n.get("resource-id").split("/")[-1])
        return consent_button(root, title, accept)
    try:
        node = phone.wait_for(select, "system VPN dialog for the expected test application", timeout=24)
    except RuntimeError:
        print("Consent controls observed:", sorted(seen), flush=True)
        raise
    focus = [line for line in phone.adb("shell", "dumpsys", "window").splitlines()
             if line.lstrip().startswith("mCurrentFocus=")]
    if len(focus) != 1 or not re.search(
            r"\bu0 com\.android\.vpndialogs/(?:com\.android\.vpndialogs)?\.ConfirmDialog\}", focus[0]):
        raise RuntimeError("Wrong system dialog focus")
    x, y = phone.node_center(node)
    phone.adb("shell", "input", "tap", str(x), str(y))
    sleep(1)


def measure(action):
    out = phone.adb("shell", "am", "broadcast", "--include-stopped-packages",
                    "-a", "tt." + action, "-n", PROBE + "/.Probe")
    match = re.search(r'Broadcast completed: result=0, data="([A-Za-z0-9_]+)"', out)
    if not match:
        raise RuntimeError("Missing probe result")
    return match[1]


def wait_state(want, timeout=40, *, baseline=False):
    until = monotonic() + timeout
    while True:
        state = measure("DEFAULT" if baseline else "STATE")
        if (state == want if baseline or want == "OFF" else re.fullmatch(want + "_[0-9]+", state)):
            return state
        if monotonic() >= until:
            print("Android transports", measure("PATHS"), flush=True)
            raise RuntimeError("Expected " + want + ", observed " + state)
        sleep(1)


def radio_state():
    # Report only fixed simulator states. No numbers, account IDs or operator names.
    sim = phone.adb("shell", "getprop", "gsm.sim.state").split(",")[0]
    if not sim:
        sim = "UNSET"
    elif sim not in ("ABSENT", "LOADED", "READY", "NOT_READY", "UNKNOWN", "CARD_IO_ERROR",
                     "PIN_REQUIRED", "PUK_REQUIRED", "PERM_DISABLED", "NETWORK_LOCKED",
                     "CARD_RESTRICTED", "PRESENT"):
        sim = "UNAVAILABLE"
    features = phone.adb("shell", "pm", "list", "features").splitlines()
    services = phone.adb("shell", "service", "list")
    running = phone.adb("shell", "pidof", "com.android.phone", required=False)
    print("Emulated modem telephony", "feature:android.hardware.telephony" in features,
          "process", bool(running), "radio service", "android.hardware.radio." in services,
          "phone service", "phone: [com.android.internal.telephony.ITelephony]" in services,
          "baseband", bool(phone.adb("shell", "getprop", "gsm.version.baseband")), flush=True)
    registry = phone.adb("shell", "dumpsys", "telephony.registry")
    data = re.search(r"\bmDataConnectionState=(-?[0-9])\b", registry)
    service = re.search(r"\bmDataRegState=([0-3])\b", registry)
    print("Emulated SIM", sim, "registered", bool(service and service[1] == "0"),
          "data connected", bool(data and data[1] == "2"), flush=True)


def enable_mobile():
    for radio in ("voice", "data"):
        phone.adb("emu", "gsm", radio, "home")
    status = phone.adb("emu", "gsm", "status").lower()
    print("Emulated modem registered:", "home" in status, flush=True)
    phone.adb("shell", "settings", "put", "global", "mobile_data_always_on", "1")
    phone.adb("shell", "svc", "data", "enable")


def prepare_networks():
    # Do not reset the modem mid-boot. Give the default data subscription
    # time to initialize before a single recovery attempt on a missing path.
    phone.adb("shell", "svc", "wifi", "disable")
    mobile = False
    for attempt in range(2):
        if attempt:
            phone.adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
            sleep(3)
            phone.adb("shell", "cmd", "connectivity", "airplane-mode", "disable")
        enable_mobile()
        try:
            wait_state("CELL", timeout=45, baseline=True)
        except RuntimeError:
            if measure("DEFAULT") != "ABSENT":
                raise
            radio_state()
            continue
        print("Android baseline CELL", measure("PATHS"), flush=True)
        mobile = True
        break
    phone.adb("shell", "svc", "wifi", "enable")
    wait_state("WIFI", timeout=55, baseline=True)
    print("Android baseline WIFI", measure("PATHS"), flush=True)
    return mobile


def verify_path(want, peer, handle=None):
    state = wait_state(want)
    if handle is not None and state.split("_")[1] != handle:
        raise RuntimeError("The Android VPN network was recreated")
    for family in (4, 6):
        peer.phase = "no local accept"
        result = measure("V" + str(family))
        if result != "OK_" + state:
            raise RuntimeError(f"IPv{family} on {want}: {result}, peer: {peer.phase}")
        if peer.receipts.get(timeout=3) != family:
            raise RuntimeError("Unexpected local peer receipt")
        print(f"Android {want} IPv{family} round trip on the requested VPN network passed", flush=True)
    return state.split("_")[1]


def peer_outage(peer, alternate, handle):
    """Distinguish a live Android VPN from a reachable server."""
    state = "WIFI_" + handle
    pid = phone.adb("shell", "pidof", phone.APP)
    if not pid or not peer.receipts.empty() or not alternate.receipts.empty():
        raise RuntimeError("Expected an idle peer and a running preview")
    peer.disconnect.set()
    try:
        for family in (4, 6):
            outcome = measure("V" + str(family))
            if outcome not in ("CLOSED_" + state, "READ_TIMEOUT_" + state):
                raise RuntimeError(f"Unexpected IPv{family} outage result: {outcome}")
            if peer.receipts.get(timeout=3) != ("disconnect", family):
                raise RuntimeError("Peer did not close the expected stream")
            if measure("STATE") != state or not alternate.receipts.empty():
                raise RuntimeError("VPN or peer changed during outage")
            print(f"Android peer outage IPv{family}", outcome.removesuffix("_" + state),
                  "with the same VPN network", flush=True)
        home(LABEL)
    finally:
        peer.disconnect.clear()
    # No tap, reimport or service restart before testing the next two requests.
    verify_path("WIFI", peer, handle)
    home(LABEL)
    if (phone.adb("shell", "pidof", phone.APP) != pid or
            not peer.receipts.empty() or not alternate.receipts.empty()):
        raise RuntimeError("Unexpected restart or extra peer traffic during recovery")
    print("Android peer recovery passed on both families without changing process or profile", flush=True)


def selection(root, selected, status):
    # Flutter on Android 15 can merge the quick-choice heading into its
    # button. The selected card must still be a distinct preceding node.
    other = SECOND_LABEL if selected == LABEL else LABEL
    if phone.matching_node(root, status) is None or phone.matching_node(root, "Сменить сервер?") is not None:
        return None
    nodes = list(root.iter("node"))
    active = phone.matching_node(root, selected)
    heading = phone.matching_node(root, "БЫСТРЫЙ ВЫБОР")
    shortcut = phone.matching_node(root, other, clickable=True)
    if (active is not None and heading is not None and shortcut is not None and
            nodes.index(active) < nodes.index(heading) <= nodes.index(shortcut)):
        return shortcut
    return None


def home(selected, status="VPN подключён", timeout=22):
    seen = set()

    def check(root):
        for marker in (LABEL, SECOND_LABEL, "БЫСТРЫЙ ВЫБОР", "VPN отключён", "VPN подключён",
                       "Смена отменена", "Новый выбор не сохранён", "Ошибка подключения"):
            if phone.matching_node(root, marker) is not None:
                seen.add(marker)
        return selection(root, selected, status)
    try:
        return phone.wait_for(check, "selected profile and alternate shortcut", timeout=timeout)
    except RuntimeError:
        print("Switch markers", sorted(seen), flush=True)
        raise


def import_pair():
    phone.launch_preview()
    phone.wait_for(lambda root: phone.matching_node(root, "Первое подключение"),
                   "empty preview", recover_launcher_anr=True)
    name = "TT-Local.json"
    target = "/sdcard/Download/" + name
    if phone.adb("shell", "if test -e " + target + "; then echo present; fi"):
        raise RuntimeError("Not a clean test device")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(profile())
        phone.adb("push", str(path), target)
        try:
            if phone.adb("exec-out", "cat", target, raw=True) != profile():
                raise RuntimeError("Profile mismatch")
            phone.adb("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                      "-d", "file://" + target)
            phone.tap("Из файла")
            pick_download(name)
            phone.find_text("Импорт серверов")
            phone.find_text(LABEL)
            phone.find_text(SECOND_LABEL)
            phone.tap_node(phone.wait_for(lambda r: exact_button(r, "Добавить"), "two local profiles"))
        finally:
            phone.adb("shell", "rm", "-f", target)
    home(LABEL, "VPN отключён")
    print("Imported two fixed profiles with a single allowed application", flush=True)


def switch_button(root, action):
    if (phone.matching_node(root, "Сменить сервер?") is None or
            phone.matching_node(root, "VPN будет временно отключён") is None or
            action not in ("Отмена", "Переподключиться")):
        return None
    return exact_button(root, action)


def choose_alternate(action):
    phone.tap_node(home(LABEL))
    return phone.wait_for(lambda r: switch_button(r, action), "server switch warning")


def switch_profile(first, second, original):
    phone.tap_node(choose_alternate("Отмена"))
    home(LABEL)
    verify_path("WIFI", first, original)
    if not second.receipts.empty():
        raise RuntimeError("Cancel contacted the second peer")
    print("Switch cancellation kept the first peer and network", flush=True)

    confirm = choose_alternate("Переподключиться")
    # The old socket is tied to the original Android Network. Keep a real
    # request outstanding across the app's stop, save and start sequence.
    first.hold_next.set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        read = pool.submit(measure, "PENDING")
        try:
            if not first.waiting.wait(8) or read.done():
                raise RuntimeError("No outstanding request at the original peer")
            phone.tap_node(confirm)
            home(SECOND_LABEL, timeout=16)
        finally:
            first.release.set()
        outcome = read.result(timeout=32)
    receipt = first.receipts.get(timeout=3)
    if receipt not in ("late send attempted", "old stream closed"):
        raise RuntimeError("Unexpected delayed response at the first peer")
    if outcome not in ("CLOSED_WIFI_" + original, "EXPIRED_WIFI_" + original):
        raise RuntimeError("Unexpected old-network read: " + outcome)
    handle = verify_path("WIFI", second)
    if handle == original or not first.receipts.empty():
        raise RuntimeError("Switch did not isolate the new network")
    home(SECOND_LABEL)
    print("Switch confirmed, original read", outcome.split("_")[0], receipt,
          "and second peer verified over IPv4 and IPv6", flush=True)
    return handle


def connected():
    def check(root):
        for marker, reason in (("Ошибка подключения", "Android reported a VPN start failure"),
                               ("Запуск отменён", "Application cancelled the start"),
                               ("Разрешение VPN не предоставлено", "Permission was not granted"),
                               ("Операция не выполнена", "VPN action failed")):
            if phone.matching_node(root, marker) is not None:
                raise RuntimeError(reason)
        return phone.matching_node(root, "VPN подключён")
    phone.wait_for(check, "connected preview", timeout=28)


def revoked_status(root):
    # wait_for treats anything except None as a successful match, even False.
    if phone.matching_node(root, "VPN подключён") is not None:
        return None
    for label in ("VPN отключён", "Ошибка подключения"):
        node = phone.matching_node(root, label)
        if node is not None:
            return node
    return None


def widget_cycle(peer, previous):
    device()
    widgets.bind()
    handles = {previous}
    for index, name in enumerate(widgets.PROVIDERS):
        widgets.click(widgets.controls(widgets.ON)[index])
        wait_state("OFF")
        widgets.click(widgets.controls(widgets.OFF)[index])
        widgets.controls(widgets.ON)
        handle = verify_path("WIFI", peer)
        if handle in handles:
            raise RuntimeError("Widget restart reused a previous network")
        handles.add(handle)
        print("Widget stop, restart and dual-stack traffic verified", name, flush=True)
    phone.launch_preview()
    connected()


def run(peer, second):
    if measure("CONTROL") != "LOCAL" or peer.receipts.get(timeout=3) != "local":
        raise RuntimeError("Missing local reverse control")
    print("Android local reverse control passed before import", flush=True)
    mobile = prepare_networks()
    import_pair()
    wait_state("OFF")
    phone.tap("Подключиться")
    consent(TEST_LABEL, False)
    phone.find_text("VPN отключён")
    wait_state("OFF")
    print("Declined Android consent left the VPN off", flush=True)
    phone.tap("Подключиться")
    consent(TEST_LABEL, True)
    connected()
    handle = verify_path("WIFI", peer)
    pid = phone.adb("shell", "pidof", phone.APP)
    phone.adb("shell", "input", "keyevent", "KEYCODE_HOME")
    phone.adb("shell", "svc", "wifi", "disable")
    if mobile:
        verify_path("CELL", peer, handle)
    elif wait_state("OTHER") != "OTHER_" + handle:
        raise RuntimeError("VPN disappeared during loss of connectivity")
    phone.adb("shell", "svc", "wifi", "enable")
    verify_path("WIFI", peer, handle)
    phone.launch_preview()
    connected()
    if not pid or phone.adb("shell", "pidof", phone.APP) != pid:
        raise RuntimeError("Preview restarted in background")
    event = "handoff" if mobile else "Wi-Fi loss and return"
    print("Android background", event, "preserved VPN handle and process", flush=True)
    peer_outage(peer, second, handle)
    phone.tap("Отключиться")
    phone.find_text("VPN отключён")
    wait_state("OFF")
    phone.tap("Подключиться")
    connected()
    restarted = verify_path("WIFI", peer)
    if restarted == handle:
        raise RuntimeError("Unexpected reuse of stopped network")
    print("Manual stop removed the VPN, restart created a new working network", flush=True)
    switched = switch_profile(peer, second, restarted)
    widget_cycle(second, switched)
    # Request a change of VPN owner through the system dialog, never via appops.
    phone.adb("shell", "am", "start", "-n", PROBE + "/.Takeover")
    consent(OTHER_LABEL, True)
    wait_state("OFF")
    phone.launch_preview()
    phone.wait_for(revoked_status, "revoked status")
    phone.find_text(SECOND_LABEL)
    widgets.show()
    widgets.controls(widgets.OFF, widgets.ERROR)
    print("Widget pair reported revocation with VPN off", flush=True)
    sleep(5)
    wait_state("OFF", timeout=0)
    phone.adb("shell", "am", "force-stop", phone.APP)
    phone.launch_preview()
    home(SECOND_LABEL, "VPN отключён")
    wait_state("OFF", timeout=0)
    if not peer.receipts.empty() or not second.receipts.empty():
        raise RuntimeError("Unexpected extra traffic at the local peer")
    print("Android revoked VPN ownership, no restart observed and second selection survived cold start", flush=True)
    if not mobile:
        raise RuntimeError("Emulator cellular baseline unavailable, handoff not tested")


def main(companion, helper):
    device()
    for package in (phone.APP, PROBE):
        if phone.adb("shell", "pm", "path", package, required=False):
            raise RuntimeError("Expected uninstalled fixture")
    phone.adb("shell", "settings", "put", "global", "captive_portal_mode", "0")
    if "Success" not in phone.adb("install", "-t", helper):
        raise RuntimeError("Probe installation failed")
    phone.install_preview(companion, "x86_64")
    with responder(control=True) as peer, responder() as second, ExitStack() as cleanup:
        for port, server in ((PORT, peer), (SECOND_PORT, second)):
            reverse = f"tcp:{port}"
            phone.adb("reverse", "--no-rebind", reverse, f"tcp:{server.server_address[1]}")
            cleanup.callback(phone.adb, "reverse", "--remove", reverse, required=False)
        try:
            run(peer, second)
        finally:
            phone.adb("shell", "am", "force-stop", phone.APP, required=False)


if __name__ == "__main__":
    main(*sys.argv[1:])
