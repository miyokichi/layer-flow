"""Verify and replace one converter's output set, retaining the last good set on failure."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from .paths import MAX_OUTPUT, Problem, check_root, digest, file_info, inside, linked, relative
from .store import Store, encode


def inspect_output(folder: Path, *, allow_empty: bool = False) -> list[dict]:
    if linked(folder) or not folder.is_dir():
        raise Problem("出力は通常のフォルダにしてください。")
    files = []
    total = 0

    def fail(error):
        raise error

    for path, directories, filenames in os.walk(folder, onerror=fail, followlinks=False):
        root = Path(path)
        for name in directories + filenames:
            entry = root / name
            relative(entry.relative_to(folder).as_posix(), allow_empty=False)
            if linked(entry):
                raise Problem("変換結果にリンクを含めることはできません。")
        for name in filenames:
            entry = root / name
            if not entry.is_file() or entry.stat().st_nlink != 1:
                raise Problem("通常のファイル以外は保存できません。")
            entry_info = file_info(entry, folder)
            total += entry_info["size"]
            if len(files) >= 1000 or total > MAX_OUTPUT:
                raise Problem("1 件の変換結果の上限は 1,000 ファイル、合計 512 MiB です。")
            files.append({**entry_info, "sha256": digest(entry)})
    if not allow_empty and not files:
        raise Problem("スクリプトからファイルが出力されませんでした。")
    return sorted(files, key=lambda x: x["path"])


def same_files(current: list[dict], expected: list[dict]) -> bool:
    return {f["path"]: f["sha256"] for f in current} == {f["path"]: f["sha256"] for f in expected}


class Publisher:
    """Call only with the global writer lock held. Stage on Silver's own volume."""

    def __init__(self, silver: Path, db: Store, *, canonical: bool = False):
        self.silver = silver
        self.db = db
        self.work = silver / ".layerflow-work"
        self.canonical = canonical

    def check_owner(self, *, required: bool = False):
        if self.canonical:
            check_root(self.silver, "Silver")
        if not self.silver.is_dir():
            raise Problem("Silver が見つかりません。フォルダの接続を確認してください。", 503)
        if linked(self.silver) or linked(self.work):
            raise Problem("Silver の作業場所にはリンクを使用できません。")
        marker = self.work / "workspace-id"
        if linked(marker):
            raise Problem("Silver の管理ファイルにリンクは使えません。")
        if self.work.exists() and not self.work.is_dir():
            raise Problem("Silver の作業フォルダと同名のファイルがあります。")
        if not marker.exists():
            if required:
                raise Problem(
                    "Silver に管理ファイルがありません。接続先を確認し、設定から再指定してください。",
                    503,
                )
            return
        if (
            not marker.is_file()
            or marker.stat().st_size != len(self.db.identity)
            or marker.read_bytes() != self.db.identity.encode("ascii")
        ):
            raise Problem(
                "この Silver は別のワークスペースで使用中です。専用の出力先を指定してください。"
            )

    def prepare(self):
        self.check_owner()
        self.work.mkdir(exist_ok=True)
        marker = self.work / "workspace-id"
        if not marker.exists():
            try:
                with marker.open("x", encoding="ascii") as record:
                    record.write(self.db.identity)
            except FileExistsError:
                pass
        self.check_owner(required=True)

    def stage(self) -> Path:
        self.check_owner(required=True)
        return Path(tempfile.mkdtemp(prefix=f"job-{self.db.identity}-", dir=self.work))

    def complete(self, bundle: dict) -> bool:
        """Quick existence check for previews and polling. Actual runs check hashes too."""
        try:
            return all(
                inside(self.silver, bundle["target"] + "/" + item["path"]).is_file()
                for item in bundle["files"]
            )
        except (Problem, OSError):
            return False

    def check(self, target: str, previous: dict | None) -> list[dict] | None:
        """Return refreshed metadata if all previous files are intact. Never clobber unrelated user data."""
        dest = inside(self.silver, target)
        if not dest.exists():
            return None
        if previous is None:
            raise Problem(
                "別の原本の出力や管理対象外のフォルダがあります。別の Silver または出力先を選んでください。"
            )
        found = inspect_output(dest, allow_empty=True)
        expected = {f["path"]: f["sha256"] for f in previous["files"]}
        if any(expected.get(f["path"]) != f["sha256"] for f in found):
            raise Problem(
                "Silver に手動で追加・編集されたファイルがあります。別の場所に退避してください。"
            )
        return found if len(expected) == len(found) else None

    def replace(self, stage: Path, bundle: dict, previous: dict | None):
        self.check_owner(required=True)
        dest = inside(self.silver, bundle["target"], create_parents=True)
        output = stage / "output"
        bundle["files"] = inspect_output(output)
        self.check(bundle["target"], previous)
        backup = stage / "previous"
        journal = stage / "publish.json"
        record = stage / "publishing.tmp"
        record.write_text(encode(bundle), encoding="utf-8")
        record.replace(journal)
        if dest.exists():
            dest.rename(backup)
        try:
            output.rename(dest)
            self.db.publish(bundle)
        except BaseException:
            if dest.exists() and not output.exists():
                dest.rename(output)
            if backup.exists() and not dest.exists():
                backup.rename(dest)
            journal.unlink()
            raise
        journal.unlink()

    def recover(self):
        """Reconcile a crash between the directory swap and the SQLite commit."""
        self.prepare()
        for stage in self.work.glob(f"job-{self.db.identity}-*"):
            if linked(stage) or not stage.is_dir():
                continue
            journal = stage / "publish.json"
            backup = stage / "previous"
            output = stage / "output"
            if journal.exists():
                bundle = json.loads(journal.read_text("utf-8"))
                dest = inside(self.silver, bundle["target"], create_parents=True)
                if not output.exists() and dest.exists():
                    if not same_files(inspect_output(dest), bundle["files"]):
                        raise Problem(
                            f"中断時の出力が編集されています。復旧用フォルダを確認してください。{stage}"
                        )
                    self.db.publish(bundle)
                elif backup.exists():
                    if dest.exists():
                        raise Problem(f"復旧先が使用中です。復旧用フォルダを確認してください。{stage}")
                    backup.rename(dest)
            shutil.rmtree(stage)
