"""Generate isolated Flutter host scaffolding for development CI."""
import argparse
import os
import base64
import pathlib
import re
import shutil
import subprocess
import tempfile
from android_widget import install_widget

ROOT = pathlib.Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("platform", choices=["android", "windows", "linux"])
args = parser.parse_args()
target = ROOT / args.platform
if target.exists():
    raise SystemExit(f"Refusing to overwrite existing host: {target}")

with tempfile.TemporaryDirectory() as temp:
    scaffold = pathlib.Path(temp) / "tt_vpn"
    subprocess.run(
        ["flutter", "create", "--no-pub", "--platforms", args.platform,
         "--org", "com.ttvpn", "--project-name", "tt_vpn", str(scaffold)],
        check=True, shell=False if shutil.which("flutter") and
        not str(shutil.which("flutter")).lower().endswith(".bat") else True,
    )
    shutil.copytree(scaffold / args.platform, target)
    if not (ROOT / ".metadata").exists():
        shutil.copy2(scaffold / ".metadata", ROOT / ".metadata")

if args.platform == "android":
    preview = os.environ.get("TT_PREVIEW") == "1"
    # Every unsigned preview slot gets a distinct package. GitHub runners
    # create disposable developer certificates, so reusing one package name
    # would turn a later test APK into an unsafe, uninstall-first update.
    app_id = "com.ttvpn.platform.preview49" if preview else "com.ttvpn.platform"
    app_label = "TT VPN Test 49" if preview else "TT VPN"
    settings = target / "settings.gradle.kts"
    s = settings.read_text(encoding="utf-8")
    s, count = re.subn(
        r'(id\("com.android.application"\) version ")[^"]+(")',
        r'\g<1>9.1.0\2', s)
    if count != 1:
        raise SystemExit("Unexpected Android Gradle settings template")
    s, count = re.subn(
        r'(id\("org.jetbrains.kotlin.android"\) version ")[^"]+(")',
        r'\g<1>2.4.0\2', s)
    if count != 1:
        raise SystemExit("Unexpected Kotlin settings template")
    settings.write_text(s, encoding="utf-8")
    app = target / "app/build.gradle.kts"
    s = app.read_text(encoding="utf-8")
    s = re.sub(r'^\s*id\("(?:kotlin-android|org.jetbrains.kotlin.android)"\)\s*$', '', s, flags=re.M)
    s = re.sub(r'compileSdk\s*=\s*[^\n]+', 'compileSdk = 36', s)
    s = re.sub(r'ndkVersion\s*=\s*[^\n]+', 'ndkVersion = "28.2.13676358"', s)
    s = re.sub(r'minSdk\s*=\s*[^\n]+', 'minSdk = 24', s)
    s = re.sub(r'targetSdk\s*=\s*[^\n]+', 'targetSdk = 36', s)
    s = re.sub(r'applicationId\s*=\s*"[^"]+"', f'applicationId = "{app_id}"', s)
    # Keep one ABI per APK. Use the runner's native ABI only for the
    # explicit emulator build, never for a phone or production host.
    abi = '"arm64-v8a"'
    if preview:
        abi = 'if (System.getenv("TT_CI_X64") == "1") "x86_64" else "arm64-v8a"'
    ndk = 'ndk { abiFilters.clear(); abiFilters.add(' + abi + ') }'
    s, count = re.subn(r'(\bdefaultConfig\s*\{)', r'\1\n        ' + ndk, s, count=1)
    if count != 1:
        raise SystemExit("Unexpected Android defaultConfig template")
    s = re.sub(r'JavaVersion.VERSION_\d+', 'JavaVersion.VERSION_17', s)
    s = re.sub(r'(?m)^\s*kotlinOptions\s*\{[^}]*\}', '', s)
    if 'kotlin {' not in s:
        s += '\nkotlin { compilerOptions { jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17 } }\n'
    app.write_text(s, encoding="utf-8")
    props = target / "gradle.properties"
    s = props.read_text(encoding="utf-8")
    for flag in ["android.newDsl", "android.builtInKotlin"]:
        s = re.sub(r'(?m)^' + re.escape(flag) + r'=.*\n?', '', s)
        s += '\n' + flag + '=false\n'
    props.write_text(s, encoding="utf-8")
    wrapper = target / "gradle/wrapper/gradle-wrapper.properties"
    s = wrapper.read_text(encoding="utf-8")
    s = re.sub(r'gradle-[\d.]+-(?:bin|all)\.zip', 'gradle-9.3.1-all.zip', s)
    wrapper.write_text(s, encoding="utf-8")
    manifest = target / "app/src/main/AndroidManifest.xml"
    s = manifest.read_text(encoding="utf-8")
    s = re.sub(r'android:label="[^"]+"', f'android:label="{app_label}"', s, count=1)
    if 'android.permission.INTERNET' not in s:
        s = s.replace('<application', '<uses-permission android:name="android.permission.INTERNET" />\n    <application', 1)
    # Use TT VPN brand resources instead of the default Flutter launcher.
    s, count = re.subn(r'android:icon="[^"]+"', 'android:icon="@drawable/tt_launcher"', s, count=1)
    if count != 1:
        raise SystemExit("Unexpected Android launcher icon template")
    s = re.sub(r'android:roundIcon="[^"]+"', 'android:roundIcon="@drawable/tt_launcher"', s)
    if 'android.permission.CAMERA' not in s:
        s = s.replace('<application', '<uses-permission android:name="android.permission.CAMERA" />\n    <uses-feature android:name="android.hardware.camera" android:required="false" />\n    <application', 1)
    s = s.replace("<application", '<application android:allowBackup="false" android:usesCleartextTraffic="false"', 1)
    manifest.write_text(s, encoding="utf-8")
    res = target / "app/src/main/res"
    bitmap = res / "drawable-nodpi"
    adaptive = res / "drawable-v26"
    for folder in (bitmap, adaptive):
        folder.mkdir(exist_ok=True)
    source = (ROOT / "lib/brand_art.dart").read_text(encoding="utf-8")
    match = re.search(r"const brandArtworkBase64 = '([A-Za-z0-9+/=]+)';", source)
    if not match:
        raise SystemExit("Approved TT artwork is missing")
    artwork = base64.b64decode(match.group(1), validate=True)
    if artwork[:4] != b"RIFF" or artwork[8:12] != b"WEBP":
        raise SystemExit("Invalid TT artwork")
    (bitmap / "tt_launcher_art.webp").write_bytes(artwork)
    (bitmap / "tt_launcher.xml").write_text("""<bitmap xmlns:android="http://schemas.android.com/apk/res/android"
        android:src="@drawable/tt_launcher_art" android:gravity="fill"/>""", encoding="utf-8")
    (adaptive / "tt_launcher.xml").write_text("""<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
        <background android:drawable="@android:color/black"/>
        <foreground>
            <inset android:drawable="@drawable/tt_launcher_art" android:inset="12dp"/>
        </foreground>
    </adaptive-icon>""", encoding="utf-8")
    install_widget(target)
print("Prepared " + args.platform + " host without replacing app sources")
