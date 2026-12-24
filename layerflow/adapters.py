"""Expose document operations through the same tool catalogue as Python functions."""

from __future__ import annotations

import hashlib
from collections import Counter

from pydantic import ValidationError

from .catalog import Catalog
from .engine import Engine
from .models import Rule, Selection
from .paths import Problem, relative
from .registry import Script
from .tool_schema import validated


def schema(required=(), **properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


FOLDER = {"type": "string", "title": "Bronze 内のフォルダ", "default": ""}
FORCE = {"type": "boolean", "title": "変換済みの原本も再処理する", "default": False}
CONVERTER = schema(
    folder=FOLDER,
    recursive={"type": "boolean", "title": "サブフォルダも含める", "default": True},
    pattern={"type": "string", "title": "ファイル名のパターン", "default": "*"},
    destination={"type": "string", "title": "Silver 内の出力先（空欄でツール ID）", "default": ""},
    force=FORCE,
)


def converter(script: Script) -> dict:
    # Direct conversion accepts arbitrary paths within the roots. MCP goes through approved rules.
    return {
        **script.public(),
        "kind": "converter",
        "category": "ファイル変換",
        "input_schema": CONVERTER,
        "allow_ai": False,
        "schedulable": True,
    }


def _native(key, name, description, inputs):
    return {
        "id": key,
        "name": name,
        "description": description,
        "version": "1",
        "kind": "layerflow",
        "category": "LayerFlow",
        "registered": True,
        "builtin": True,
        "revision": f"builtin:{key}:1",
        "input_schema": inputs,
        "allow_ai": True,
        "schedulable": True,
    }


class Documents:
    def __init__(self, engine: Engine, scripts: dict):
        self.engine = engine
        self.scripts = scripts
        self.rules = engine.db.rules()

    def tools(self):
        usable = {}
        for key, rule in self.rules.items():
            if not rule.enabled:
                continue
            try:
                rule.validate_script(self.scripts.get(rule.script_id))
            except Problem:
                continue
            usable[key] = rule.name
        return [
            _native(
                "layerflow.convert",
                "ルールで変換",
                "保存した変換ルールで Bronze の資料を Silver に変換します。",
                schema(
                    ["rule_id"],
                    rule_id={
                        "type": "string",
                        "title": "変換ルール",
                        "enum": list(usable),
                        "enumNames": list(usable.values()),
                    },
                    force=FORCE,
                ),
            ),
            _native(
                "layerflow.inventory",
                "資料の棚卸し",
                "原本・変換結果の件数と、未変換の原本数を集計します。",
                schema(),
            ),
            _native(
                "layerflow.search",
                "Silver を検索",
                "変換済みの資料からキーワードと一致する箇所と出典を抽出します。",
                schema(
                    ["query"],
                    query={"type": "string", "title": "キーワード"},
                    folder=FOLDER,
                    limit={"type": "integer", "title": "最大件数（1〜50）", "default": 10},
                ),
            ),
        ]

    def resolve(self, tool: dict, arguments: dict) -> tuple[dict, str, Selection | None]:
        args = validated(tool["input_schema"], arguments)
        revision = tool["revision"]
        selection = None
        if tool["id"] == "layerflow.convert":
            rule = self.rules[args["rule_id"]]
            script = self.scripts[rule.script_id]
            revision += (
                ":" + hashlib.sha256((rule.model_dump_json() + script.revision).encode()).hexdigest()
            )
            selection = Selection(**args)
        elif tool["kind"] == "converter":
            try:
                rule = Rule(
                    name=tool["name"][:80],
                    script_id=tool["id"],
                    **{k: v for k, v in args.items() if k != "force"},
                )
            except ValidationError as exc:
                raise Problem(exc.errors()[0]["msg"], 422) from None
            selection = Selection(draft=rule, force=args["force"])
        elif tool["id"] == "layerflow.search":
            args["folder"] = relative(args["folder"])
            if not args["query"].strip() or len(args["query"]) > 200 or not 1 <= args["limit"] <= 50:
                raise Problem("キーワードは 1〜200 文字、件数は 1〜50 で指定してください。", 422)
        return args, revision, selection

    def execute(self, tool_id: str, args: dict) -> dict:
        catalog = Catalog(self.engine)
        if tool_id == "layerflow.search":
            return {"matches": catalog.search(args["query"], args["limit"], folder=args["folder"])}
        if tool_id == "layerflow.inventory":
            snapshot = catalog.snapshot()
            return {
                "bronze": len(snapshot["bronze"]),
                "silver": len(snapshot["silver"]),
                "status": dict(Counter(f["status"] for f in snapshot["bronze"])),
                "rules": [
                    {"id": r["id"], "name": r["name"], "matches": r["matches"], "pending": r["pending"]}
                    for r in snapshot["rules"]
                    if r["enabled"] and r["usable"]
                ],
            }
        raise Problem("このツールは見つかりません。", 404)
