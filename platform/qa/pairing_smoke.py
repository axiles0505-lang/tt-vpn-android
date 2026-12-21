"""Exercise the local shop in Chrome and the installed preview on a disposable AVD."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from android_smoke import (APP, adb, find_text, launch_preview, matching_node,
                           tap, tap_node, wait_for)
from backup_smoke import check_device, require_restored_home

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "billing"))
from feed_pairing import FeedPairing
from store_demo import ACCOUNT, Trial, device_bridge
from storefront import Buyer


def private_field(root):
    if matching_node(root, "Код кабинета") is None:
        return None
    fields = [n for n in root.iter("node") if n.get("package") == APP
              and n.get("class") == "android.widget.EditText"]
    if len(fields) == 1 and all(fields[0].get(k) == "true" for k in ("enabled", "password")):
        return fields[0]
    return None


def enter(code):
    if not re.fullmatch(r"TT-[A-Za-z0-9_-]{32}", code):
        raise RuntimeError("Unexpected demo input")
    tap("Код TT VPN")
    tap_node(wait_for(private_field, "one private pairing field"))
    # Feed the ephemeral fixture via stdin. Never put it in host arguments,
    # diagnostics, screenshots or a browser URL.
    subprocess.run(["adb", "shell", "-T", "sh"], input="input text " + code + "\n",
                   text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=True, timeout=15)
    tap("Показать серверы")


def rejected(reason):
    find_text(reason)
    find_text("Профили не изменены")
    tap("Закрыть")


def expired_after_clock_correction(trial, issue, mode):
    code = issue()
    clock = trial.sessions.clock
    issued = clock()
    try:
        # Only the isolated session service moves in time. Reuse this exact
        # input before rotating it, while the login is still active.
        for offset in (120, 1):
            trial.sessions.clock = lambda seconds=offset: issued + timedelta(seconds=seconds)
            enter(code)
            rejected("Код недействителен")
    finally:
        trial.sessions.clock = clock
    print(mode, "Android rejected expired code again after clock correction", flush=True)


def failed_previews(trial, mode, issue, expanded):
    code = issue()
    enter(code)
    find_text("Проверка серверов")
    tap("Отмена")
    enter(code)
    rejected("Код недействителен")
    print(mode, "Android cancelled preview and rejected replay", flush=True)

    enter(issue())
    find_text("Проверка серверов")
    issue()  # A new grant invalidates the previously previewed feed.
    tap("Импортировать")
    rejected("Код недействителен")
    print(mode, "Android rejected revoked access at confirmation", flush=True)

    enter(issue())
    find_text("Проверка серверов")
    inventory = trial.inventory
    try:
        trial.inventory = expanded
        tap("Импортировать")
        rejected("Список изменился")
        print(mode, "Android rejected a changed feed at confirmation", flush=True)
        trial.inventory = inventory
        enter(issue())
        find_text("Проверка серверов")
        trial.inventory = lambda: []
        tap("Импортировать")
        rejected("Стенд недоступен")
    finally:
        trial.inventory = inventory
    print(mode, "Android rejected unavailable inventory at confirmation", flush=True)


def paired(trial, mode, issue):
    check_device()
    inventory = trial.inventory
    before = {"web": 1, "mini": 2}[mode]
    try:
        # Distinct fixtures let us check additive persistence across both modes.
        trial.inventory = lambda: inventory()[:1] if mode == "web" else inventory()[1:]
        require_restored_home(before)
        tap("Подписки")
        with forward_to_device(trial):
            expired_after_clock_correction(trial, issue, mode)
            failed_previews(trial, mode, issue, inventory)
            enter(issue())
            find_text("Проверка серверов")
            find_text("Новых серверов 1")
        # Stop the loopback server and remove the private adb mapping.
        # A cached preview alone must never authorize the import.
        tap("Импортировать")
        rejected("Стенд недоступен")
        adb("shell", "am", "force-stop", APP)
        launch_preview()
        require_restored_home(before)
        print(mode, "Android rejected disconnected bridge and retained all prior profiles after restart",
              flush=True)
        with forward_to_device(trial):
            tap("Подписки")
            enter(issue())
            find_text("Проверка серверов")
            find_text("TT Demo · Нидерланды" if mode == "web" else "TT Demo · Германия")
            find_text("Новых серверов 1")
            tap("Импортировать")
            find_text("Тестовые серверы добавлены")
            adb("shell", "am", "force-stop", APP)
            launch_preview()
            require_restored_home(before + 1)
            print(mode, "Android import persisted with original selection and VPN off", flush=True)
            tap("Подписки")
            enter(issue())
            find_text("Новых серверов 0")
            tap("Закрыть")
            adb("shell", "input", "keyevent", "KEYCODE_BACK")
            require_restored_home(before + 1)
            print(mode, "Android fresh code for a known server did not create a duplicate", flush=True)
    finally:
        trial.inventory = inventory


@contextmanager
def forward_to_device(trial):
    with device_bridge(trial):
        adb("reverse", "--no-rebind", "tcp:38740", "tcp:38740")
        try:
            yield
        finally:
            adb("reverse", "--remove", "tcp:38740", required=False)


def renewed_during_preview():
    # Separate clock and account state. Leave both browser sessions untouched.
    with TemporaryDirectory() as tmp:
        now = datetime.now(timezone.utc)
        trial = Trial(Path(tmp) / "renewal.db", lambda: now)
        buyer = Buyer(ACCOUNT)
        trial.begin(trial.store.create(buyer, "d30", "a"*20, 0))
        assert trial.verify() == "confirmed"
        expiry = trial.store.ledger.account_state(ACCOUNT).expires_at
        now = expiry - timedelta(seconds=30)
        _, login = trial.sessions.issue(ACCOUNT)
        with forward_to_device(trial):
            tap("Подписки")
            enter("TT-" + FeedPairing(trial.sessions).issue(login)["code"])
            find_text("Проверка серверов")
            now = expiry
            trial.begin(trial.store.create(buyer, "d30", "b"*20, 1))
            assert trial.verify() == "confirmed"
            tap("Импортировать")
            rejected("Код недействителен")
        adb("shell", "am", "force-stop", APP)
        launch_preview()
        require_restored_home()
        print("Android rejected the previous paid period and kept the original profile after restart",
              flush=True)


if __name__ == "__main__":
    from shop_browser_check import check

    check_device()
    require_restored_home()
    renewed_during_preview()
    check(on_phone=paired)
