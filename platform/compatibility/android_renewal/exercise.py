"""Drive only the isolated QA package, using the existing Android UI helpers."""
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from time import sleep

from provider import HERE, Scenario, serve

sys.path.insert(0, str(HERE.parents[1] / "qa"))
import android_smoke as phone

APP = "com.ttvpn.platform.renewalqa"
PORT = "tcp:38741"


def check_device():
    if (os.getenv("GITHUB_ACTIONS") != "true" or
            not re.fullmatch(r"emulator-[0-9]+", phone.adb("get-serialno")) or
            phone.adb("shell", "getprop", "ro.kernel.qemu") != "1" or
            phone.adb("shell", "getprop", "ro.product.cpu.abi") != "x86_64" or
            phone.adb("emu", "avd", "name").splitlines()[:1] != ["tt_smoke"] or
            phone.adb("shell", "pm", "path", APP, required=False)):
        raise RuntimeError("Only a fresh disposable x64 emulator is supported")


def exercise(s):
    def visible(label, button=False, timeout=35):
        def select(root):
            for stage in ("TLS", "storage", "identity", "profile conflict"):
                if phone.matching_node(root, "QA failed: " + stage) is not None:
                    raise RuntimeError("Failed QA startup check: " + stage)
            if s.failed.is_set():
                raise RuntimeError("Unexpected provider activity")
            if phone.matching_node(root, "Запись не подтверждена") is not None and any(
                    phone.matching_node(root, control) is not None
                    for control in ("Подписки · 3", "Обновить показанные", "Повторить запись")):
                raise RuntimeError("Stale subscriptions still exposed after conflict")
            return phone.matching_node(root, label, clickable=button)
        return phone.wait_for(select, label, timeout=timeout, recover_launcher_anr=True)

    def press(label):
        phone.tap_node(visible(label, True))

    def restart(*, favorite=True, count=3):
        phone.adb("shell", "am", "force-stop", APP)
        phone.launch_preview()
        visible("VPN отключён")
        visible("Demo beta")
        visible("Убрать из избранного" if favorite else "В избранное", True)
        press("Подписки")
        visible(f"Подписки · {count}")

    def refresh(count):
        press(f"Проверить срок · {count}")
        press("Обновить показанные")

    phone.launch_preview()
    if not s.started["automatic"].wait(8):
        visible("Обновление 1 из 1", timeout=8)
        raise RuntimeError("Missing automatic read")
    pid = phone.adb("shell", "pidof", APP)
    phone.adb("shell", "input", "keyevent", "KEYCODE_HOME")
    if not s.closed["automatic"].wait(12):
        raise RuntimeError("Background did not close the automatic read")
    phone.launch_preview()
    visible("VPN отключён")
    if not pid or phone.adb("shell", "pidof", APP) != pid or s.index != 2:
        raise RuntimeError("Unexpected process change or automatic retry")
    restart(favorite=False)
    print("Android background interrupted automatic TLS read, same-process resume and cold storage passed", flush=True)

    renewal_pid = phone.adb("shell", "pidof", APP)
    refresh(2)
    visible("Запись не подтверждена")
    press("Прочитать снова")
    visible("Подписки · 3")
    visible("Проверить срок · 2")
    retry = visible("Обновить показанные", True)
    if not renewal_pid or phone.adb("shell", "pidof", APP) != renewal_pid:
        raise RuntimeError("Unexpected restart during conflict recovery")
    s.retry_ready.set()
    phone.tap_node(retry)
    if not s.started["manual"].wait(10):
        raise RuntimeError("Missing second filtered read")
    phone.tap_node(visible("Стоп", True, timeout=9))
    if not s.closed["manual"].wait(6):
        raise RuntimeError("Stop did not close the second TLS read")
    visible("Сохранено 1 из 2")
    restart()
    print("Android rejected stale renewal, reloaded the new favorite and retried in the same process", flush=True)
    print("Android saved the first renewal, stopped the second and retained the hidden group", flush=True)

    refresh(1)
    visible("Не удалось обновить подписку. Прежние серверы сохранены")
    visible("Поставщик временно недоступен")
    restart()
    print("Android ignored a valid profile and renewed deadline in HTTP 503 across restart", flush=True)

    # All three groups are visible again. Only the unfinished one may be
    # requested, even though its status code was deliberately not persisted.
    press("Повторить незавершённые · 1")
    visible("Новых серверов — 1")
    visible("Обновить все", True)
    restart()
    visible("Обновить все", True)
    print("Android retry fetched only the unfinished group, both deadlines, selection and favorites persisted", flush=True)

    press("Настройки")
    width, height = map(int, re.findall(r"(\d+)x(\d+)", phone.adb("shell", "wm", "size"))[-1])
    check = "Проверить интернет и IP"

    def locate(root):
        target = phone.matching_node(root, check, clickable=True)
        # Leave space for the result to appear below the button.
        if target is not None and phone.node_center(target)[1] < height * 0.63:
            return target
        if phone.matching_node(root, "Настройки") is not None:
            phone.adb("shell", "input", "swipe", str(width // 2), str(height * 7 // 10),
                      str(width // 2), str(height * 4 // 10), "650")
            sleep(0.5)
        return None

    phone.tap_node(phone.wait_for(locate, "network check in settings", timeout=85))
    if not s.started["probe"].wait(4):
        raise RuntimeError("Missing local diagnostic check")
    phone.tap_node(visible("Остановить проверку", True, timeout=6))
    if not s.closed["probe"].wait(4):
        raise RuntimeError("Cancelled diagnostic connection remained open")
    press(check)
    visible("203.0.113.2")
    phone.adb("shell", "input", "keyevent", "KEYCODE_BACK")
    visible("VPN отключён")
    visible("Demo beta")
    print("Android cancelled a stalled loopback HTTPS check before timeout and displayed only the retry result", flush=True)

    # Advance only the disposable app's injected clock and the two demo
    # ledgers. The original, encrypted library stays on the same device.
    restart()
    visible("Не удалось обновить подписку. Прежние серверы сохранены")
    press("Проверить срок · 2")
    visible("Обновить показанные", True)
    s.order()
    press("Обновить показанные")
    visible("Полностью обновлено 0 из 2")
    visible("Доступ к списку закрыт")
    visible("Проверить срок · 2")
    visible("Обновить показанные", True)
    restart()
    print("Android retained both groups after pending web and simulated Mini App renewals returned 403",
          flush=True)
    press("Проверить срок · 2")
    visible("Обновить показанные", True)
    s.activate()
    press("Обновить показанные")
    visible("Полностью обновлено 2 из 2")
    visible("Обновить все", True)
    restart()
    visible("Обновить все", True)
    print("Android refreshed both activated feeds in one filtered batch, preserved the remaining day, "
          "hidden group, selection and favorites across restart", flush=True)

    # A second pair of orders in the same ledgers. Only the website has
    # been activated when the user requests both lists this time.
    s.reorder()
    restart()
    visible("Не удалось обновить подписку. Прежние серверы сохранены")
    press("Проверить срок · 2")
    visible("Обновить показанные", True)
    s.activate_next("web")
    press("Обновить показанные")
    visible("Полностью обновлено 1 из 2")
    visible("Проверить срок · 1")
    visible("Доступ к списку закрыт")
    restart()
    retry = visible("Повторить незавершённые · 1", True)
    print("Android retained the pending Mini App group while updating only the active web term",
          flush=True)
    s.activate_next("mini")
    phone.tap_node(retry)
    visible("Новых серверов — 0")
    visible("Обновить все", True)
    restart()
    visible("Обновить все", True)
    print("Android retried only the Mini App feed after restart and kept seven distinct profiles, "
          "both deadlines, hidden group, selection and favorites", flush=True)

    def download():
        press("Добавить")
        field = phone.wait_for(lambda root: phone.import_field(root, "Ссылка или JSON"),
                               "private subscription input", recover_launcher_anr=True)
        phone.tap_node(field)
        phone.adb("shell", "input", "text", "https://127.0.0.1/new")
        press("Далее")
        visible("Загрузить профиль?")
        press("Импортировать")

    for step in ("import_stop", "import_background"):
        pid = phone.adb("shell", "pidof", APP)
        download()
        if not s.started[step].wait(10):
            raise RuntimeError("Missing initial TLS read")
        stop = visible("Стоп", True, timeout=8)
        if step == "import_stop":
            phone.tap_node(stop)
        else:
            phone.adb("shell", "input", "keyevent", "KEYCODE_HOME")
        if not s.closed[step].wait(6):
            raise RuntimeError("Import did not close the unfinished TLS response")
        if step == "import_background":
            phone.launch_preview()
        visible("Импорт остановлен")
        if not pid or phone.adb("shell", "pidof", APP) != pid:
            raise RuntimeError("Unexpected restart during first download")
    restart()
    print("Android stopped initial HTTPS imports manually and on background, "
          "kept seven profiles and three groups after restart", flush=True)
    download()
    visible("Импорт серверов")
    visible("Zeta")
    press("Добавить")
    visible("Сохранить источник подписки?")
    press("Сохранить")
    visible("Подписки · 4")
    restart(count=4)
    s.verify()
    print("Android imported an eighth profile and saved its fourth source separately, "
          "verified selection, favorites and manual refresh after restart", flush=True)


def main(apk, tls):
    check_device()
    # Do not point any preview or production package at the test provider.
    phone.APP = APP
    with TemporaryDirectory() as tmp:
        scenario = Scenario(Path(tmp))
        with serve(scenario, tls / "cert.pem", tls / "key.pem") as port:
            phone.adb("reverse", "--no-rebind", PORT, f"tcp:{port}")
            try:
                if "Success" not in phone.adb("install", "--abi", "x86_64", str(apk)):
                    raise RuntimeError("QA install failed")
                exercise(scenario)
            finally:
                phone.adb("reverse", "--remove", PORT, required=False)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
