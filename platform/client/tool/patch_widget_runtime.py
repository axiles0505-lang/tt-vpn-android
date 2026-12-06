"""Install the TT widget bridge in the exact pinned SDK checkout used by CI."""
import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urljoin, urlsplit, unquote

ROOT = Path(__file__).resolve().parents[1]
PIN = "ff0da8c226f06208b90f7f8489865917dd2cce7e"


def install():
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
    folder = sdk / "android/src/main/kotlin/dev/idy/sing_box_flutter"
    if not (folder / "NativeRuntime.kt").is_file():
        raise SystemExit("Native SDK layout changed")
    source = ROOT / "tool/widget_runtime/WidgetRuntime.kt"
    dest = folder / "TTWidgetRuntime.kt"
    if dest.exists() and dest.read_bytes() != source.read_bytes():
        raise SystemExit("Refusing to overwrite an unrelated SDK source")
    shutil.copyfile(source, dest)
    print("Installed TT widget bridge into pinned Android SDK")


if __name__ == "__main__":
    install()
