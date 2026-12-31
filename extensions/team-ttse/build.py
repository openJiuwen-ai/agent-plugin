# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Build the V2 AgentServer system extension from its distribution files."""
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
FILES = ("manifest.json", "config.json", "extension.py", "README.md", "README_EN.md")


def build(output: Path) -> Path:
    """Build the local import package."""
    return build_extension(PACKAGE, output, "team-ttse", FILES, normalize_text=True)


if __name__ == "__main__":
    print(build(ROOT.parents[1] / "dist"))
