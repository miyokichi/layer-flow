"""Short-lived conversion process. A subprocess is for fault isolation, not a sandbox."""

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
from layerflow.registry import builtin_scripts


def convert(payload: dict):
    source = Path(payload["source"])
    output = Path(payload["output"])
    plugin = payload["plugin"]
    key = payload["id"]
    if plugin:
        path = Path(plugin)
        code = path.read_bytes()
        if hashlib.sha256(code).hexdigest() != payload["checksum"]:
            raise Problem("登録後にスクリプトが変更されています。再登録してください。")
        name = "_layerflow_plugin"
        mod = types.ModuleType(name)
        mod.__file__ = str(path)
        sys.modules[name] = mod
        sys.path.append(str(path.parent))
        exec(compile(code, str(path), "exec"), mod.__dict__)  # noqa: S102 - only approved, hash-verified local Python
    else:
        from layerflow import converters as mod

        if key not in builtin_scripts():
            raise Problem("組み込みスクリプトが見つかりません。")
    function = getattr(mod, payload["function"], None)
    info = getattr(function, "__layerflow__", None)
    if not info or info.id != key or source.suffix.lower() not in info.extensions:
        raise Problem("関数の登録内容または対象拡張子が一致しません。")
    function(source, output)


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
        convert(json.loads(request.read_text("utf-8")))
        return 0
    except Exception as exc:  # noqa: BLE001 - send all conversion failures to the caller
        message = str(exc) if isinstance(exc, Problem) else f"{type(exc).__name__} — {exc}"
        error.write_text(
            message.replace(str(request.parent), "<作業用フォルダ>")[:1200], encoding="utf-8"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
