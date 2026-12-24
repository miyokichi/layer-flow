"""Build a source distribution from an allowlist. Never include a workspace or a user plugin."""

from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

SOURCES = (
    "README.md",
    "pyproject.toml",
    "requirements.txt",
    "Start.bat",
    "Start.command",
    "start.py",
    "launcher.py",
    ".gitignore",
    "layerflow/*.py",
    "layerflow/static/*.js",
    "layerflow/static/*.css",
    "layerflow/static/*.svg",
    "layerflow/static/index.html",
    "layerflow/static/LUCIDE-LICENSE.txt",
    "layerflow/samples/demo.zip",
    "docs/*.md",
    "docs/dashboard.png",
    "docs/tools.png",
    "docs/layerflow.png",
    "docs/settings.png",
    "examples/layerflow.toml",
    "examples/meeting_notes.py",
    "examples/notes.txt",
    "examples/sales_summary.py",
    "tools/build_release.py",
    "tests/*.py",
)


def build() -> Path:
    DIST.mkdir(exist_ok=True)
    package = DIST / "LayerFlow.zip"
    pending = package.with_suffix(".tmp")
    members = set()
    for glob in SOURCES:
        paths = list(ROOT.glob(glob))
        if not paths:
            raise RuntimeError(f"Missing {glob}")
        members.update(paths)
    with zipfile.ZipFile(pending, "w") as archive:
        for path in sorted(members):
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(path)
            key = path.relative_to(ROOT).as_posix()
            if re.search(r"(^|/)(data|demo-data|\.venv|plugins|bronze|silver|\.layerflow)/", key):
                raise ValueError(key)
            info = zipfile.ZipInfo("LayerFlow/" + key, (2026, 12, 24, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (0o100755 if key == "Start.command" else 0o100644) << 16
            archive.writestr(
                info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    with zipfile.ZipFile(pending) as archive:
        if (bad := archive.testzip()) is not None:
            raise ValueError(bad)
        for path in members:
            if archive.read("LayerFlow/" + path.relative_to(ROOT).as_posix()) != path.read_bytes():
                raise ValueError(path)
    pending.replace(package)
    checksum = hashlib.sha256(package.read_bytes()).hexdigest()
    (DIST / "LayerFlow.zip.sha256").write_text(f"{checksum}  LayerFlow.zip\n", encoding="ascii")
    print(f"{package} ({len(members)} files, {package.stat().st_size:,} bytes)\nSHA-256 {checksum}")
    return package


if __name__ == "__main__":
    build()
