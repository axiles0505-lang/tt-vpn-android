"""Operate actual RemoteViews through the scoped Android 15 host on CI."""
import re
from time import sleep

import android_smoke as phone
from fixture import PROBE

SETTINGS = "com.android.settings"
PROVIDERS = ("TTWidget", "TTCompactWidget")
ON = "TT VPN: туннель запущен, трафик не проверен"
OFF = "TT VPN: отключён"
ERROR = "TT VPN: ошибка"


def create_button(root):
    controls = [n for n in root.iter("node") if n.get("package") == SETTINGS]
    boxes = [n for n in controls if n.get("class") == "android.widget.CheckBox"]
    if (len(boxes) != 1 or boxes[0].get("checked") != "false"
            or "TT Loopback Probe" not in boxes[0].get("text", "")):
        return None
    if not any(n.get("text", "").casefold() == "create widget and allow access?" for n in controls):
        return None
    buttons = [n for n in controls if n.get("class") == "android.widget.Button"
               and n.get("resource-id") == "android:id/button1" and n.get("text", "").casefold() == "create"
               and n.get("clickable") == n.get("enabled") == "true"]
    return buttons[0] if len(buttons) == 1 else None


def pair(root, allowed):
    # The host labels the two slots, but only the clickable views supplied
    # by TT VPN inside them may signal state or receive the tap.
    found = []
    for provider in PROVIDERS:
        slots = [n for n in root.iter("node") if n.get("package") == PROBE
                 and n.get("content-desc") == provider]
        if len(slots) != 1:
            return None
        actions = [n for n in slots[0].iter("node")
                   if n.get("package") in (phone.APP, PROBE)
                   and n.get("clickable") == n.get("enabled") == "true"
                   and n.get("content-desc", "").startswith("TT VPN: ")]
        if len(actions) != 1 or actions[0].get("content-desc") not in allowed:
            return None
        found.append(actions[0])
    if found[0].get("content-desc") != found[1].get("content-desc") or found[0] is found[1]:
        return None
    return found


def focused(package, activity):
    current = [line for line in phone.adb("shell", "dumpsys", "window").splitlines()
               if line.lstrip().startswith("mCurrentFocus=")]
    prefix = re.escape(package)
    if len(current) != 1 or not re.search(
            r"\bu0 " + prefix + "/(?:" + prefix + r")?\." + activity + r"\}", current[0]):
        raise RuntimeError("Unexpected focus during widget check")


def click(node):
    x, y = phone.node_center(node)
    phone.adb("shell", "input", "tap", str(x), str(y))
    sleep(1)


def show():
    phone.adb("shell", "am", "start", "-n", PROBE + "/.Widgets", "--es", "preview", phone.APP)


def bind():
    show()
    for provider in PROVIDERS:
        seen = set()

        def select(root):
            for n in root.iter("node"):
                if n.get("package") == SETTINGS:
                    seen.add("settings")
                    if "TT Loopback Probe" in n.get("text", ""):
                        seen.add("label")
                    if n.get("class") == "android.widget.CheckBox":
                        seen.add("checkbox")
                    if n.get("text", "").casefold() == "create":
                        seen.add("create")
                    if n.get("text", "").casefold() == "create widget and allow access?":
                        seen.add("title")
            return create_button(root)
        try:
            button = phone.wait_for(select, "single widget consent for " + provider, timeout=20)
        except RuntimeError:
            print("Widget consent controls", sorted(seen), flush=True)
            raise
        focused(SETTINGS, "AllowBindAppWidgetActivity")
        click(button)
        print("Widget binding confirmed", provider, flush=True)


def controls(*allowed):
    seen = set()

    def select(root):
        for n in root.iter("node"):
            desc = n.get("content-desc", "")
            if desc in (*PROVIDERS, ON, OFF, ERROR):
                seen.add(desc)
            elif desc.startswith("TT VPN: "):
                seen.add("other status")
        return pair(root, allowed)
    try:
        result = phone.wait_for(select, "two widgets in agreement", timeout=24)
    except RuntimeError:
        print("Widget fixed markers", sorted(seen), flush=True)
        raise
    focused(PROBE, "Widgets")
    return result
