"""Small transactional store. Function arguments and results are retained locally."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager

from . import automation
from .models import FolderPreset, Rule, Settings, default_rules, folded
from .paths import Problem, Workspace, location_record, now
from .registry import Script, discover

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS folder_presets(
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, name_key TEXT NOT NULL,
    spec TEXT NOT NULL, etag TEXT NOT NULL, UNIQUE(kind, name_key)
);
CREATE TABLE IF NOT EXISTS rules(
    id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, spec TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, checksum TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, label TEXT NOT NULL, origin TEXT NOT NULL,
    started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL, total INTEGER NOT NULL,
    success INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0,
    stop INTEGER NOT NULL DEFAULT 0, request TEXT NOT NULL, message TEXT DEFAULT '', scope TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invocations(
    run_id TEXT PRIMARY KEY REFERENCES runs(id), tool_id TEXT NOT NULL, kind TEXT NOT NULL,
    revision TEXT NOT NULL, job_id TEXT, schedule_id TEXT, arguments TEXT NOT NULL,
    result TEXT, allow_ai INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS items(
    id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), rule_id TEXT, rule_name TEXT,
    script_id TEXT NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL, status TEXT NOT NULL,
    message TEXT DEFAULT '', started TEXT NOT NULL, finished TEXT, files TEXT DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_items_run ON items(run_id, id);
CREATE INDEX IF NOT EXISTS idx_items_rule ON items(rule_id, id);
"""
# Use the same stored access policy before applying a list limit and before
# retrieving an individual run's arguments, results or document items.
VISIBLE_RUN = """(
    :visibility='all'
    OR (:visibility IN ('legacy','ai') AND run_id IS NULL)
    OR (:visibility='ai' AND allow_ai=1)
    OR (:visibility='functions' AND kind='function' AND allow_ai=1)
)"""

BUNDLES = """
CREATE TABLE IF NOT EXISTS bundles(
    target TEXT NOT NULL, source TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns TEXT NOT NULL,
    sha256 TEXT NOT NULL, script_id TEXT NOT NULL, revision TEXT NOT NULL, run_id TEXT NOT NULL,
    updated TEXT NOT NULL, files TEXT NOT NULL, scope TEXT NOT NULL, PRIMARY KEY(scope, target)
);
"""


def identifier() -> str:
    return uuid.uuid4().hex


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False)


class Store:
    def __init__(self, workspace: Workspace):
        self.path = workspace.state / "index.sqlite3"
        self.plugins = workspace.plugins
        self.scope = workspace.scope
        self.revision = workspace.revision
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            automation.install(db)
            db.execute("BEGIN IMMEDIATE")
            # Upgrade 1.0 atomically, preserving the previous results and history
            # under the pair of roots that produced them.
            if "scope" not in {col["name"] for col in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN scope TEXT NOT NULL DEFAULT ''")
                db.execute("UPDATE runs SET scope=?", (self.scope,))
                db.execute("ALTER TABLE bundles RENAME TO bundles_v1")
                db.execute(BUNDLES)
                db.execute("INSERT INTO bundles SELECT *,? FROM bundles_v1", (self.scope,))
                db.execute("DROP TABLE bundles_v1")
            db.execute(BUNDLES)
            db.execute("CREATE INDEX IF NOT EXISTS idx_runs_scope ON runs(scope)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_runs_activity ON runs(scope, started)")
            db.execute("INSERT OR IGNORE INTO settings VALUES('workspace_id', ?)", (identifier(),))
            self.identity = db.execute("SELECT value FROM settings WHERE key='workspace_id'").fetchone()[
                0
            ]
            if not db.execute("SELECT 1 FROM settings WHERE key='config'").fetchone():
                db.execute("INSERT INTO settings VALUES('config', ?)", (Settings().model_dump_json(),))
                db.executemany(
                    "INSERT INTO rules VALUES(?,?,?,?)",
                    [(key, rule.name, rule.model_dump_json(), now()) for key, rule in default_rules()],
                )

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def settings(self) -> Settings:
        with self.db() as db:
            value = db.execute("SELECT value FROM settings WHERE key='config'").fetchone()[0]
            return Settings.model_validate_json(value)

    def current(self) -> bool:
        with self.db() as db:
            return location_record(db).get("revision", "initial") == self.revision

    def require_current(self, db=None):
        ok = (
            self.current()
            if db is None
            else location_record(db).get("revision", "initial") == self.revision
        )
        if not ok:
            raise Problem("保存先が変更されました。再読み込みして対象を確認してください。", 409)

    def folder_presets(self) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT id, spec, etag FROM folder_presets ORDER BY name_key, id")
            return [dict(json.loads(r["spec"]), id=r["id"], etag=r["etag"]) for r in rows]

    def require_presets(self, db, versions: dict[str, str]):
        for key, etag in versions.items():
            row = db.execute("SELECT etag FROM folder_presets WHERE id=?", (key,)).fetchone()
            if not row or row["etag"] != etag:
                raise Problem("登録内容が変更されました。再読み込みして選び直してください。", 409)

    def save_preset(self, spec: FolderPreset, key: str | None, etag: str | None) -> str:
        """Edit the folder list independently from the active roots and their revision."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.require_current(db)
            if key is not None:
                self.require_presets(db, {key: etag or ""})
            else:
                key = identifier()
            try:
                db.execute(
                    """INSERT INTO folder_presets(id, kind, name_key, spec, etag) VALUES(?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, name_key=excluded.name_key,
                    spec=excluded.spec, etag=excluded.etag""",
                    (key, spec.kind, folded(spec.name), spec.model_dump_json(), identifier()),
                )
            except sqlite3.IntegrityError:
                raise Problem(
                    "この名前はすでに登録されています。別の登録名を入力してください。", 409
                ) from None
        return key

    def delete_preset(self, key: str, etag: str):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.require_current(db)
            self.require_presets(db, {key: etag})
            db.execute("DELETE FROM folder_presets WHERE id=?", (key,))

    def save_locations(
        self,
        workspace: Workspace,
        *,
        reconnect: bool = False,
        preset_versions: dict[str, str] | None = None,
    ) -> bool:
        """Commit folder change and stop polling in the same transaction."""
        record = {"revision": workspace.revision}
        if workspace.customized:
            record.update(
                bronze=workspace.portable(workspace.bronze),
                silver=workspace.portable(workspace.silver),
                bronze_read_only=workspace.bronze_read_only,
            )
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.require_current(db)
            self.require_presets(db, preset_versions or {})
            paused = False
            if self.scope != workspace.scope or reconnect:
                config = Settings.model_validate_json(
                    db.execute("SELECT value FROM settings WHERE key='config'").fetchone()[0]
                )
                paused = config.watch
                automation.pause_for_switch(db, self.scope)
                config.watch = False
                db.execute("UPDATE settings SET value=? WHERE key='config'", (config.model_dump_json(),))
            db.execute("INSERT OR REPLACE INTO settings VALUES('locations',?)", (encode(record),))
            return paused

    def configure(self, settings: Settings):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self.require_current(db)
            db.execute("UPDATE settings SET value=? WHERE key='config'", (settings.model_dump_json(),))

    def scripts(self):
        with self.db() as db:
            approved = dict(db.execute("SELECT id,checksum FROM approvals"))
        return discover(self.plugins, approved)

    def converters(self):
        scripts, errors = self.scripts()
        return {k: v for k, v in scripts.items() if isinstance(v, Script)}, errors

    def approve(self, key: str, checksum: str, registered: bool):
        scripts, _ = self.scripts()
        script = scripts.get(key)
        if not script or not script.filename or checksum != script.checksum:
            raise Problem("スクリプトが変更されました。一覧を更新してください。", 409)
        with self.db() as db:
            if registered:
                db.execute("INSERT OR REPLACE INTO approvals VALUES(?,?)", (key, checksum))
            else:
                db.execute("DELETE FROM approvals WHERE id=?", (key,))

    def rules(self) -> dict[str, Rule]:
        with self.db() as db:
            return {
                r["id"]: Rule.model_validate_json(r["spec"])
                for r in db.execute("SELECT * FROM rules ORDER BY rowid")
            }

    def save_rule(self, rule: Rule, key: str | None = None) -> str:
        scripts, _ = self.scripts()
        rule.validate_script(scripts.get(rule.script_id))
        try:
            with self.db() as db:
                if key is None:
                    key = identifier()
                    db.execute(
                        "INSERT INTO rules VALUES(?,?,?,?)",
                        (key, rule.name, rule.model_dump_json(), now()),
                    )
                elif not db.execute(
                    "UPDATE rules SET name=?,spec=?,updated=? WHERE id=?",
                    (rule.name, rule.model_dump_json(), now(), key),
                ).rowcount:
                    raise Problem("ルールが見つかりません。", 404)
        except sqlite3.IntegrityError:
            raise Problem("同名のルールがあります。別の名前を入力してください。", 409) from None
        return key

    def delete_rule(self, key):
        with self.db() as db:
            if not db.execute("DELETE FROM rules WHERE id=?", (key,)).rowcount:
                raise Problem("ルールが見つかりません。", 404)

    def bundles(self, target: str | None = None) -> dict:
        with self.db() as db:
            rows = (
                db.execute("SELECT * FROM bundles WHERE scope=? AND target=?", (self.scope, target))
                if target
                else db.execute(
                    "SELECT * FROM bundles WHERE scope=? ORDER BY updated DESC", (self.scope,)
                )
            )
            return {r["target"]: {**r, "files": json.loads(r["files"])} for r in rows}

    def output_bundle(self, path: str) -> dict | None:
        """Look up just the parent bundle for a known Silver path."""
        parts = path.split("/")
        parents = ["/".join(parts[:i]) for i in range(1, len(parts))]
        if not parents:
            return None
        placeholders = ",".join("?" for _ in parents)
        with self.db() as db:
            rows = db.execute(
                f"SELECT * FROM bundles WHERE scope=? AND target IN ({placeholders})",
                (self.scope, *parents),
            )
            for row in rows:
                entries = [
                    item
                    for item in json.loads(row["files"])
                    if row["target"] + "/" + item["path"] == path
                ]
                if entries:
                    return {**row, "files": entries}
        return None

    def publish(self, bundle: dict):
        with self.db() as db:
            # A journal can belong to an earlier Bronze sharing this Silver.
            job = db.execute("SELECT scope FROM runs WHERE id=?", (bundle["run_id"],)).fetchone()
            if not job:
                raise Problem("出力に対応する実行履歴が見つかりません。")
            db.execute(
                """INSERT OR REPLACE INTO bundles
                (target,source,size,mtime_ns,sha256,script_id,revision,run_id,updated,files,scope)
                VALUES(:target,:source,:size,:mtime_ns,:sha256,:script_id,:revision,:run_id,:updated,:files,:scope)""",
                {**bundle, "files": encode(bundle["files"]), "scope": job["scope"]},
            )

    def start(
        self, label: str, origin: str, total: int, selection=None, binding: dict | None = None
    ) -> str:
        key = identifier()
        with self.db() as db:
            db.execute(
                """INSERT INTO runs (id,label,origin,started,status,total,request,scope)
                          VALUES(?,?,?,?,'running',?,?,?)""",
                (
                    key,
                    label,
                    origin,
                    now(),
                    total,
                    selection.model_dump_json(exclude_none=True, exclude={"plan_token"})
                    if selection
                    else "{}",
                    self.scope,
                ),
            )
            if binding:
                db.execute(
                    """INSERT INTO invocations
                    (run_id,tool_id,kind,revision,job_id,schedule_id,arguments,allow_ai)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (
                        key,
                        binding["tool_id"],
                        binding["kind"],
                        binding["revision"],
                        binding.get("job_id"),
                        binding.get("schedule_id"),
                        encode(binding["arguments"]),
                        binding["allow_ai"],
                    ),
                )
        return key

    def start_item(self, run_id, task) -> int:
        with self.db() as db:
            return db.execute(
                """INSERT INTO items (run_id,rule_id,rule_name,script_id,source,target,status,started)
                               VALUES (?,?,?,?,?,?,'running',?)""",
                (run_id, task.rule_id, task.rule.name, task.script.id, task.path, task.target, now()),
            ).lastrowid

    def finish_item(self, run_id: str, item_id: int, status: str, message: str, files: list[str]):
        if status not in ("success", "failed", "skipped", "cancelled"):
            raise ValueError(status)
        with self.db() as db:
            db.execute(
                "UPDATE items SET status=?, message=?, finished=?, files=? WHERE id=?",
                (status, message[:1200], now(), encode(files), item_id),
            )
            if status != "cancelled":
                db.execute(f"UPDATE runs SET {status}={status}+1 WHERE id=?", (run_id,))

    def cancel(self, key: str):
        with self.db() as db:
            if not db.execute(
                "UPDATE runs SET stop=1 WHERE id=? AND scope=? AND status='running'", (key, self.scope)
            ).rowcount:
                raise Problem("実行中の処理が見つかりません。", 409)

    def stopping(self, key: str) -> bool:
        with self.db() as db:
            return bool(db.execute("SELECT stop FROM runs WHERE id=?", (key,)).fetchone()[0])

    def finish(self, key: str, message: str = "", *, single=False, result=None):
        with self.db() as db:
            if single:
                db.execute(
                    "UPDATE runs SET success=?, failed=? WHERE id=? AND stop=0",
                    (not message, bool(message), key),
                )
                db.execute(
                    "UPDATE invocations SET result=? WHERE run_id=? AND EXISTS (SELECT 1 FROM runs WHERE id=? AND stop=0)",
                    (encode(result), key, key),
                )
            db.execute(
                """UPDATE runs SET status=CASE
                          WHEN stop=1 THEN 'cancelled'
                          WHEN ?!='' THEN 'failed'
                          WHEN failed>0 AND (success>0 OR skipped>0) THEN 'partial'
                          WHEN failed>0 THEN 'failed'
                          WHEN skipped=total AND total>0 THEN 'skipped'
                          ELSE 'success' END, finished=?, message=? WHERE id=?""",
                (message, now(), message[:1200], key),
            )

    def interrupt_abandoned(self):
        # Only called after acquiring the exclusive processing lock.
        with self.db() as db:
            for table in ("items", "runs"):
                db.execute(
                    f"""UPDATE {table} SET status='interrupted', finished=?,
                               message='前回の処理が中断されました。再実行してください。'
                               WHERE status='running'""",
                    (now(),),
                )

    def last_items(self, column: str) -> dict:
        if column not in ("rule_id", "script_id"):
            raise ValueError(column)
        with self.db() as db:
            # A successful last item must not hide an earlier failure in the same run.
            rows = db.execute(
                f"""
                WITH recent AS (
                    SELECT {column} AS key, run_id FROM items
                    WHERE id IN (SELECT max(items.id) FROM items JOIN runs ON items.run_id=runs.id
                                 WHERE runs.scope=? GROUP BY {column})
                )
                SELECT r.key, r.run_id, max(i.finished) AS finished,
                    CASE
                        WHEN sum(i.status='running')>0 THEN 'running'
                        WHEN sum(i.status='failed')>0 THEN 'failed'
                        WHEN sum(i.status='interrupted')>0 THEN 'interrupted'
                        WHEN sum(i.status='cancelled')>0 THEN 'cancelled'
                        WHEN sum(i.status='success')>0 THEN 'success' ELSE 'skipped'
                    END AS status,
                    coalesce(max(CASE WHEN i.status='failed' THEN i.message END),'') AS message
                FROM recent r JOIN items i ON r.key=i.{column} AND r.run_id=i.run_id
                GROUP BY r.key, r.run_id""",
                (self.scope,),
            )
            return {r["key"]: dict(r) for r in rows}

    def history(
        self,
        limit: int = 50,
        offset: int = 0,
        *,
        visibility: str = "all",
        status: str = "",
        origin: str = "",
        group: str = "",
    ) -> list[dict]:
        with self.db() as db:
            return [
                dict(r)
                for r in db.execute(
                    f"""SELECT id,label,origin,started,finished,status,total,
                    success,failed,skipped,stop,message,tool_id,kind,job_id,schedule_id FROM runs
                    LEFT JOIN invocations ON run_id=runs.id
                    WHERE scope=:scope AND {VISIBLE_RUN}
                      AND (:status='' OR status=:status) AND (:origin='' OR origin=:origin)
                      AND (:group='' OR :group=CASE WHEN kind='function' THEN 'function' ELSE 'layerflow' END)
                    ORDER BY runs.rowid DESC LIMIT :limit OFFSET :offset""",
                    {
                        "scope": self.scope,
                        "visibility": visibility,
                        "limit": limit,
                        "offset": offset,
                        "status": status,
                        "origin": origin,
                        "group": group,
                    },
                )
            ]

    def run(
        self,
        key: str,
        limit: int = 500,
        offset: int = 0,
        failures_only: bool = False,
        *,
        visibility: str = "all",
    ) -> dict:
        with self.db() as db:
            row = db.execute(
                f"""SELECT runs.* FROM runs LEFT JOIN invocations ON run_id=runs.id
                WHERE id=:key AND scope=:scope AND {VISIBLE_RUN}""",
                {"key": key, "scope": self.scope, "visibility": visibility},
            ).fetchone()
            if row is None:
                raise Problem("実行履歴が見つかりません。", 404)
            binding = db.execute("SELECT * FROM invocations WHERE run_id=?", (key,)).fetchone()
            details = {}
            if binding:
                details = dict(binding)
                details.pop("run_id")
                details["arguments"] = json.loads(binding["arguments"])
                details["result"] = json.loads(binding["result"] or "null")
                details["allow_ai"] = bool(binding["allow_ai"])
            items = [
                {**r, "files": json.loads(r["files"])}
                for r in db.execute(
                    """SELECT * FROM items WHERE run_id=? AND (?=0 OR status='failed')
                   ORDER BY id LIMIT ? OFFSET ?""",
                    (key, failures_only, limit, offset),
                )
            ]
            return {
                **row,
                **details,
                "request": json.loads(row["request"]),
                "items": items,
                "item_count": db.execute(
                    "SELECT count(*) FROM items WHERE run_id=? AND (?=0 OR status='failed')",
                    (key, failures_only),
                ).fetchone()[0],
            }
