"""Verify an expiry transition with VPN off on the disposable preview only."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from android_smoke import APP, adb, launch_preview, matching_node, tap, tap_node, wait_for
from backup_smoke import (FIXTURE, check_device, enter_password, pick_download,
                          preview_counts, verify_envelope)
from removal_smoke import exact_button, expected_home

FILENAME = "TT-Time.ttvpn"
TARGET = "/sdcard/Download/" + FILENAME
SOON = "До окончания подписки не более 72 часов"
EXPIRED = "Срок подписки истёк"


def build_fixture(directory, expiry):
    qa = Path(__file__).resolve().parent
    cipher = qa.parent / "client/tool/backup/TTBackupCipher.java"
    subprocess.run(["java", "--module", "jdk.compiler/com.sun.tools.javac.Main",
                    "-d", directory, cipher, qa / "ExpiryFixture.java"],
                   check=True, timeout=30)
    data = subprocess.run(["java", "-cp", directory, "ExpiryFixture", str(expiry)],
                          input=FIXTURE.encode("ascii"), stdout=subprocess.PIPE,
                          check=True, timeout=30).stdout
    verify_envelope(data)
    if b"deadline.invalid" in data or b"Deadline QA" in data:
        raise RuntimeError("Unsealed subscription metadata")
    path = Path(directory) / FILENAME
    path.write_bytes(data)
    return path


def approve_source_only(root):
    if preview_counts(root) != ("0", "1", "0", "0"):
        return None
    return exact_button(root, "Восстановить")


def warning_visible(root, expected):
    if matching_node(root, "Deadline QA") is None:
        return None
    for label in (SOON, EXPIRED):
        if (matching_node(root, label) is not None) != (label == expected):
            return None
    return True


def cold_home():
    check_device()
    adb("shell", "am", "force-stop", APP)
    launch_preview()
    wait_for(lambda r: expected_home(r, 2), "two existing offline examples with VPN off")


def exercise():
    # Run last, after removal_smoke has reimported the two demo profiles.
    cold_home()
    if adb("shell", "ls", TARGET, required=False) == TARGET:
        raise RuntimeError("Expected an unused fixture path")
    tap("Настройки")
    # Use the emulator's date without adjusting it or changing Android settings.
    expiry = int(adb("shell", "date", "+%s")) + 120
    with TemporaryDirectory() as directory:
        path = build_fixture(directory, expiry)
        adb("push", str(path), TARGET)
        try:
            if adb("exec-out", "cat", TARGET, raw=True) != path.read_bytes():
                raise RuntimeError("Incomplete transfer")
            adb("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                "-d", "file://" + TARGET)
            tap("Восстановить")
            pick_download(FILENAME)
            enter_password(FIXTURE)
            tap_node(wait_for(approve_source_only, "exact source-only preview"))
            wait_for(lambda r: matching_node(r, "Восстановить", clickable=True)
                     if matching_node(r, "Резервная копия") is not None else None,
                     "settings ready after source restore")
        finally:
            adb("shell", "rm", "-f", TARGET)
    tap("Подписки")
    wait_for(lambda r: warning_visible(r, SOON), "72-hour notice before the deadline")
    pid = adb("shell", "pidof", APP)
    if not pid or int(adb("shell", "date", "+%s")) >= expiry:
        raise RuntimeError("No observation before the deadline")
    # No taps, navigation, relaunch or subscription fetch between observations.
    wait_for(lambda r: warning_visible(r, EXPIRED), "expiry on the open tab", timeout=145)
    if int(adb("shell", "date", "+%s")) < expiry or adb("shell", "pidof", APP) != pid:
        raise RuntimeError("Unexpected time or process change")
    print("Android subscription changed from due soon to expired on the open tab", flush=True)
    adb("shell", "input", "keyevent", "KEYCODE_BACK")
    wait_for(lambda r: expected_home(r, 2), "unchanged demo library after expiry")
    cold_home()
    tap("Подписки")
    wait_for(lambda r: warning_visible(r, EXPIRED), "expired state after cold start")
    print("Android expired source and two demo profiles survived restart with VPN off", flush=True)


if __name__ == "__main__":
    exercise()
