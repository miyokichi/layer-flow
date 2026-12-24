"""Short-lived execution of an approved tool or converter, without sandboxing."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import types
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from layerflow.paths import Problem
from layerflow.registry import Script, Tool, plugin_code
from layerflow.tool_schema import MAX_RESULT, json_bytes


def _load(payload: dict):
    plugin = payload["plugin"]
    key = payload["id"]
    if plugin:
        path = Path(plugin)
        code = plugin_code(path)
        if hashlib.sha256(code).hexdigest() != payload["checksum"]:
            raise Problem("登録後にスクリプトが変更されています。再登録してください。")
        name = "_layerflow_plugin"
        mod = types.ModuleType(name)
        mod.__file__ = str(path)
        sys.modules[name] = mod
        sys.path.append(str(path.parent))
        # Match the UTF-8 decoding used for discovery, including source encoding comments.
        program = compile(code.decode("utf-8-sig"), str(path), "exec")
        exec(program, mod.__dict__)  # noqa: S102 - approved, hash-verified local Python
        function = getattr(mod, payload["function"], None)
    else:
        if payload.get("kind") == "function":
            from layerflow.builtin_tools import TOOLS as functions
        else:
            from layerflow.converters import BUILTINS as functions
        function = next(
            (f for f in functions if f.__layerflow__.id == key and f.__name__ == payload["function"]),
            None,
        )
        if not function:
            raise Problem("組み込みスクリプトが見つかりません。")
    info = getattr(function, "__layerflow__", None)
    if not isinstance(info, (Script, Tool)) or info.id != key or info.function != payload["function"]:
        raise Problem("関数の登録内容が一致しません。")
    return function, info


def convert(payload: dict):
    source = Path(payload["source"])
    output = Path(payload["output"])
    function, info = _load(payload)
    if not isinstance(info, Script) or source.suffix.lower() not in info.extensions:
        raise Problem("関数の登録内容または対象拡張子が一致しません。")
    function(source, output)


def invoke(payload: dict, result: Path):
    function, info = _load(payload)
    if not isinstance(info, Tool):
        raise Problem("ツールの登録内容が一致しません。")
    value = function(**info.validate(payload["arguments"]))
    data = json_bytes(value, MAX_RESULT, "実行結果")
    with result.open("xb") as stream:
        stream.write(data)


def main() -> int:
    request = Path(sys.argv[1])
    error = request.with_name("error.txt")
    try:
        if os.name == "posix":
            import resource

            from layerflow.paths import MAX_OUTPUT

            current, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
            maximum = MAX_OUTPUT if current == resource.RLIM_INFINITY else min(current, MAX_OUTPUT)
            resource.setrlimit(resource.RLIMIT_FSIZE, (maximum, hard))
        payload = json.loads(request.read_text("utf-8"))
        if payload.get("kind") == "function":
            invoke(payload, request.with_name("result.json"))
        else:
            convert(payload)
        return 0
    except Exception as exc:  # noqa: BLE001 - send all worker failures to the caller
        message = str(exc) if isinstance(exc, Problem) else f"{type(exc).__name__} — {exc}"
        error.write_text(
            message.replace(str(request.parent), "<作業用フォルダ>")[:1200],
            encoding="utf-8",
            errors="replace",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
