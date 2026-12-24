"""Document roots, path constraints, and safe file enumeration."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import tomllib
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

MAX_INPUT = 128 * 1024 * 1024
MAX_OUTPUT = 512 * 1024 * 1024
TEXT_FORMATS = {".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".xml", ".yaml", ".yml", ".log"}
RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(\..*)?$", re.IGNORECASE)
INVALID = re.compile(r'[<>:"\\|?*\x00-\x1f\x7f]')


class Problem(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def relative(value: str, *, allow_empty: bool = True) -> str:
    """Validate before joining. The same rules work on POSIX and Windows."""
    if value == "" and allow_empty:
        return ""
    for item in value.split("/"):
        if (
            not item
            or item.startswith((".", "~$"))
            or item.endswith((" ", "."))
            or INVALID.search(item)
            or RESERVED.fullmatch(item)
            or len(item.encode("utf-8")) > 255
        ):
            raise Problem("ファイル名または相対パスが不正です。区切りには / を使ってください。")
    if len(value) > 1500:
        raise Problem("フォルダの階層が深すぎます。")
    return value


def linked(path: Path) -> bool:
    if path.is_symlink():
        return True
    if os.name == "nt" and path.exists():
        return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def entry_linked(entry: os.DirEntry) -> bool:
    """Use the directory record already received over SMB where possible."""
    if entry.is_symlink():
        return True
    if os.name == "nt":
        return bool(
            entry.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
    return False


def check_root(path: Path, name: str):
    """Catch a folder or parent replaced by a symlink after the user chose it."""
    try:
        if linked(path) or path.resolve(strict=True) != path or not path.is_dir():
            raise Problem(f"{name} の場所が変わりました。設定で実際のフォルダを選んでください。", 503)
    except (OSError, RuntimeError):
        raise Problem(
            f"{name} に接続できません。フォルダの場所と権限を確認してください。", 503
        ) from None


def inside(base: Path, value: str, *, create_parents: bool = False) -> Path:
    result = base
    if linked(base) or not base.is_dir():
        raise Problem("保存先フォルダを確認してください。リンクは使用できません。")
    parts = relative(value, allow_empty=False).split("/")
    for i, part in enumerate(parts):
        result = result / part
        if linked(result):
            raise Problem("リンクを含むパスは使用できません。")
        if i < len(parts) - 1:
            if create_parents:
                result.mkdir(exist_ok=True)
            if result.exists() and not result.is_dir():
                raise Problem("同名のファイルがあるため、フォルダを開けません。")
    return result


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_info(path: Path, base: Path, info: os.stat_result | None = None) -> dict:
    info = info if info is not None else path.stat()
    return {
        "path": path.relative_to(base).as_posix(),
        "size": info.st_size,
        "mtime_ns": str(info.st_mtime_ns),
        "modified": datetime.fromtimestamp(info.st_mtime, UTC).isoformat(timespec="milliseconds"),
    }


def location_record(db: sqlite3.Connection) -> dict:
    row = db.execute("SELECT value FROM settings WHERE key='locations'").fetchone()
    return json.loads(row[0]) if row else {}


def overlap(first: Path, second: Path) -> bool:
    return first.is_relative_to(second) or second.is_relative_to(first)


def drive_root(path: Path) -> bool:
    # A Windows UNC share root already names a single share. A drive root
    # (C:\) is far too broad. A mapped share resolves to its UNC path on Windows.
    if path != Path(path.anchor) or path.drive.startswith("\\\\"):
        return False
    if os.name == "nt":
        import ctypes

        # DRIVE_REMOTE = 4. Some SMB providers preserve mapped drive letters.
        return ctypes.windll.kernel32.GetDriveTypeW(str(path)) != 4
    return True


def clean_root(root: Path, value: str) -> Path:
    """Resolve relative preferences without contacting a network server at startup."""
    if not isinstance(value, str) or not value.strip() or re.search(r"[\x00-\x1f\x7f]", value):
        raise Problem("フォルダのパスを確認してください。")
    if os.name != "nt" and (value.startswith(("\\", "//")) or re.match(r"^[a-zA-Z]:", value)):
        raise Problem("この OS では共有フォルダをマウントし、その絶対パスを指定してください。")
    if "://" in value:
        raise Problem("URL は使用できません。OS から開けるフォルダを指定してください。")
    path = Path(value).expanduser()
    if os.name == "nt" and (path.drive or path.root) and not path.is_absolute():
        raise Problem("ドライブ名を含む絶対パスか、共有名まで含む UNC パスを指定してください。")
    return Path(os.path.abspath(root / path))


@dataclass(frozen=True)
class Workspace:
    home: Path
    bronze: Path
    silver: Path
    plugins: Path
    state: Path
    timeout: int
    bronze_read_only: bool = False
    revision: str = "initial"
    customized: bool = False

    def portable(self, path: Path) -> str:
        return path.relative_to(self.home).as_posix() if path.is_relative_to(self.home) else str(path)

    @property
    def scope(self) -> str:
        # Moving a self-contained workspace preserves its index. Two external
        # paths with the same relative file names must never share an index.
        pair = [os.path.normcase(self.portable(p)) for p in (self.bronze, self.silver)]
        return hashlib.sha256(json.dumps(pair).encode("utf-8")).hexdigest()

    def validate_layout(self, *, probe_drives: bool = True):
        paths = [self.bronze, self.silver, self.plugins, self.state]
        for index, path in enumerate(paths):
            if probe_drives and drive_root(path):
                raise Problem(f"ディスク全体は指定できません。資料用のフォルダを選んでください。{path}")
            if any(overlap(path, other) for other in paths[:index]):
                raise Problem(
                    "Bronze、Silver、plugins、管理用フォルダは同じ場所や親子関係にできません。"
                )

    @classmethod
    def defaults(cls, root: Path) -> Workspace:
        config = root / "layerflow.toml"
        options = {}
        if config.is_file():
            with config.open("rb") as stream:
                options = tomllib.load(stream)
        timeout = options.get("timeout_seconds", 180)
        if type(timeout) is not int or not 5 <= timeout <= 3600:
            raise Problem("timeout_seconds は 5〜3600 秒で設定してください。")
        bronze = clean_root(root, options.get("bronze", "bronze"))
        read_only = options.get("bronze_read_only", not bronze.is_relative_to(root))
        if type(read_only) is not bool:
            raise Problem("bronze_read_only は true または false で指定してください。")
        return cls(
            root,
            bronze,
            clean_root(root, options.get("silver", "silver")),
            root / "plugins",
            root / ".layerflow",
            timeout,
            read_only,
        )

    @classmethod
    def open(cls, home: str | Path, *, platform_only: bool = False) -> Workspace:
        root = Path(home).expanduser().resolve()
        root.mkdir(exist_ok=True, parents=True)
        ws = cls.defaults(root)
        for path in (ws.plugins, ws.state):
            if linked(path):
                raise Problem("管理用フォルダにはリンクを使用できません。")
            path.mkdir(exist_ok=True)
        index = ws.state / "index.sqlite3"
        if index.is_file():
            db = sqlite3.connect(index, timeout=15)
            try:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone():
                    saved = location_record(db)
                    if saved:
                        ws = replace(ws, revision=saved["revision"])
                        if "bronze" in saved:
                            ws = replace(
                                ws,
                                bronze=clean_root(root, saved["bronze"]),
                                silver=clean_root(root, saved["silver"]),
                                bronze_read_only=saved["bronze_read_only"],
                                customized=True,
                            )
            finally:
                db.close()
        # Metadata requests need the pair of path names for scope, even when
        # network shares (including mapped Windows drives) are unreachable.
        ws.validate_layout(probe_drives=not platform_only)
        if platform_only:
            return ws
        # Never recreate an external folder after a network disconnection.
        if not ws.customized:
            for path in (ws.bronze, ws.silver):
                if not path.is_relative_to(root):
                    continue
                if linked(path) or not path.resolve().is_relative_to(root):
                    raise Problem("リンクを含む保存先は使用できません。")
                path.mkdir(parents=True, exist_ok=True)
        return ws

    def require_additions(self):
        if self.bronze_read_only:
            raise Problem("Bronze は読み取り専用です。アプリからは資料やフォルダを追加できません。", 403)
        self.check_bronze()

    def check_bronze(self):
        if self.customized:
            check_root(self.bronze, "Bronze")
        elif linked(self.bronze) or not self.bronze.is_dir():
            raise Problem("Bronze フォルダに接続できません。保存先を確認してください。", 503)

    def inventory(self) -> tuple[list[dict], list[str], list[str]]:
        """Ignore hidden/temporary entries, symlinks, and unsupported paths."""
        self.check_bronze()
        files, folders, warnings = [], [], []

        def scan(current: Path, parent: str = ""):
            try:
                with os.scandir(current) as entries:
                    for entry in entries:
                        if entry.name.startswith((".", "~$")):
                            continue
                        path = Path(entry.path)
                        rel = parent + entry.name
                        try:
                            relative(entry.name)
                            if len(rel) > 1500:
                                raise Problem("フォルダの階層が深すぎます。")
                            if entry_linked(entry):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                folders.append(rel)
                                scan(path, rel + "/")
                            elif entry.is_file(follow_symlinks=False) and path.suffix.lower() not in (
                                ".tmp",
                                ".part",
                                ".crdownload",
                                ".download",
                            ):
                                files.append(
                                    file_info(path, self.bronze, entry.stat(follow_symlinks=False))
                                )
                        except (OSError, Problem, ValueError, OverflowError):
                            if len(warnings) < 20:
                                display = rel.encode("utf-8", errors="replace").decode("utf-8")
                                warnings.append(f"読み込めない項目を除外しました。{display}")
            except OSError:
                if current == self.bronze:
                    raise Problem(
                        "Bronze に接続できません。読み取り権限と接続を確認してください。", 503
                    ) from None
                warnings.append(f"フォルダを参照できません。{current.relative_to(self.bronze)}")

        scan(self.bronze)
        files.sort(key=lambda f: f["path"].casefold())
        return files, sorted(folders, key=str.casefold), warnings[:20]

    def add(self, path: str, stream: BinaryIO) -> dict:
        """Stage the upload inside Bronze and publish without replacing existing originals."""
        self.require_additions()
        target = inside(self.bronze, path, create_parents=True)
        if target.exists():
            raise Problem(f"同名の原本があるため追加しませんでした。{path}", 409)
        if target.suffix.lower() in {".tmp", ".part", ".crdownload", ".download"}:
            raise Problem("ダウンロード中・一時ファイルは追加できません。")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, prefix=".upload-") as dst:
            temp = Path(dst.name)
            try:
                while block := stream.read(1024 * 1024):
                    if dst.tell() + len(block) > MAX_INPUT:
                        raise Problem("1 ファイルの上限は 128 MiB です。", 413)
                    dst.write(block)
            except BaseException:
                dst.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            try:
                os.link(temp, target)
            except FileExistsError:
                raise
            except OSError:
                # FAT and some shared folders have no hard link support.
                with target.open("xb") as dst, temp.open("rb") as src:
                    try:
                        shutil.copyfileobj(src, dst)
                    except OSError:
                        dst.close()
                        target.unlink(missing_ok=True)
                        raise
        except FileExistsError:
            raise Problem(f"同名の原本があるため追加しませんでした。{path}", 409) from None
        finally:
            temp.unlink(missing_ok=True)
        return file_info(target, self.bronze)
