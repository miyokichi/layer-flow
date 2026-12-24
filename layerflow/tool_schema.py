"""Safe, matching input schemas for plugin discovery and the worker.

Only the small JSON-compatible annotation language below is interpreted.
Never evaluate a plugin's annotations or defaults in the application process.
"""

from __future__ import annotations

import ast
import inspect
import json
from collections.abc import Callable
from copy import deepcopy

from .paths import Problem

MAX_ARGUMENTS = 128 * 1024
MAX_RESULT = 256 * 1024
_PRIMITIVES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}
_MISSING = object()


def json_bytes(value: object, limit: int, label: str) -> bytes:
    """Return finite JSON, rejecting non-string keys and ambiguous coercions."""

    def check(item, level=0):
        if level > 32:
            raise Problem(f"{label}の階層が深すぎます。")
        if isinstance(item, dict):
            for key, data in item.items():
                if not isinstance(key, str):
                    raise Problem(f"{label}の辞書には文字列のキーを使ってください。")
                check(data, level + 1)
        elif isinstance(item, list):
            for data in item:
                check(data, level + 1)
        elif item is not None and not isinstance(item, (str, bool, int, float)):
            raise Problem(f"{label}には JSON で表現できる値を使ってください。")

    try:
        output = bytearray()
        for part in json.JSONEncoder(
            ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).iterencode(value):
            output.extend(part.encode("utf-8"))
            if len(output) > limit:
                raise Problem(f"{label}の上限は {limit // 1024} KiB です。")
        check(value)
        return bytes(output)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise Problem(f"{label}は有限の数値や文字列などの JSON で表現できる値にしてください。") from None


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "typing"
    ):
        return node.attr
    return ""


def _nullable(base: dict) -> dict:
    return {"anyOf": [base, {"type": "null"}]}


def _schema(node: ast.AST | None, level: int = 0) -> dict:
    if level > 12:
        raise Problem("型の指定が複雑すぎます。")
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _schema(ast.parse(node.value, mode="eval").body, level + 1)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        variants = (node.left, node.right)
        for index, part in enumerate(variants):
            if isinstance(part, ast.Constant) and part.value is None:
                return _nullable(_schema(variants[1 - index], level + 1))

    if isinstance(node, ast.Subscript):
        symbol = _name(node.value)
        pieces = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if symbol in {"List", "list"} and len(pieces) == 1:
            return {"type": "array", "items": _schema(pieces[0], level + 1)}
        if symbol in {"Dict", "dict"} and len(pieces) == 2 and _name(pieces[0]) == "str":
            return {"type": "object", "additionalProperties": _schema(pieces[1], level + 1)}
        if symbol == "Optional" and len(pieces) == 1:
            return _nullable(_schema(pieces[0], level + 1))
        if symbol == "Literal" and pieces:
            values = [ast.literal_eval(p) for p in pieces]
            kind = type(values[0])
            if kind not in (str, int, bool) or any(type(v) is not kind for v in values):
                raise Problem("Literal の候補は str・int・bool のいずれかに統一してください。")
            return {"type": _PRIMITIVES[kind.__name__], "enum": list(dict.fromkeys(values))}
        if symbol == "Annotated" and len(pieces) == 2:
            description = ast.literal_eval(pieces[1])
            if not isinstance(description, str) or not 1 <= len(description) <= 500:
                raise Problem("Annotated の説明は 1〜500 文字の文字列にしてください。")
            return {**_schema(pieces[0], level + 1), "description": description}
    symbol = _name(node)
    if symbol in _PRIMITIVES:
        return {"type": _PRIMITIVES[symbol]}
    if symbol in {"List", "list"}:
        return {"type": "array", "items": {}}
    if symbol in {"Dict", "dict"}:
        return {"type": "object", "additionalProperties": {}}
    if symbol == "Any" and level:
        return {}
    raise Problem("引数の型には str・int・float・bool・list・dict・Literal・Optional を使ってください。")


def _typed(name: str, value, spec: dict):
    if "anyOf" in spec:
        return None if value is None else _typed(name, value, spec["anyOf"][0])
    kind = spec.get("type")
    if not kind:
        return value
    if kind == "array" and isinstance(value, list):
        return [_typed(f"{name}[{index}]", v, spec["items"]) for index, v in enumerate(value)]
    if kind == "object" and isinstance(value, dict):
        return {k: _typed(name, v, spec["additionalProperties"]) for k, v in value.items()}
    if kind == "number" and type(value) in (int, float):
        try:
            return float(value)
        except OverflowError:
            raise Problem(f"引数「{name}」の値が大きすぎます。") from None
    if _PRIMITIVES.get(type(value).__name__) != kind:
        labels = {
            "string": "文字列",
            "number": "数値",
            "integer": "整数",
            "boolean": "真偽値",
            "array": "配列",
            "object": "オブジェクト",
        }
        raise Problem(f"引数「{name}」には{labels[kind]}を指定してください。")
    if "enum" in spec and value not in spec["enum"]:
        raise Problem(f"引数「{name}」は候補から選択してください。")
    return value


def _parameters(fields) -> dict:
    properties = {}
    required = []
    for name, annotation, default in fields:
        if name in properties:
            raise Problem(f"引数「{name}」が重複しています。")
        try:
            field = _schema(annotation)
        except (ValueError, SyntaxError, TypeError, Problem) as exc:
            raise Problem(f"引数「{name}」の型を確認してください。{exc}") from None
        if default is _MISSING:
            required.append(name)
        else:
            field["default"] = _typed(name, default, field)
        properties[name] = field
    schema = {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
    json_bytes(schema, MAX_ARGUMENTS, "引数の定義")
    return schema


def _yields(node: ast.AST) -> bool:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
        return False
    return isinstance(node, (ast.Yield, ast.YieldFrom)) or any(
        _yields(child) for child in ast.iter_child_nodes(node)
    )


def discovered_schema(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict:
    args = node.args
    if isinstance(node, ast.AsyncFunctionDef) or args.posonlyargs or args.vararg or args.kwarg:
        raise Problem(f"{node.name} は引数を名前で指定できる同期関数にしてください。")
    if any(_yields(statement) for statement in node.body):
        raise Problem(f"{node.name} は yield を使わず、return で結果を返してください。")
    parameters = args.args + args.kwonlyargs
    defaults = [None] * (len(args.args) - len(args.defaults)) + args.defaults + args.kw_defaults
    return _parameters(
        (param.arg, param.annotation, ast.literal_eval(default) if default is not None else _MISSING)
        for param, default in zip(parameters, defaults, strict=True)
    )


def runtime_schema(function: Callable) -> dict:
    if (
        inspect.iscoroutinefunction(function)
        or inspect.isgeneratorfunction(function)
        or inspect.isasyncgenfunction(function)
    ):
        raise Problem("ツールは結果を返す同期関数にしてください。")
    fields = []
    for param in inspect.signature(function, eval_str=False).parameters.values():
        if param.kind not in (param.POSITIONAL_OR_KEYWORD, param.KEYWORD_ONLY):
            raise Problem("ツールは引数を名前で指定できる同期関数にしてください。")
        annotation = param.annotation
        if not isinstance(annotation, str):
            annotation = inspect.formatannotation(annotation)
        fields.append(
            (
                param.name,
                ast.parse(annotation, mode="eval").body,
                _MISSING if param.default is param.empty else param.default,
            )
        )
    return _parameters(fields)


def validated(schema: dict, arguments: dict) -> dict:
    if not isinstance(arguments, dict):
        raise Problem("引数は名前と値を組にした JSON オブジェクトで指定してください。")
    json_bytes(arguments, MAX_ARGUMENTS, "引数")
    fields = schema["properties"]
    for name in arguments:
        if name not in fields:
            raise Problem(f"引数「{name[:80]}」は定義されていません。")
    result = {}
    for name, spec in fields.items():
        if name in arguments:
            result[name] = _typed(name, arguments[name], spec)
        elif "default" in spec:
            result[name] = deepcopy(spec["default"])
        else:
            raise Problem(f"必須の引数「{name}」がありません。")
    json_bytes(result, MAX_ARGUMENTS, "引数")
    return result
