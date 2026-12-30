"""Build the WorkSwarm WebUI extension with manifest.json at the ZIP root."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
try:
    from build_extension import build_extension
finally:
    sys.path.pop(0)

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
    """Build the local import package."""
    return build_extension(PACKAGE, output, "webui.token-insights", FILES)


if __name__ == "__main__":
    print(build(ROOT.parents[1] / "dist"))
