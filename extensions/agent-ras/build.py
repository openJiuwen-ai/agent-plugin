"""Build a V2 package without tests, local state or bytecode."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
FILES = (
    "manifest.json",
    "extension.py",
    "policy.py",
    "literal.py",
    "prompts/review.md",
    "prompts/semantic.md",
)


def build(output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(ROOT / "package" / name, name)
    return output


if __name__ == "__main__":
    print(build(ROOT.parents[1] / "dist" / "agent-ras-1.0.2.zip"))
