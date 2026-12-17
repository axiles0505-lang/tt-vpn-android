"""Portable backup round trip on the disposable AVD created by this workflow.

Only run after android_smoke installed a fresh preview and imported TTDemo.
Never retain the archive, XML, credentials or screenshots of private dialogs.
"""
import os
import re
from time import sleep, monotonic

from android_smoke import (APP, adb, find_text, launch_preview, matching_node,
                           node_center, tap, tap_node, wait_for)

DOCUMENTS = {"com.android.documentsui", "com.google.android.documentsui"}
FILE = "TT-VPN.ttvpn"
DOWNLOAD = "/sdcard/Download/" + FILE
# Public test fixture. It protects only the synthetic .invalid profile.
FIXTURE = "sampleonly987654"


def check_device():
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("TT_BACKUP_AVD") != "tt_smoke"
            or APP != "com.ttvpn.platform.preview"
            or not re.fullmatch(r"emulator-[0-9]+", adb("get-serialno"))
            or adb("shell", "getprop", "ro.kernel.qemu") != "1"
            or adb("emu", "avd", "name").splitlines()[:1] != ["tt_smoke"]):
        raise RuntimeError("Backup check requires the disposable preview AVD")


def password_fields(root, creating):
    title = "Защитить копию" if creating else "Открыть копию"
    if matching_node(root, title) is None:
        return None
    fields = [n for n in root.iter("node") if n.get("package") == APP
              and n.get("class") == "android.widget.EditText"]
    if len(fields) != (2 if creating else 1):
        return None
    if any(n.get("password") != "true" or n.get("enabled") != "true" for n in fields):
        return None
    return fields


def enter_password(value, *, creating=False):
    fields = wait_for(lambda root: password_fields(root, creating), "private password prompt")
    tap_node(fields[0])
    adb("shell", "input", "text", value)
    if creating:
        # The software keyboard can change dialog bounds after the first tap.
        fields = wait_for(lambda root: password_fields(root, True), "repeat password")
        tap_node(fields[1])
        adb("shell", "input", "text", value)
    tap("Продолжить")


def picker_target(root, action):
    labels = {"save": {"save", "сохранить"}, "file": {FILE.lower()},
              "roots": {"show roots", "show navigation drawer", "открыть меню"},
              "downloads": {"downloads", "загрузки"}}[action]
    nodes = [n for n in root.iter("node") if n.get("package") in DOCUMENTS
             and n.get("enabled") == "true"]
    if action == "save" and not any(n.get("text") == FILE for n in nodes):
        return None
    for node in nodes:
        if not any(node.get(a, "").strip().lower() in labels for a in ("text", "content-desc")):
            continue
        if action == "save" and node.get("clickable") != "true":
            continue
        if action == "file" and node.get("class") == "android.widget.EditText":
            continue
        return node
    return None


def picker_tap(node):
    if node.get("package") not in DOCUMENTS:
        raise RuntimeError("Expected system file picker")
    x, y = node_center(node)
    adb("shell", "input", "tap", str(x), str(y))
    sleep(1)


def open_archive():
    tap("Восстановить")
    def destination(root):
        item = picker_target(root, "file")
        if item is not None:
            return ("file", item)
        menu = picker_target(root, "roots")
        if menu is not None:
            return ("roots", menu)
        return None

    action, node = wait_for(destination, "backup file or system file picker menu")
    picker_tap(node)
    if action == "roots":
        picker_tap(wait_for(lambda r: picker_target(r, "downloads"), "local Downloads"))
        picker_tap(wait_for(lambda r: picker_target(r, "file"), "saved test archive"))


def verify_envelope(data):
    if not 52 < len(data) <= 27 * 1024 * 1024 + 52 or not data.startswith(b"TTVPN01\n"):
        raise RuntimeError("Invalid archive envelope")
    for marker in (b"TTDemo", b"demo.invalid", b"tt-vpn-private", FIXTURE.encode()):
        if marker in data:
            raise RuntimeError("Unencrypted fixture data in backup")


def check_file():
    deadline = monotonic() + 15
    while monotonic() < deadline:
        data = adb("exec-out", "cat", DOWNLOAD, raw=True, required=False)
        if data.startswith(b"TTVPN01\n") and len(data) > 52:
            verify_envelope(data)
            return
        sleep(1)
    raise RuntimeError("No complete backup in the emulator Downloads directory")


def home_empty():
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    find_text("Первое подключение")
    find_text("VPN отключён")


def main():
    check_device()
    find_text("TTDemo")
    find_text("Все серверы · 1")
    find_text("VPN отключён")
    if adb("shell", "ls", DOWNLOAD, required=False) == DOWNLOAD:
        raise RuntimeError("Expected an empty test directory")
    tap("Настройки")
    tap("Создать")
    enter_password(FIXTURE, creating=True)
    picker_tap(wait_for(lambda root: picker_target(root, "save"), "save synthetic backup"))
    check_file()
    find_text("Резервная копия")
    print("Android document picker created the encrypted fixture", flush=True)

    # The preceding test refused a pre-existing install. Only the newly
    # installed, isolated preview can be reset here, never the main package.
    check_device()
    if adb("shell", "pm", "clear", APP) != "Success":
        raise RuntimeError("Unable to prepare a clean preview data directory")
    launch_preview()
    find_text("Первое подключение")
    tap("Настройки")
    open_archive()
    enter_password("intentionallywrong")
    tap("Подписки")
    find_text("Неверный пароль или файл повреждён")
    home_empty()
    print("Wrong password rejected with no imported profiles", flush=True)

    tap("Настройки")
    open_archive()
    enter_password(FIXTURE)
    find_text("Новых серверов 1, подписок 0")
    tap("Отмена")
    home_empty()
    print("Cancelled restore left the library empty", flush=True)

    tap("Настройки")
    open_archive()
    enter_password(FIXTURE)
    find_text("Новых серверов 1, подписок 0")
    tap("Восстановить")
    tap("Подписки")
    find_text("Копия восстановлена")
    adb("shell", "am", "force-stop", APP)
    launch_preview()
    find_text("TTDemo")
    find_text("Все серверы · 1")
    find_text("VPN отключён")
    print("One restored profile persisted after restart. VPN remained off.")


if __name__ == "__main__":
    main()
