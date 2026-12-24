"""Choose and validate document folders on the machine running LayerFlow."""

from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath

from .models import Browse, FolderPreset, Locations, folded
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
            "presets": self.presets(),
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

    def presets(self) -> list[dict]:
        """List local metadata only. An unavailable share must never block switching."""
        rows = []
        for row in self.db.folder_presets():
            for layer in ("bronze", "silver"):
                if row[layer] is not None:
                    path = clean_root(self.ws.home, row[layer])
                    if not self._allowed(path, layer):
                        break
                    row[layer] = str(path)
            else:
                rows.append(row)
        return rows

    def preset(self, key: str, etag: str) -> dict:
        entry = next((p for p in self.presets() if p["id"] == key), None)
        if not entry:
            raise Problem("フォルダの登録が見つかりません。一覧を更新してください。", 404)
        if entry["etag"] != etag:
            raise Problem("登録内容が変更されました。再読み込みして選び直してください。", 409)
        return entry

    def save_preset(self, data: FolderPreset, key: str | None = None, etag: str = "") -> dict:
        self.db.require_current()
        old = self.preset(key, etag) if key is not None else None
        if old and old["kind"] != data.kind:
            raise Problem("種類を変更する場合は新しく登録してください。")
        entries = [p for p in self.presets() if p["id"] != key]
        if any(p["kind"] == data.kind and folded(p["name"]) == folded(data.name) for p in entries):
            raise Problem("この名前はすでに登録されています。別の登録名を入力してください。", 409)

        # Renaming an offline bookmark must not require network access.
        rename = old and all(
            old[k] == getattr(data, k) for k in ("bronze", "silver", "bronze_read_only")
        )

        def root(layer: str) -> Path | None:
            path = getattr(data, layer)
            if path is None:
                return None
            return Path(path) if rename else self._parse(path, layer)

        bronze, silver = root("bronze"), root("silver")
        if not rename:
            for entry in entries:
                if (
                    entry["kind"] == data.kind
                    and entry["bronze_read_only"] == data.bronze_read_only
                    and (bronze is None or Path(entry["bronze"]) == bronze)
                    and (silver is None or Path(entry["silver"]) == silver)
                ):
                    raise Problem(f"同じ設定が「{entry['name']}」として登録済みです。", 409)
            self._check_paths(bronze, silver, data.bronze_read_only, entries)
            if silver is not None:
                self._check_silver(silver)

        item = data.model_copy(
            update={
                "bronze": self.ws.portable(bronze) if bronze is not None else None,
                "silver": self.ws.portable(silver) if silver is not None else None,
            }
        )
        return {"id": self.db.save_preset(item, key, etag)}

    def delete_preset(self, key: str, etag: str):
        self.preset(key, etag)
        self.db.delete_preset(key, etag)
        return {"id": key}

    def _check_paths(
        self, bronze: Path | None, silver: Path | None, read_only: bool, entries: list[dict]
    ):
        for root in (bronze, silver):
            if root is None:
                continue
            if drive_root(root):
                raise Problem("ディスク全体は指定できません。資料用のフォルダを選んでください。")
            if any(_same_tree(root, private) for private in (self.ws.plugins, self.ws.state)):
                raise Problem("管理用フォルダと同じ場所や親子関係にはできません。")
        if bronze is not None and silver is not None and _same_tree(bronze, silver):
            raise Problem("Bronze と Silver は同じ場所や親子関係にできません。")
        # Use canonical path names, not network probes, for inactive registrations.
        # Do this before any write probe so an input can never become a test output.
        if silver is not None and overlap(silver, self.ws.bronze):
            raise Problem("現在の Bronze と重なる場所には出力できません。別の Silver を選んでください。")
        if bronze is not None and overlap(bronze, self.ws.silver):
            raise Problem("使用中の Silver と重なる場所は入力フォルダにできません。")
        for entry in entries:
            if silver is not None and entry["bronze"] and overlap(silver, Path(entry["bronze"])):
                raise Problem(
                    f"登録済みの入力フォルダ「{entry['name']}」と重なる場所には出力できません。"
                )
            if bronze is not None and entry["silver"] and overlap(bronze, Path(entry["silver"])):
                raise Problem(
                    f"登録済みの出力フォルダ「{entry['name']}」と重なる場所は入力にできません。"
                )
        if bronze is not None:
            _readable(bronze, "Bronze")
            if not read_only and not os.access(bronze, os.W_OK):
                raise Problem(
                    "Bronze に追加する権限がありません。「読み取り専用」をオンにしてください。", 403
                )

    def _check_silver(self, silver: Path, commit: Locations | None = None) -> tuple[bool, bool]:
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
            if commit is not None:
                if not commit.create_silver:
                    raise Problem(
                        "Silver が見つかりません。新規作成する場所を再確認してください。", 409
                    ) from None
                silver.mkdir()
        if commit is not None and commit.create_silver and not create:
            raise Problem("既に同名のフォルダがあります。保存先をもう一度確認してください。", 409)
        repair = False
        if not create or commit is not None:
            _readable(silver, "Silver")
            pub = Publisher(silver, self.db, canonical=True)
            pub.check_owner()
            repair = (
                not create and self.ws.silver == silver and not (pub.work / "workspace-id").is_file()
            )
            if commit is not None and commit.repair_silver != repair:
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
            if commit is not None:
                pub.prepare()
        return create, repair

    def validate(self, data: Locations, *, apply: bool = False) -> Proposal:
        if data.revision != self.ws.revision:
            raise Problem("別の画面で保存先が変更されました。再読み込みしてからお試しください。", 409)
        with self.db.db() as db:
            self.db.require_current(db)
            self.db.require_presets(db, data.preset_versions)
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
        self._check_paths(bronze, silver, data.bronze_read_only, self.presets())
        create, repair = self._check_silver(silver, data if apply else None)
        defaults = Workspace.defaults(draft.home)
        custom = (bronze, silver, draft.bronze_read_only) != (
            defaults.bronze,
            defaults.silver,
            defaults.bronze_read_only,
        )
        return Proposal(replace(draft, customized=custom), create, repair)
