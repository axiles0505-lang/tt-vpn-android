"""Install the TT widget bridge in the exact pinned SDK checkout used by CI."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urljoin, urlsplit, unquote

ROOT = Path(__file__).resolve().parents[1]
PIN = "ff0da8c226f06208b90f7f8489865917dd2cce7e"


def pinned_sdk():
    package_config = ROOT / ".dart_tool/package_config.json"
    packages = json.loads(package_config.read_text(encoding="utf-8"))["packages"]
    package = next(p for p in packages if p["name"] == "sing_box_flutter")
    resolved = urlsplit(urljoin(package_config.as_uri(), package["rootUri"]))
    if resolved.scheme != "file" or resolved.netloc:
        raise SystemExit("Unexpected SDK package location")
    sdk = Path(unquote(resolved.path)).resolve()
    revision = subprocess.check_output(
        ["git", "-C", str(sdk), "rev-parse", "HEAD"], text=True).strip()
    if revision != PIN:
        raise SystemExit("Widget bridge requires the pinned SDK revision")
    return sdk


def install():
    folder = pinned_sdk() / "android/src/main/kotlin/dev/idy/sing_box_flutter"
    if not (folder / "NativeRuntime.kt").is_file():
        raise SystemExit("Native SDK layout changed")
    source = ROOT / "tool/widget_runtime/WidgetRuntime.kt"
    dest = folder / "TTWidgetRuntime.kt"
    if dest.exists() and dest.read_bytes() != source.read_bytes():
        raise SystemExit("Refusing to overwrite an unrelated SDK source")
    shutil.copyfile(source, dest)
    traffic = ROOT / "tool/widget_runtime/TrafficReader.kt"
    target = folder / "TTTrafficReader.kt"
    if target.exists() and target.read_bytes() != traffic.read_bytes():
        raise SystemExit("Refusing to overwrite an unrelated traffic reader")
    shutil.copyfile(traffic, target)
    print("Installed TT widget and traffic bridges into pinned Android SDK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-always-on", action="store_true")
    args = parser.parse_args()
    if args.check_always_on:
        from always_on_candidate import check_pinned_candidate
        sdk = pinned_sdk()
        folder = sdk / "android/src/main/kotlin/dev/idy/sing_box_flutter"
        manifest = (sdk / "android/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
        if 'android:name="android.net.VpnService.SUPPORTS_ALWAYS_ON" android:value="false"' not in manifest:
            raise SystemExit("Unexpected Always-on capability declaration")
        check_pinned_candidate(folder)
        print("Always-on candidate anchors verified; SDK and manifest unchanged")
    else:
        install()
