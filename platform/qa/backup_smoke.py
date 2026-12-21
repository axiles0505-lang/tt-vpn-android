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
            or APP != "com.ttvpn.platform.preview55"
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


def picker_target(root, action, filename=FILE):
    labels = {"save": {"save", "сохранить"}, "file": {filename.lower()},
              "roots": {"show roots", "show navigation drawer", "открыть меню"},
              "downloads": {"downloads", "загрузки"}}[action]
    nodes = [n for n in root.iter("node") if n.get("package") in DOCUMENTS
             and n.get("enabled") == "true"]
    if action == "save" and not any(n.get("text") == filename
                                    and n.get("class") == "android.widget.EditText" for n in nodes):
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
    pick_download(FILE)


def pick_download(filename):
    def destination(root):
        item = picker_target(root, "file", filename)
        if item is not None:
            return ("file", item)
        menu = picker_target(root, "roots")
        if menu is not None:
            return ("roots", menu)
        return None

    action, node = wait_for(destination, "fixture or system file picker menu")
    picker_tap(node)
    if action == "roots":
        picker_tap(wait_for(lambda r: picker_target(r, "downloads"), "local Downloads"))
        picker_tap(wait_for(lambda r: picker_target(r, "file", filename), "saved fixture"))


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


# Match the displayed integers together, allowing accessibility line wrapping
# and XML placeholder punctuation. Keep exact counts and the APK boundary.
COUNT_LINE = re.compile(
    r"Новых серверов ([0-9]+), подписок ([0-9]+)\.\s*(?:[.?�]\s*)?"
    r"Уже в библиотеке (?:[—–.?�] )?([0-9]+)\.\s*(?:[.?�]\s*)?"
    r"Новых отметок в избранном (?:[—–.?�] )?([0-9]+)\.(?![0-9])"
)


def preview_counts(root):
    for node in root.iter("node"):
        if (node.get("package") != APP or node.get("password") == "true"
                or node.get("class") == "android.widget.EditText"):
            continue
        for attribute in ("text", "content-desc"):
            summary = " ".join(node.get(attribute, "").split())
            match = COUNT_LINE.search(summary)
            if match:
                return match.groups()
    return None


def confirmed_action(root, label, *, existing=False):
    # The heading also starts with "Восстановить". Never match the heading
    # or the underlying settings screen when confirming the preview.
    expected = ("0", "0", "1", "1") if existing else ("1", "0", "0", "1")
    if preview_counts(root) != expected:
        return None
    for node in root.iter("node"):
        if (node.get("package") == APP and node.get("enabled") == "true"
                and node.get("clickable") == "true"
                and any(node.get(a, "").strip() == label for a in ("text", "content-desc"))):
            return node
    return None


def preview_control(label, *, existing=False):
    # Diagnostics are limited to names from this fixed set. Do not retain
    # XML, display text, user data or screenshots from a private dialog.
    states = {"prompt": "Открыть копию", "settings": "Резервная копия",
              "review": "Восстановить копию?", "profiles": "Новых серверов",
              "existing": "Уже в библиотеке", "stars": "Новых отметок",
              "empty": "Изменений нет", "interrupted": "Состояние изменилось",
              "rejected": "Неверный пароль", "config": "совместимость профилей",
              "timeout": "Проверка заняла", "storage": "операцию с копией"}
    last = None

    def select(root):
        nonlocal last
        result = confirmed_action(root, label, existing=existing)
        if result is None:
            flags = [key for key, text in states.items() if matching_node(root, text) is not None]
            if preview_counts(root) is not None:
                flags.append("counts-readable")
            if matching_node(root, label, clickable=True) is not None:
                flags.append("action-visible")
            if last != flags:
                print("Restore UI flags:", ",".join(flags) or "transition", flush=True)
                last = flags
        elif matching_node(root, "Новых отметок в избранном — 1.") is None:
            print("Matched the complete favorite preview after normalizing punctuation or whitespace",
                  flush=True)
        return result

    return wait_for(select, "restore preview with matching counts and enabled action")


def restored_home(root, expected_count=1):
    # A snackbar can disappear while UIAutomator waits for an idle screen.
    # Require the selected server, count, and disconnected state together.
    if matching_node(root, "Первое подключение") is not None:
        return None
    label = f"Все серверы · {expected_count}"
    count = matching_node(root, label)
    if count is None or not any(re.search(re.escape(label) + r"(?![0-9])", count.get(a, ""), re.I)
                                for a in ("text", "content-desc")):
        return None
    if all(matching_node(root, label) is not None for label in ("TTDemo", "VPN отключён")):
        return True
    return None


def require_restored_home(expected_count=1):
    wait_for(lambda root: restored_home(root, expected_count),
             f"TTDemo selected with VPN off and {expected_count} profiles")


def favorite_button(root, marked):
    # Only the single synthetic profile, on its disconnected dashboard.
    if not restored_home(root):
        return None
    action = "Убрать из избранного" if marked else "В избранное"
    matches = [node for node in root.iter("node")
               if node.get("package") == APP and node.get("clickable") == "true"
               and node.get("enabled") == "true"
               and any(node.get(a, "").strip() == action for a in ("text", "content-desc"))]
    return matches[0] if len(matches) == 1 else None


def favorite(marked):
    return wait_for(lambda r: favorite_button(r, marked), "confirmed dashboard favorite state")


def confirm_restore(*, existing=False):
    tap_node(preview_control("Восстановить", existing=existing))
    wait_for(lambda r: matching_node(r, "Восстановить", clickable=True)
             if matching_node(r, "Резервная копия") is not None else None,
             "settings ready after restore")
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    favorite(True)
    adb("shell", "am", "force-stop", APP)
    launch_preview()
    favorite(True)


def home_empty():
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    find_text("Первое подключение")
    find_text("VPN отключён")


def main():
    check_device()
    require_restored_home()
    if adb("shell", "ls", DOWNLOAD, required=False) == DOWNLOAD:
        raise RuntimeError("Expected an empty test directory")
    tap_node(favorite(False))
    favorite(True)
    tap("Настройки")
    tap("Создать")
    enter_password(FIXTURE, creating=True)
    picker_tap(wait_for(lambda root: picker_target(root, "save"), "save synthetic backup"))
    check_file()
    find_text("Резервная копия")
    tap("Подписки")
    find_text("Зашифрованная копия сохранена и проверена")
    print("Android document picker created the encrypted fixture and the client verified readback", flush=True)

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
    tap_node(preview_control("Отмена"))
    home_empty()
    print("Cancelled restore left the library empty", flush=True)

    tap("Настройки")
    open_archive()
    enter_password(FIXTURE)
    confirm_restore()
    print("Selected profile and favorite persisted after cold restore, VPN off.", flush=True)

    # Reuse the same encrypted file in a non-empty library. Only the star
    # should be new. No second profile, automatic start or selection change.
    tap_node(favorite(True))
    favorite(False)
    tap("Настройки")
    open_archive()
    enter_password(FIXTURE)
    confirm_restore(existing=True)
    print("Android merged only the missing favorite, one profile after restart, VPN off.")


if __name__ == "__main__":
    main()
