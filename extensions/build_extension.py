# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Build reproducible V2 system extension archives from explicit package files."""
from __future__ import annotations

import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def build_extension(
    package: Path,
    output: Path,
    package_id: str,
    files: tuple[str, ...],
    *,
    normalize_text: bool = False,
) -> Path:
    """Validate package identity and keep redirected or undeclared files out."""
    contents = {}
    for name in files:
        path = package / name
        # An absolute path can still traverse a symlink or a directory junction.
        if (Path(name).is_absolute() or ".." in Path(name).parts
                or path.resolve() != path or not path.is_file()):
            raise ValueError(f"Missing or redirected package file: {name}")
        data = path.read_bytes()
        if normalize_text and path.suffix in {".json", ".md", ".py"}:
            data = data.replace(b"\r\n", b"\n")
        contents[name] = data

    manifest = json.loads(contents["manifest.json"])
    metadata = manifest["package"]
    if (manifest["package_type"] != "extension" or metadata["id"] != package_id
            or metadata["domain"] != "agentserver"
            or not re.fullmatch(r"\d+\.\d+\.\d+", metadata["version"])):
        raise ValueError(f"Invalid system extension manifest for {package_id}")

    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{package_id}-{metadata['version']}.zip"
    with ZipFile(target, "w") as archive:
        for name, data in contents.items():
            entry = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    return target
