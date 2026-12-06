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
    manifest.write_text(s, encoding="utf-8")
print("Prepared " + args.platform + " host without replacing app sources")
