"""Choose and validate document folders on the machine running LayerFlow."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath

from .models import Browse, Locations
from .paths import (
    INVALID,
    RESERVED,
    Problem,
    Workspace,
    clean_root,
    drive_root,
    entry_linked,
    linked,
    overlap,
)
from .publish import Publisher
from .store import Store, identifier

PAGE = 150
DEMO_SHARE = "共有サンプル"
DEMO_FOLDERS = {"bronze": "部門資料", "silver": "変換結果"}


def valid_windows_path(value: str) -> bool:
    """Require a drive or a complete UNC server/share. Exclude device namespaces."""
    normalized = value.replace("/", "\\")
    if normalized.startswith(("\\\\?\\", "\\\\.\\", "\\\\\\")):
        return False
    path = PureWindowsPath(normalized)
    if not path.is_absolute():
        return False
    if not re.fullmatch(r"[A-Za-z]:", path.drive) and not re.fullmatch(
        r"\\\\[^\\/:*?\"<>|]+\\[^\\/:*?\"<>|]+", path.drive
    ):
        return False
    if path.drive.startswith("\\\\") and any(
        not item or INVALID.search(item) or item.endswith((" ", "."))
        for item in path.drive[2:].split("\\")
    ):
        return False
    return all(
        not INVALID.search(part) and not RESERVED.fullmatch(part) and not part.endswith((" ", "."))
        for part in path.parts[1:]
    )


def _drives() -> list[str]:
    if os.name != "nt":
        return ["/"]
    if hasattr(os, "listdrives"):
        return os.listdrives()
    import ctypes

    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [f"{chr(65 + i)}:\\" for i in range(26) if mask & (1 << i)]


def _readable(path: Path, name: str):
    try:
        if linked(path) or not path.is_dir():
            raise Problem(f"{name} が見つかりません。接続とフォルダのパスを確認してください。", 503)
        with os.scandir(path) as entries:
            next(entries, None)
    except OSError:
        raise Problem(f"{name} を開けません。接続と読み取り権限を確認してください。", 503) from None


def _probe(path: Path):
    """Exercise creation, rename and deletion on the actual output volume."""
    try:
        with tempfile.TemporaryDirectory(dir=path, prefix=".layerflow-check-") as scratch:
            start = Path(scratch) / "check"
            start.mkdir()
            (start / "probe").write_bytes(b"LayerFlow")
            start.rename(Path(scratch) / "done")
    except OSError:
        raise Problem(
            "Silver に書き込めません。作成・名前変更・削除の権限を確認してください。", 403
        ) from None


def _same_tree(a: Path, b: Path) -> bool:
    """Also detect an alias of a mounted directory at a different mount point."""
    if overlap(a, b):
        return True
    for root, other in ((a, b), (b, a)):
        try:
            info = root.stat()
        except FileNotFoundError:
            continue
        if info.st_ino:
            for ancestor in (other, *other.parents):
                try:
                    if os.path.samestat(info, ancestor.stat()):
                        return True
                except (OSError, ValueError):
                    continue
    return False


@dataclass(frozen=True)
class Proposal:
    workspace: Workspace
    create_silver: bool
    repair_silver: bool = False

    def public(self) -> dict:
        return {
            "bronze": str(self.workspace.bronze),
            "silver": str(self.workspace.silver),
            "bronze_read_only": self.workspace.bronze_read_only,
            "create_silver": self.create_silver,
            "repair_silver": self.repair_silver,
        }


class Folders:
    """Browsing is a local GUI privilege, never exposed to MCP or arbitrary preview paths."""

    def __init__(self, ws: Workspace, db: Store, *, limited: bool):
        self.ws = ws
        self.db = db
        self.limited = limited

    def _allowed(self, path: Path, layer: str, *, browsing=False) -> bool:
        if any(part.casefold() == ".layerflow-work" for part in path.parts):
            return False
        if not self.limited:
            return True
        home = self.ws.home
        if browsing and path in (home, home / DEMO_SHARE):
            return True
        return any(
            path.is_relative_to(root) for root in (home / layer, home / DEMO_SHARE / DEMO_FOLDERS[layer])
        )

    def _parse(self, value: str, layer: str, *, browsing=False) -> Path:
        value = value.strip()
        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        if not value or ".." in Path(value).parts:
            raise Problem("フォルダの絶対パスを入力してください。")
        if os.name == "nt" and not valid_windows_path(value):
            raise Problem(r"ドライブ名を含む絶対パスか、\\サーバー\共有名 の形式で指定してください。")
        if not Path(value).is_absolute():
            if value.startswith(("\\", "smb:")) or re.match(r"^[A-Za-z]:", value):
                raise Problem(
                    "この環境では OS で共有フォルダをマウントし、その絶対パスを指定してください。"
                )
            raise Problem("フォルダの絶対パスを入力してください。")
        path = clean_root(self.ws.home, value)
        if any(part.casefold() == ".layerflow-work" for part in path.parts):
            raise Problem("Silver の管理領域は指定できません。", 403)
        if not self._allowed(path, layer, browsing=browsing):
            raise Problem("デモでは「参照」からサンプル用のフォルダを選んでください。", 403)
        try:
            if self.limited:
                # Check every segment before any filesystem operation outside the demo.
                current = self.ws.home
                for part in path.relative_to(current).parts:
                    current = current / part
                    if linked(current):
                        raise Problem("デモ環境のリンクは開けません。", 403)
            if linked(path):
                raise Problem("リンクは指定できません。実際のフォルダを選んでください。")
            resolved = path.resolve()
            if not self._allowed(resolved, layer, browsing=browsing):
                raise Problem("デモではサンプル用のフォルダを選んでください。", 403)
            return resolved
        except (OSError, RuntimeError, ValueError):
            raise Problem(
                "フォルダに接続できません。場所とアクセス権を確認してください。", 503
            ) from None

    def info(self) -> dict:
        defaults = Workspace.defaults(self.ws.home)
        if self.limited:
            defaults = replace(
                defaults,
                bronze=self.ws.home / "bronze",
                silver=self.ws.home / "silver",
                bronze_read_only=False,
            )
        return {
            "revision": self.ws.revision,
            "bronze_read_only": self.ws.bronze_read_only,
            "limited": self.limited,
            "windows": os.name == "nt",
            "customized": self.ws.customized,
            "defaults": {
                "bronze": str(defaults.bronze),
                "silver": str(defaults.silver),
                "bronze_read_only": defaults.bronze_read_only,
            },
        }

    def _shortcuts(self, layer: str) -> list[dict]:
        if self.limited:
            links = {
                self.ws.home / DEMO_SHARE / DEMO_FOLDERS[layer]: "共有サンプル",
                self.ws.home / layer: "標準フォルダ",
            }
        else:
            links = {
                getattr(self.ws, layer): "使用中の場所",
                self.ws.home: "ワークスペース",
                Path.home(): "ホーム",
            }
            links.update({Path(drive): drive for drive in _drives()})
            if os.name != "nt":
                for path in ("/Volumes", "/mnt", "/media", f"/run/media/{Path.home().name}"):
                    if Path(path).is_dir():
                        links[Path(path)] = Path(path).name
        return [{"path": str(path), "name": label} for path, label in links.items()]

    def browse(self, request: Browse) -> dict:
        if not request.path:
            shortcuts = self._shortcuts(request.layer)
            return {
                "path": "",
                "parent": "",
                "directories": shortcuts,
                "total": len(shortcuts),
                "selectable": False,
                "offset": 0,
            }
        here = self._parse(request.path, request.layer, browsing=True)
        _readable(here, "フォルダ")
        children = []
        with os.scandir(here) as entries:
            for entry in entries:
                if entry.name.startswith(".") or not self._allowed(
                    Path(entry.path), request.layer, browsing=True
                ):
                    continue
                try:
                    entry.name.encode("utf-8")
                    if entry.is_dir(follow_symlinks=False) and not entry_linked(entry):
                        children.append({"name": entry.name, "path": entry.path})
                except (OSError, UnicodeError):
                    continue
        children.sort(key=lambda x: x["name"].casefold())
        parent = here.parent
        return {
            "path": str(here),
            "parent": str(parent)
            if parent != here and self._allowed(parent, request.layer, browsing=True)
            else "",
            "selectable": self._allowed(here, request.layer)
            and not drive_root(here)
            and here != self.ws.home
            and not any(overlap(here, p) for p in (self.ws.plugins, self.ws.state)),
            "directories": children[request.offset : request.offset + PAGE],
            "total": len(children),
            "offset": request.offset,
        }

    def validate(self, data: Locations, *, apply: bool = False) -> Proposal:
        if data.revision != self.ws.revision:
            raise Problem("別の画面で保存先が変更されました。再読み込みしてからお試しください。", 409)
        self.db.require_current()
        bronze = self._parse(data.bronze, "bronze")
        silver = self._parse(data.silver, "silver")
        draft = replace(
            self.ws,
            bronze=bronze,
            silver=silver,
            bronze_read_only=data.bronze_read_only,
            revision=identifier(),
        )
        draft.validate_layout()
        _readable(bronze, "Bronze")
        if not data.bronze_read_only and not os.access(bronze, os.W_OK):
            raise Problem(
                "Bronze に追加する権限がありません。「読み取り専用」をオンにしてください。", 403
            )
        if _same_tree(bronze, silver) or any(
            _same_tree(root, private)
            for root in (bronze, silver)
            for private in (draft.plugins, draft.state)
        ):
            raise Problem("Bronze、Silver、管理用フォルダは同じ場所や親子関係にできません。")
        if silver != self.ws.silver and overlap(silver, self.ws.bronze):
            raise Problem("現在の Bronze と重なる場所には出力できません。別の Silver を選んでください。")
        try:
            silver.stat()
            create = False
        except FileNotFoundError:
            if self.limited:
                raise Problem(
                    "デモでは「参照」で既存のサンプル用フォルダを選んでください。", 403
                ) from None
            if not silver.name or silver == Path(silver.anchor):
                raise Problem("共有フォルダが見つかりません。共有名と接続を確認してください。") from None
            _readable(silver.parent, "Silver の親フォルダ")
            if not os.access(silver.parent, os.W_OK | os.X_OK):
                raise Problem("Silver の親フォルダに作成する権限がありません。", 403) from None
            create = True
            if apply:
                if not data.create_silver:
                    raise Problem(
                        "Silver が見つかりません。新規作成する場所を再確認してください。", 409
                    ) from None
                silver.mkdir()
        if apply and data.create_silver and not create:
            raise Problem("既に同名のフォルダがあります。保存先をもう一度確認してください。", 409)
        repair = False
        if not create or apply:
            _readable(silver, "Silver")
            pub = Publisher(silver, self.db, canonical=True)
            pub.check_owner()
            repair = (
                not create and self.ws.silver == silver and not (pub.work / "workspace-id").is_file()
            )
            if apply and data.repair_silver != repair:
                raise Problem("Silver の管理状態が変わりました。もう一度接続先を確認してください。", 409)
            _probe(silver)
            if pub.work.is_dir():
                try:
                    _probe(pub.work)
                except Problem:
                    raise Problem(
                        "Silver 内の作業用フォルダ .layerflow-work に書き込めません。権限を確認してください。",
                        403,
                    ) from None
            if apply:
                pub.prepare()
        defaults = Workspace.defaults(draft.home)
        custom = (bronze, silver, draft.bronze_read_only) != (
            defaults.bronze,
            defaults.silver,
            defaults.bronze_read_only,
        )
        return Proposal(replace(draft, customized=custom), create, repair)
