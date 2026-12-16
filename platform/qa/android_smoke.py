"""Smoke test only the app's own controls on a fresh CI emulator.

Never connect to a real VPN or open the Android permission dialog. Retain
only demo screenshots and the synthetic status, never device logs.
"""
import re
import subprocess
from pathlib import Path
from time import monotonic, sleep
from xml.etree import ElementTree

APP = "com.ttvpn.platform.preview"
OUT = Path("smoke-results")


def adb(*args, raw=False):
    data = subprocess.run(["adb", *args], check=True, stdout=subprocess.PIPE,
                          timeout=40).stdout
    return data if raw else data.decode("utf-8").strip()


def snapshot(name):
    data = adb("exec-out", "screencap", "-p", raw=True)
    if not data.startswith(b"\x89PNG"):
        raise ValueError("Invalid screenshot")
    (OUT / f"{name}.png").write_bytes(data)


def find_text(expected, timeout=60):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            adb("shell", "uiautomator", "dump", "/sdcard/tt-smoke.xml")
            root = ElementTree.fromstring(adb("exec-out", "cat", "/sdcard/tt-smoke.xml", raw=True))
        except (ElementTree.ParseError, subprocess.SubprocessError):
            sleep(1)
            continue
        for node in root.iter("node"):
            if node.get("package") != APP:
                continue
            content = node.get("text", "") + " " + node.get("content-desc", "")
            if expected.casefold() in content.casefold():
                return node
        sleep(1)
    raise RuntimeError(f"Missing visible application control: {expected}")


def tap(text):
    node = find_text(text)
    left, top, right, bottom = map(int, re.findall(r"\d+", node.get("bounds", "")))
    adb("shell", "input", "tap", str((left + right) // 2), str((top + bottom) // 2))
    sleep(1)


def main():
    OUT.mkdir(exist_ok=True)
    if adb("shell", "getprop", "ro.kernel.qemu") != "1":
        raise RuntimeError("Only use an isolated emulator")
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
    launch = adb("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                 "-c", "android.intent.category.LAUNCHER", "-p", APP)
    if "Status: ok" not in launch:
        raise RuntimeError("Launcher did not start")
    sleep(5)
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


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if OUT.exists():
            try:
                snapshot("last-screen")
            except Exception:
                pass
        raise
