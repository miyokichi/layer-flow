"""Inventory, Silver provenance and plain text retrieval."""

from __future__ import annotations

import re
from pathlib import Path

from .engine import Engine, Task
from .models import folded
from .paths import TEXT_FORMATS, Problem, digest, file_info, inside, now, relative


def _unchanged(path: Path, info: dict) -> bool:
    stat = path.stat()
    return info["size"] == stat.st_size and info["mtime_ns"] == str(stat.st_mtime_ns)


class Catalog:
    def __init__(self, engine: Engine):
        self.engine = engine
        self.ws = engine.ws
        self.db = engine.db

    def _outputs(self, bundles, sources, scripts):
        for bundle in bundles.values():
            source = sources.get(bundle["source"])
            script = scripts.get(bundle["script_id"])
            if not source:
                status = "orphan"
            elif not script or not script.registered or script.revision != bundle["revision"]:
                status = "old_script"
            elif source["size"] != bundle["size"] or source["mtime_ns"] != bundle["mtime_ns"]:
                status = "stale"
            else:
                status = "current"
            for entry in bundle["files"]:
                name = bundle["target"] + "/" + entry["path"]
                item_status = status
                try:
                    path = inside(self.ws.silver, name)
                    if not path.is_file():
                        continue
                    if not _unchanged(path, entry):
                        item_status = "edited"
                except (Problem, OSError):
                    continue
                yield {
                    "path": name,
                    "size": entry["size"],
                    "source": bundle["source"],
                    "source_sha256": bundle["sha256"],
                    "sha256": entry["sha256"],
                    "updated": bundle["updated"],
                    "run_id": bundle["run_id"],
                    "script_id": bundle["script_id"],
                    "revision": bundle["revision"],
                    "target": bundle["target"],
                    "status": item_status,
                    "readable": path.suffix.lower() in TEXT_FORMATS,
                }

    def silver(self) -> list[dict]:
        self.db.require_current()
        self.engine.publisher.check_owner(required=True)
        originals = self.ws.inventory()[0]
        return list(
            self._outputs(self.db.bundles(), {f["path"]: f for f in originals}, self.db.converters()[0])
        )

    def snapshot(self, *, allow_offline=False, settings_only=False) -> dict:
        self.db.require_current()
        errors_by_layer = {}
        files, folders, warnings = [], [], []
        if not settings_only:
            try:
                files, folders, warnings = self.ws.inventory()
            except (OSError, Problem) as exc:
                if not allow_offline:
                    raise
                errors_by_layer["bronze"] = (
                    str(exc)
                    if isinstance(exc, Problem)
                    else "Bronze の接続と読み取り権限を確認してください。"
                )
            try:
                self.engine.publisher.check_owner(required=True)
            except (OSError, Problem) as exc:
                if not allow_offline:
                    raise
                errors_by_layer["silver"] = (
                    str(exc) if isinstance(exc, Problem) else "Silver の接続と権限を確認してください。"
                )
            warnings.extend(errors_by_layer.values())
            if self.engine.startup_warning and not errors_by_layer:
                warnings.append(self.engine.startup_warning)
        originals = {f["path"]: f for f in files}
        scripts, errors = self.db.converters()
        rules = self.db.rules()
        bundles = {} if "silver" in errors_by_layer or settings_only else self.db.bundles()
        silver = list(self._outputs(bundles, originals, scripts))
        missing = {key: len(b["files"]) for key, b in bundles.items()}
        for output in silver:
            missing[output["target"]] -= 1
        incomplete = {key for key, count in missing.items() if count > 0}
        if incomplete:
            warnings.append(
                f"Silver に見つからない出力があります。対象の {len(incomplete)} 件を再実行できます。"
            )
        last = self.db.last_items("rule_id")
        last_scripts = self.db.last_items("script_id")
        for file in files:
            file.update({"rules": [], "pending": [], "outputs": []})
        for output in silver:
            if source := originals.get(output["source"]):
                source["outputs"].append(output["path"])
        public_rules = []
        for key, rule in rules.items():
            script = scripts.get(rule.script_id)
            usable = bool(
                script and script.registered and set(rule.extensions) <= set(script.extensions)
            )
            count, pending = 0, 0
            if usable:
                for info in files:
                    if not rule.matches(info["path"], script):
                        continue
                    task = Task(key, rule, script, info)
                    count += 1
                    changed = task.target in incomplete or not task.current(bundles.get(task.target))
                    pending += int(changed)
                    if rule.enabled:
                        info["rules"].append(key)
                        if changed:
                            info["pending"].append(key)
            public_rules.append(
                {
                    **rule.model_dump(),
                    "id": key,
                    "matches": count,
                    "pending": pending,
                    "usable": usable,
                    "last": last.get(key),
                }
            )
        for f in files:
            f["status"] = (
                "pending" if f["pending"] else "done" if f["rules"] or f["outputs"] else "excluded"
            )
        return {
            "scanned": now(),
            "location_errors": errors_by_layer,
            "warnings": warnings,
            "plugin_errors": errors,
            "rules": public_rules,
            "scripts": [{**s.public(), "last": last_scripts.get(s.id)} for s in scripts.values()],
            "bronze": files,
            "silver": silver,
            "folders": folders,
            "history": self.db.history(8),
            "settings": self.db.settings().model_dump(),
        }

    def artifact(self, path: str, *, require_current: bool = False) -> tuple[dict, Path]:
        relative(path, allow_empty=False)
        # Reading a known result must not walk an entire company share. Check
        # the exact pair of original and result against the current index.
        self.db.require_current()
        self.ws.check_bronze()
        self.engine.publisher.check_owner(required=True)
        bundle = self.db.output_bundle(path)
        if not bundle:
            raise Problem("この変換結果は見つかりません。", 404)
        sources = {}
        try:
            source = inside(self.ws.bronze, bundle["source"])
            if source.is_file():
                sources[bundle["source"]] = file_info(source, self.ws.bronze)
        except (OSError, Problem):
            pass
        entry = next(self._outputs({bundle["target"]: bundle}, sources, self.db.converters()[0]), None)
        if not entry:
            raise Problem("この変換結果は見つかりません。", 404)
        file = inside(self.ws.silver, entry["path"])
        if require_current and not self._verified(entry, file, {}):
            raise Problem(
                "古い結果または編集された結果は読み込めません。原本と変換履歴を確認してください。", 409
            )
        return entry, file

    def _verified(self, entry: dict, output: Path, sources: dict[str, str]) -> bool:
        """Do not return stale content to an AI, even after a same-size replacement with a preserved timestamp."""
        if entry["status"] != "current":
            return False
        try:
            name = entry["source"]
            if name not in sources:
                sources[name] = digest(inside(self.ws.bronze, name))
            return sources[name] == entry["source_sha256"] and digest(output) == entry["sha256"]
        except (Problem, OSError):
            return False

    def read(
        self, path: str, offset: int = 0, limit: int = 10000, *, require_current: bool = True
    ) -> dict:
        if offset < 0 or not 1 <= limit <= 100000:
            raise Problem("読み込み範囲を確認してください。")
        entry, file = self.artifact(path, require_current=require_current)
        if not entry["readable"]:
            raise Problem("テキスト形式のファイルだけプレビューできます。", 415)
        with file.open("r", encoding="utf-8-sig", errors="replace") as stream:
            remaining = offset
            while remaining and (chunk := stream.read(min(remaining, 65536))):
                remaining -= len(chunk)
            body = stream.read(limit + 1)
        return {
            **entry,
            "offset": offset,
            "text": body[:limit],
            "next_offset": offset + limit if len(body) > limit else None,
        }

    def search(self, query: str, limit: int = 20, *, folder: str = "", offset: int = 0) -> list[dict]:
        """Literal, case-insensitive streaming search. Includes Japanese substrings and boundary matches."""
        query = query.strip()
        if not 1 <= len(query) <= 200 or not 1 <= limit <= 100 or offset < 0:
            raise Problem("1〜200 文字のキーワードと正しい件数を指定してください。")
        folder = relative(folder)
        pattern = re.compile(re.escape(query), re.IGNORECASE)
        matches = []
        sources = {}
        for entry in self.silver():
            if not entry["readable"] or entry["status"] != "current":
                continue
            if folder and not entry["source"].startswith(folder + "/"):
                continue
            path = inside(self.ws.silver, entry["path"])
            name_match = folded(query) in folded(entry["path"])
            start, snippet = 0, ""
            try:
                with path.open("r", encoding="utf-8-sig", errors="replace") as stream:
                    tail, consumed = "", 0
                    while chunk := stream.read(65536):
                        block = tail + chunk
                        found = pattern.search(block)
                        if found:
                            start = consumed - len(tail) + found.start()
                            snippet = block[max(0, found.start() - 70) : found.end() + 110]
                            if found.end() + 110 > len(block):
                                snippet += stream.read(found.end() + 110 - len(block))
                            break
                        tail = block[-(len(query) + 70) :]
                        consumed += len(chunk)
                if not (snippet or name_match) or not self._verified(entry, path, sources):
                    continue
            except OSError:
                continue
            if offset:
                offset -= 1
                continue
            matches.append({**entry, "offset": start, "snippet": snippet.replace("\n", " ")})
            if len(matches) == limit:
                break
        return matches
