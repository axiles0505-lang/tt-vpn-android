"""Configure generated files on a disposable runner. No changes to the phone target."""
import os
from pathlib import Path
import re
import shutil
import sys


def distinct(path, pattern, replacement):
    new, count = re.subn(pattern, replacement, path.read_text())
    if count != 1:
        raise RuntimeError("Unexpected generated Android host")
    path.write_text(new)


if __name__ == "__main__":
    if (os.getenv("GITHUB_ACTIONS"), os.getenv("TT_PREVIEW"), os.getenv("TT_CI_X64")) != (
            "true", "1", "1"):
        raise RuntimeError("This host is for the isolated CI emulator only")
    sys.path.insert(0, "tool")
    from patch_widget_runtime import pinned_sdk

    app = Path("android/app")
    distinct(app / "build.gradle.kts", r'applicationId = "com\.ttvpn\.platform\.preview\d+"',
             'applicationId = "com.ttvpn.platform.renewalqa"')
    distinct(app / "src/main/AndroidManifest.xml", r'android:label="TT VPN Test \d+"',
             'android:label="TT Renewal QA"')
    # Another reader of the same encrypted file, confined to this QA package.
    activity, = (app / "src/main/kotlin").rglob("MainActivity.kt")
    distinct(activity, r'val profiles = TTProfileStore\(\)',
             'val profiles = TTProfileStore()\n        val otherReader = TTProfileStore()')
    distinct(activity, r'"loadProfiles" -> profiles.load', '''"qaLoad" -> otherReader.load(applicationContext, result)
                    "qaSave", "qaReset" -> otherReader.save(applicationContext,
                        call.arguments as? String, result, resetUnreadable = call.method == "qaReset")
                    "loadProfiles" -> profiles.load''')
    # Same unavailable-counter implementation as the Android preview build.
    target = pinned_sdk() / "android/src/main/kotlin/dev/idy/sing_box_flutter/TTTrafficReader.kt"
    if not target.is_file() or Path("tool/renewal_qa.dart").exists():
        raise RuntimeError("Expected a fresh widget runtime and QA host")
    target.write_text("""package dev.idy.sing_box_flutter
object TTTrafficReader {
    fun read(): Map<String, Long>? = null
    fun stop() {}
}
""")
    shutil.copyfile(Path(__file__).with_name("entry.dart"), "tool/renewal_qa.dart")
