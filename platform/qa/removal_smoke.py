"""Exercise the disposable preview after pairing. Never tap a VPN action."""
import re
from pathlib import Path
from time import monotonic, sleep

from android_smoke import APP, adb, find_text, launch_preview, matching_node, tap, tap_node, wait_for
from backup_smoke import check_device, pick_download, picker_tap, picker_target


def expected_home(root, count):
    if matching_node(root, "VPN отключён") is None:
        return None
    if count == 0:
        return True if matching_node(root, "Первое подключение") is not None else None
    total = matching_node(root, f"Все серверы · {count}")
    if total is None or not any(re.search(fr"Все серверы · {count}(?![0-9])",
                                          total.get(key, ""), re.I)
                                for key in ("text", "content-desc")):
        return None
    has_initial = matching_node(root, "TTDemo") is not None
    if count == 3 and has_initial:
        return True
    if count == 2 and not has_initial and matching_node(root, "Нидерланды") is not None:
        return True
    return None


def confirmation(root, reset, label):
    title = "Сбросить профили?" if reset else "Удалить сервер?"
    if matching_node(root, title) is None:
        return None
    if not reset and matching_node(root, "TTDemo") is None:
        return None
    return exact_button(root, label)


def exact_button(root, label):
    matches = [node for node in root.iter("node") if node.get("package") == APP
               and node.get("clickable") == node.get("enabled") == "true"
               and any(node.get(a, "").strip() == label for a in ("text", "content-desc"))]
    return matches[0] if len(matches) == 1 else None


def open_confirmation(reset):
    label = "Сброс локальных профилей" if reset else "Удалить выбранный профиль"
    tap("Настройки")
    width, height = map(int, re.findall(r"(\d+)x(\d+)", adb("shell", "wm", "size"))[-1])

    def locate(root):
        target = matching_node(root, label, clickable=True)
        if target is not None:
            return target
        if matching_node(root, "Настройки") is None:
            return None
        adb("shell", "input", "swipe", str(width // 2), str(height * 7 // 10),
            str(width // 2), str(height * 4 // 10), "650")
        sleep(0.5)
        return None

    tap_node(wait_for(locate, "profile removal control", timeout=70))


def exercise():
    check_device()
    for reset, label, before, after in (
            (False, "Отмена", 3, 3), (False, "Удалить", 3, 2), (True, "Удалить", 2, 0)):
        wait_for(lambda root: expected_home(root, before), "known synthetic profile set")
        open_confirmation(reset)
        check_device()
        tap_node(wait_for(lambda root: confirmation(root, reset, label), "exact confirmation"))
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        wait_for(lambda root: expected_home(root, after), "expected library after removal")
        adb("shell", "am", "force-stop", APP)
        launch_preview()
        wait_for(lambda root: expected_home(root, after), "cold read after removal")
        print("Android profile count after restart", before, "to", after, "VPN off", flush=True)


def built_in_preview():
    check_device()
    wait_for(lambda root: expected_home(root, 0), "clean preview for offline examples")
    tap("Подписки")
    for action in ("Отмена", "Добавить"):
        tap("Демосерверы без кода")
        find_text("Учебные адреса")
        find_text("TT Demo · Нидерланды")
        find_text("TT Demo · Германия")
        tap_node(wait_for(lambda root: exact_button(root, action), "preview decision"))
        if action == "Отмена":
            find_text("Демосерверы без кода")
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            wait_for(lambda root: expected_home(root, 0), "cancelled offline import")
            tap("Подписки")
    wait_for(lambda root: expected_home(root, 2), "accepted offline examples")
    adb("shell", "am", "force-stop", APP)
    launch_preview()
    wait_for(lambda root: expected_home(root, 2), "cold read of built-in examples")
    find_text("Демо без подключения")
    print("Android built-in demo: cancel, confirm and restart, two profiles, VPN off", flush=True)
    # Leave an empty library for the independent document picker check.
    check_device()
    open_confirmation(True)
    tap_node(wait_for(lambda root: confirmation(root, True, "Удалить"), "reset examples"))
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    wait_for(lambda root: expected_home(root, 0), "reset after offline examples")


def import_demo():
    check_device()
    wait_for(lambda root: expected_home(root, 0), "clean preview for demo file")
    sample = Path(__file__).resolve().parents[1] / "compatibility" / "TT-VPN-Demo-Servers.json"
    target = "/sdcard/Download/" + sample.name
    if adb("shell", "ls", target, required=False) == target:
        raise RuntimeError("Demo file already exists")
    adb("push", str(sample), target)
    if adb("exec-out", "cat", target, raw=True) != sample.read_bytes():
        raise RuntimeError("Demo file transfer mismatch")
    adb("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
        "-d", "file://" + target)
    for action, count in (("Отмена", 0), ("stale", 0), ("Добавить", 2)):
        tap("Из файла")
        pick_download(sample.name)
        find_text("Импорт серверов")
        find_text("TT Demo · Нидерланды")
        find_text("TT Demo · Германия")
        if action == "stale":
            adb("shell", "input", "keyevent", "KEYCODE_HOME")
            sleep(1)
            launch_preview()
            find_text("Импорт серверов")
            tap("Добавить")
            find_text("Импорт остановлен")
            adb("shell", "am", "force-stop", APP)
            launch_preview()
            wait_for(lambda root: expected_home(root, 0), "stale import blocked on disk")
            print("Android declined stale JSON import approval after resume", flush=True)
            continue
        tap(action)
        wait_for(lambda root: expected_home(root, count), "library after demo preview")
    adb("shell", "am", "force-stop", APP)
    launch_preview()
    wait_for(lambda root: expected_home(root, 2), "demo profiles on cold start")
    print("Android document picker: cancelled then imported both demo profiles, VPN off")


EXPORT_NAME = "tt-vpn-servers.json"
EXPORT_PATH = "/sdcard/Download/" + EXPORT_NAME


def export_approval(root):
    if (matching_node(root, "Экспорт данных доступа") is None
            or matching_node(root, "Экспорт не шифруется") is None):
        return None
    return exact_button(root, "Продолжить")


def export_demo():
    # Only the two offline fixtures just imported into a clean preview.
    # No clipboard, share sheet, retained screenshots or document contents in logs.
    check_device()
    expected = (Path(__file__).resolve().parents[1] / "compatibility" /
                "TT-VPN-Demo-Servers.json").read_bytes().strip()
    for interrupted in (True, False):
        wait_for(lambda root: expected_home(root, 2), "two imported demo servers with VPN off")
        find_text("Демо без подключения")
        if adb("shell", "ls", EXPORT_PATH, required=False) == EXPORT_PATH:
            raise RuntimeError("Unexpected pre-existing export")
        tap("Действия с серверами")
        tap("Экспорт всех серверов")
        button = wait_for(export_approval, "server export warning")
        if interrupted:
            # Switch away before approval. A fresh confirmation must be
            # required even if Android resumes the same activity and dialog.
            adb("shell", "input", "keyevent", "KEYCODE_HOME")
            sleep(1)
            launch_preview()
            button = wait_for(export_approval, "export warning after resume")
        check_device()
        tap_node(button)
        if interrupted:
            wait_for(lambda root: expected_home(root, 2), "stale export blocked without picker")
            print("Android declined stale JSON export approval after resume", flush=True)
            continue
        picker_tap(wait_for(lambda root: picker_target(root, "save", EXPORT_NAME),
                            "system save for exactly the requested demo file"))
        deadline = monotonic() + 15
        while monotonic() < deadline:
            if adb("exec-out", "cat", EXPORT_PATH, raw=True, required=False) == expected:
                break
            sleep(0.5)
        else:
            raise RuntimeError("Server-only export did not match the two offline fixtures")
        wait_for(lambda root: expected_home(root, 2), "same library after approved JSON export")
        tap("Подписки")
        find_text("Файл JSON сохранён и проверен")
        adb("shell", "input", "keyevent", "KEYCODE_BACK")
        wait_for(lambda root: expected_home(root, 2), "same library after JSON readback")
        print("Android JSON export matched both demo servers and the client verified readback", flush=True)


def routing_save(root):
    if matching_node(root, "Ограничения по приложениям отключены") is None:
        return None
    return exact_button(root, "Сохранить")


def exercise_routing():
    check_device()
    for save in (False, True):
        wait_for(lambda root: expected_home(root, 2), "two offline demo profiles")
        tap("Приложения")
        # The second visit must still have the original mode after Back and a
        # cold start. Select the dropdown text only inside the preview package.
        tap_node(find_text("Только выбранные"))
        tap_node(find_text("Все приложения"))
        button = wait_for(routing_save, "unrestricted app mode and enabled save")
        check_device()
        if save:
            tap_node(button)
        else:
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
        wait_for(lambda root: expected_home(root, 2), "unchanged library after routing")
        adb("shell", "am", "force-stop", APP)
        launch_preview()
    wait_for(lambda root: expected_home(root, 2), "same selected demo on cold start")
    tap("Приложения")
    wait_for(routing_save, "saved mode on cold start")
    print("Android app routing: discarded draft, persisted confirmed mode and both demo profiles, VPN off")


if __name__ == "__main__":
    exercise()
    built_in_preview()
    import_demo()
    export_demo()
    exercise_routing()
