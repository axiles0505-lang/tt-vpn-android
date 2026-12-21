"""Smoke test only the app's own controls on a fresh CI emulator.

Never connect to a real VPN or open the Android permission dialog. The only
non-app action is the narrowly scoped Pixel Launcher ANR recovery on CI.
Retain only demo screenshots and a short launch error classification. Never upload logcat.
"""
import os
import re
import subprocess
from pathlib import Path
from time import monotonic, monotonic_ns, sleep
from shlex import quote
from xml.etree import ElementTree

APP = "com.ttvpn.platform.preview55"
OUT = Path("smoke-results")
PIXEL_LAUNCHER_ANR = re.compile(
    r"^\s*mCurrentFocus=Window\{[0-9a-f]+ u0 Application Not Responding: "
    r"com\.google\.android\.apps\.nexuslauncher\}\s*$", re.MULTILINE)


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


def import_field(root, title="Добавить сервер"):
    # On modern Android, Flutter stores the field label as hintText.
    # uiautomator may omit hints on an empty obscured EditText. Require
    # the correct dialog and one enabled, private field in our package.
    if matching_node(root, title) is None:
        return None
    fields = [node for node in root.iter("node") if node.get("package") == APP
              and node.get("class") == "android.widget.EditText"
              and node.get("enabled") == "true"]
    if len(fields) != 1 or fields[0].get("password") != "true":
        return None
    return fields[0]


def close_pixel_launcher_anr(root):
    # Only the system-owned Close app button in the focused Pixel Launcher ANR.
    # Do not suppress Android fault dialogs globally or click on other apps.
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return False
    buttons = [node for node in root.iter("node")
               if node.get("package") == "android"
               and node.get("resource-id") == "android:id/aerr_close"]
    if len(buttons) != 1:
        return False
    button = buttons[0]
    if button.get("clickable") != "true" or button.get("enabled") != "true":
        return False
    # Some system images expose this action as a clickable text label.
    if button.get("class") != "android.widget.Button" and not (
            button.get("class") == "android.widget.TextView" and button.get("text") == "Close app"):
        return False
    if adb("shell", "getprop", "ro.kernel.qemu") != "1":
        return False
    # Focus can be in the display section, absent from the windows-only dump.
    # Require exactly one focused window. Never print the dump.
    windows = adb("shell", "dumpsys", "window")
    focus = [line.strip() for line in windows.splitlines()
             if line.lstrip().startswith("mCurrentFocus=")]
    if len(focus) != 1 or not PIXEL_LAUNCHER_ANR.fullmatch(focus[0]):
        return False
    x, y = node_center(button)
    adb("shell", "input", "tap", str(x), str(y))
    print("Dismissed known Pixel Launcher ANR on the disposable emulator", flush=True)
    return True


def wait_for(selector, description, timeout=45, *, recover_launcher_anr=False):
    deadline = monotonic() + timeout
    recovered_launcher = False
    while monotonic() < deadline:
        # Never reuse a previous dump when UIAutomator cannot reach idle.
        path = f"/sdcard/tt-smoke-{monotonic_ns()}.xml"
        try:
            adb("shell", "uiautomator", "dump", path)
            root = ElementTree.fromstring(adb("exec-out", "cat", path, raw=True))
        except (ElementTree.ParseError, subprocess.SubprocessError):
            sleep(1)
            continue
        finally:
            adb("shell", "rm", "-f", path, required=False)
        if recover_launcher_anr and not recovered_launcher and close_pixel_launcher_anr(root):
            recovered_launcher = True
            sleep(1)
            continue  # Discard the dialog dump; require the intended app in a fresh one.
        match = selector(root)
        if match is not None:
            return match
        if not adb("shell", "pidof", APP, required=False):
            raise RuntimeError("The preview process exited")
        sleep(1)
    raise RuntimeError(f"Missing visible application control: {description}")


def find_text(expected, timeout=45, clickable=False):
    return wait_for(lambda root: matching_node(root, expected, clickable), expected, timeout)


def node_center(node):
    bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if bounds is None:
        raise RuntimeError("Unexpected tap target")
    left, top, right, bottom = map(int, bounds.groups())
    if left >= right or top >= bottom:
        raise RuntimeError("Tap target is off screen")
    return (left + right) // 2, (top + bottom) // 2


def tap_node(node):
    if node.get("package") != APP:
        raise RuntimeError("Unexpected tap target")
    x, y = node_center(node)
    adb("shell", "input", "tap", str(x), str(y))
    sleep(1)


def tap(text):
    tap_node(find_text(text, clickable=True))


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
    tap_node(wait_for(import_field, "Server import dialog and protected text field"))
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


def filtered_errors(raw):
    # The crash buffer often precedes thousands of unrelated launcher lines.
    accepted = []
    for line in raw.splitlines():
        if "://" in line or "@" in line or "password" in line.lower():
            continue
        if not re.match(r"^[EF]/(AndroidRuntime|DEBUG|libc|flutter|linker|ndk_translation|GoLog|Go|libgo|art|libbox)\b", line):
            continue
        if not re.search(r"Exception|Caused by:|Error:|Fatal|Abort message|#0[0-5] pc|Process: |FATAL|signal |failed|panic|dlopen|flutter|translation|JNI|runtime:", line, re.I):
            continue
        accepted.append(line[:380])
    return accepted[:28]


def install_preview(folder, abi, *, replace=False):
    path = Path(folder) / "build/app/outputs/flutter-apk/app-release.apk"
    flags = ["-r"] if replace else []
    if "Success" not in adb("install", *flags, "--abi", abi, str(path)):
        raise RuntimeError(f"Installation failed for {abi}")
    details = adb("shell", "dumpsys", "package", APP)
    for required in ("TTCompactWidget", "TTWidget", "versionName=", f"primaryCpuAbi={abi}"):
        if required not in details:
            raise RuntimeError(f"Missing package property {required}")
    print("Verified installation and widget declarations:", abi)


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or adb("shell", "getprop", "ro.kernel.qemu") != "1":
        raise RuntimeError("Only use an isolated emulator")
    OUT.mkdir(exist_ok=False)
    abis = adb("shell", "getprop", "ro.product.cpu.abilist").split(",")
    print("Emulator ABIs:", abis)
    if "arm64-v8a" not in abis or abis[0] != "x86_64":
        raise RuntimeError("Expected x64 emulator with ARM64 install support")
    if adb("shell", "pm", "path", APP, required=False):
        raise RuntimeError("Test requires a fresh emulator")
    # Installation checks use the actual phone download. Launch and UI
    # checks use native code for the runner, never translated ARM code.
    install_preview("package", "arm64-v8a")
    install_preview("companion", "x86_64", replace=True)
    adb("logcat", "-c")
    launch_preview()
    wait_for(lambda root: matching_node(root, "Первое подключение"), "Первое подключение",
             timeout=90, recover_launcher_anr=True)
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
    print("Native x64 companion: idle VPN, tabs and Back passed")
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
                exits = adb("shell", "dumpsys", "activity", "exit-info", APP, required=False)
                for line in exits.splitlines():
                    if re.match(r"^\s*(reason|status|subreason|description)=", line):
                        print(line[:200])
                failures = adb("logcat", "-d", "-b", "crash", "-b", "main",
                               "-v", "brief", "*:E", required=False)
                for line in filtered_errors(failures):
                    print(line)
            except Exception:
                pass
        raise
