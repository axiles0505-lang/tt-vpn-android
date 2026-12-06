"""Generate isolated Flutter host scaffolding for development CI."""
import argparse
import pathlib
import re
import shutil
import subprocess
import tempfile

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
    s = re.sub(r'applicationId\s*=\s*"[^"]+"', 'applicationId = "com.ttvpn.platform"', s)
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
    s = re.sub(r'android:label="[^"]+"', 'android:label="TT VPN"', s, count=1)
    if 'android.permission.INTERNET' not in s:
        s = s.replace('<application', '<uses-permission android:name="android.permission.INTERNET" />\n    <application', 1)
    # Use TT VPN brand resources instead of the default Flutter launcher.
    s, count = re.subn(r'android:icon="[^"]+"', 'android:icon="@drawable/tt_launcher"', s, count=1)
    if count != 1:
        raise SystemExit("Unexpected Android launcher icon template")
    s = re.sub(r'android:roundIcon="[^"]+"', 'android:roundIcon="@drawable/tt_launcher"', s)
    manifest.write_text(s, encoding="utf-8")
    res = target / "app/src/main/res"
    drawable = res / "drawable"
    adaptive = res / "drawable-v26"
    values = res / "values"
    for folder in (drawable, adaptive, values):
        folder.mkdir(exist_ok=True)
    vector = """<vector xmlns:android="http://schemas.android.com/apk/res/android"
        android:width="108dp" android:height="108dp"
        android:viewportWidth="108" android:viewportHeight="108">
        <path android:fillColor="#FFFFFF"
            android:pathData="M35,35 H59 L55,44 H47 L36,73 H26 L37,44 H31 Z"/>
        <path android:fillColor="#E53935" android:pathData="M59,35 H80 L76,44 H69 L58,73 H48 L59,44 H55 Z"/>
    </vector>"""
    (drawable / "tt_launcher_foreground.xml").write_text(vector, encoding="utf-8")
    legacy = vector.replace('<path android:fillColor="#FFFFFF"',
        '<path android:fillColor="#101114" android:pathData="M0,0 H108 V108 H0 Z"/> <path android:fillColor="#FFFFFF"')
    (drawable / "tt_launcher.xml").write_text(legacy, encoding="utf-8")
    (adaptive / "tt_launcher.xml").write_text("""<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
        <background android:drawable="@color/tt_launcher_background"/>
        <foreground android:drawable="@drawable/tt_launcher_foreground"/>
    </adaptive-icon>""", encoding="utf-8")
    (values / "tt_launcher_colors.xml").write_text(
        '<resources><color name="tt_launcher_background">#101114</color></resources>', encoding="utf-8")
print("Prepared " + args.platform + " host without replacing app sources")
