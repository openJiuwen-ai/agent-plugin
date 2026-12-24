"""Build the WorkSwarm WebUI extension with manifest.json at the ZIP root."""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGE = ROOT / "package"
FILES = (
    "manifest.json",
    "insights/__init__.py",
    "insights/extension.py",
    "insights/transport.py",
    "insights/usage.py",
    "assets/index.html",
    "assets/app.js",
    "assets/details.js",
    "assets/style.css",
    "assets/icon.png",
)


def build(output: Path) -> Path:
    """Include only the runtime files, independent of untracked local state."""
    contents = {}
    for name in FILES:
        path = PACKAGE / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or redirected package file: {name}")
        contents[name] = path.read_bytes()

    manifest = json.loads(contents["manifest.json"])
    package = manifest["package"]
    if (manifest["package_type"] != "extension" or package["id"] != "webui.token-insights"
            or not re.fullmatch(r"\d+\.\d+\.\d+", package["version"])):
        raise ValueError("Invalid Token Insights extension manifest")

    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{package['id']}-{package['version']}.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for name, data in contents.items():
            entry = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    return target


if __name__ == "__main__":
    print(build(ROOT.parents[1] / "dist"))
