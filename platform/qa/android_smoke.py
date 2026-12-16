"""Smoke test only the app's own controls on a fresh CI emulator.

Never connect to a real VPN or open the Android permission dialog. Retain
only demo screenshots and a short launch error classification. Never upload logcat.
"""
import os
import re
import subprocess
from pathlib import Path
from time import monotonic, sleep
from shlex import quote
from xml.etree import ElementTree

APP = "com.ttvpn.platform.preview"
OUT = Path("smoke-results")


def adb(*args, raw=False, required=True):
    data = subprocess.run(["adb", *args], check=required, stdout=subprocess.PIPE,
                          timeout=40).stdout
    return data if raw else data.decode("utf-8").strip()


def snapshot(name):
    data = adb("exec-out", "screencap", "-p", raw=True)
    if not data.startswith(b"\x89PNG"):
        raise ValueError("Invalid screenshot")
    (OUT / f"{name}.png").write_bytes(data)


def matching_node(root, expected, clickable=False):
    for node in root.iter("node"):
        if node.get("package") != APP:
            continue
        if clickable and (node.get("clickable") != "true" or node.get("enabled") != "true"):
            continue
        content = node.get("text", "") + " " + node.get("content-desc", "")
        if expected.casefold() in content.casefold():
            return node
    return None


def find_text(expected, timeout=45, clickable=False):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            adb("shell", "uiautomator", "dump", "/sdcard/tt-smoke.xml")
            root = ElementTree.fromstring(adb("exec-out", "cat", "/sdcard/tt-smoke.xml", raw=True))
        except (ElementTree.ParseError, subprocess.SubprocessError):
            sleep(1)
            continue
        match = matching_node(root, expected, clickable)
        if match is not None:
            return match
        if not adb("shell", "pidof", APP, required=False):
            raise RuntimeError("The preview process exited")
        sleep(1)
    raise RuntimeError(f"Missing visible application control: {expected}")


def tap(text):
    node = find_text(text, clickable=True)
    left, top, right, bottom = map(int, re.findall(r"\d+", node.get("bounds", "")))
    adb("shell", "input", "tap", str((left + right) // 2), str((top + bottom) // 2))
    sleep(1)


def check_launch_status(response):
    if not re.search(r"^Status:\s+ok\s*$", response, re.MULTILINE):
        raise RuntimeError("Launcher did not start: " + response[:440])


def launch_preview():
    action = ["-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER"]
    resolved = adb("shell", "cmd", "package", "resolve-activity", "--brief", *action, "-p", APP)
    component = resolved.splitlines()[-1]
    if component != APP + "/com.ttvpn.tt_vpn.MainActivity":
        raise RuntimeError("Unexpected preview launcher")
    result = adb("shell", "am", "start", "-W", *action, "-n", component)
    check_launch_status(result)
    sleep(4)


def check_persistence():
    # .invalid fixture. No HTTPS subscription, no consent or power-button taps.
    tap("Ввести вручную")
    find_text("Добавить сервер")
    field = find_text("Hysteria 2")
    if field.get("class") != "android.widget.EditText":
        raise RuntimeError("Missing import field")
    bounds = list(map(int, re.findall(r"\d+", field.get("bounds", ""))))
    x1, y1, x2, y2 = bounds
    adb("shell", "input", "tap", str((x1 + x2)//2), str((y1 + y2)//2))
    sleep(1)
    adb("shell", "input", "text", quote("hy2://synthetic@demo.invalid:443#TTDemo"))
    tap("Далее")
    find_text("Импорт серверов")
    find_text("TTDemo")
    tap("Добавить")
    find_text("Все серверы · 1")
    find_text("VPN отключён")
    adb("shell", "am", "force-stop", APP)
    launch_preview()
    find_text("Все серверы · 1")
    find_text("TTDemo")
    find_text("VPN отключён")
    snapshot("restored")
    print("Synthetic profile survived process restart with VPN off")


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or adb("shell", "getprop", "ro.kernel.qemu") != "1":
        raise RuntimeError("Only use an isolated emulator")
    OUT.mkdir(exist_ok=False)
    abis = adb("shell", "getprop", "ro.product.cpu.abilist")
    print("Emulator ABIs:", abis)
    if "arm64-v8a" not in abis:
        raise RuntimeError("ARM64 translation unavailable")
    path, = list(Path("package").rglob("app-release.apk"))
    if "Success" not in adb("install", str(path)):
        raise RuntimeError("Install failed")
    details = adb("shell", "dumpsys", "package", APP)
    for required in ("TTCompactWidget", "TTWidget", "versionName="):
        if required not in details:
            raise RuntimeError(f"Missing manifest component {required}")
    launch_preview()
    find_text("Первое подключение")
    find_text("VPN отключён")
    snapshot("home")
    tap("Подписки")
    find_text("подписки · 0")
    snapshot("subscriptions")
    tap("Настройки")
    find_text("Резервная копия")
    snapshot("settings")
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    find_text("Первое подключение")
    print("Fresh install, widget manifest, idle VPN, tabs and Back passed")
    check_persistence()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if os.environ.get("GITHUB_ACTIONS") == "true" and OUT.exists():
            try:
                snapshot("last-screen")
                # The runner has a fresh AVD with only synthetic inputs. Restrict
                # output to startup failures, never log UI text or saved data.
                for line in adb("logcat", "-d", "-t", "500", "-v", "brief",
                                "AndroidRuntime:E", "flutter:E", "libc:F", "DEBUG:F",
                                "linker:E", "*:S").splitlines():
                    if re.search(r"Exception|Caused by:|Error:|Fatal signal|Abort message|#0[0-3] pc|Process: |FATAL EXCEPTION", line):
                        if "://" not in line:
                            print(line[:320])
            except Exception:
                pass
        raise
