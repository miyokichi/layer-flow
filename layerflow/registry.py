"""Function metadata. No user code is executed during plugin discovery."""

from __future__ import annotations

import ast
import hashlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .paths import Problem, linked, relative
from .tool_schema import discovered_schema, runtime_schema, validated

IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def extension(value: str) -> str:
    ext = value.lower().strip().removeprefix(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_+-]{0,19}", ext):
        raise Problem(f"拡張子を確認してください。{value}")
    return "." + ext


@dataclass(frozen=True)
class Script:
    id: str
    name: str
    description: str
    extensions: tuple[str, ...]
    output: str
    version: str
    function: str
    filename: str = ""
    checksum: str = ""
    registered: bool = True

    @property
    def revision(self) -> str:
        return (
            f"{self.version}:{self.checksum}" if self.filename else f"builtin:{self.id}:{self.version}"
        )

    def public(self) -> dict:
        return {**asdict(self), "builtin": not self.filename, "revision": self.revision}


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    description: str
    function: str
    input_schema: dict
    version: str
    category: str
    schedulable: bool
    allow_ai: bool
    timeout: int
    filename: str = ""
    checksum: str = ""
    registered: bool = True

    @property
    def revision(self) -> str:
        return (
            f"{self.version}:{self.checksum}" if self.filename else f"builtin:{self.id}:{self.version}"
        )

    def public(self) -> dict:
        return {
            **asdict(self),
            "kind": "function",
            "builtin": not self.filename,
            "revision": self.revision,
        }

    def validate(self, arguments: dict) -> dict:
        return validated(self.input_schema, arguments)


def _key(function: str, id: str | None) -> str:
    key = function if id is None else id
    if not isinstance(key, str) or not IDENTIFIER.fullmatch(key):
        raise Problem("スクリプト ID には英小文字、数字、_ を使い、英字から始めてください。")
    return relative(key)


def _tool(
    function: str,
    input_schema: dict,
    *,
    name: str,
    description: str = "",
    category: str = "汎用",
    version: str = "1",
    id: str | None = None,
    schedulable: bool = True,
    allow_ai: bool = False,
    timeout: int = 180,
) -> Tool:
    key = _key(function, id)
    if any(not isinstance(v, str) or not v.strip() or len(v) > 80 for v in (name, category, version)):
        raise Problem("name、category、version は 1〜80 文字の文字列で指定してください。")
    if not isinstance(description, str) or len(description) > 1000:
        raise Problem("description は 1,000 文字以内で指定してください。")
    if not isinstance(schedulable, bool) or not isinstance(allow_ai, bool):
        raise Problem("schedulable と allow_ai は True または False を指定してください。")
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise Problem("timeout は 1〜3600 秒の整数で指定してください。")
    return Tool(
        key,
        name.strip(),
        description,
        function,
        input_schema,
        version.strip(),
        category.strip(),
        schedulable,
        allow_ai,
        timeout,
    )


def tool(
    *,
    name: str,
    description: str = "",
    category: str = "汎用",
    version: str = "1",
    id: str | None = None,
    schedulable: bool = True,
    allow_ai: bool = False,
    timeout: int = 180,
) -> Callable:
    """Expose an annotated synchronous function with JSON inputs and output."""

    def decorate(function):
        function.__layerflow__ = _tool(
            function.__name__,
            runtime_schema(function),
            name=name,
            description=description,
            category=category,
            version=version,
            id=id,
            schedulable=schedulable,
            allow_ai=allow_ai,
            timeout=timeout,
        )
        return function

    return decorate


def _script(
    function: str,
    *,
    name: str,
    extensions: list[str] | tuple[str, ...],
    output: str,
    description: str = "",
    version: str = "1",
    id: str | None = None,
) -> Script:
    key = _key(function, id)
    if not isinstance(extensions, (list, tuple)) or not extensions or len(extensions) > 50:
        raise Problem("extensions には対象の拡張子をリストで指定してください。")
    if any(not isinstance(e, str) for e in extensions):
        raise Problem("拡張子は文字列で指定してください。")
    if any(not isinstance(v, str) or not v.strip() or len(v) > 80 for v in (name, output, version)):
        raise Problem("name、output、version は 1〜80 文字の文字列で指定してください。")
    if not isinstance(description, str) or len(description) > 1000:
        raise Problem("description は 1,000 文字以内で指定してください。")
    return Script(
        key,
        name.strip(),
        description,
        tuple(dict.fromkeys(extension(e) for e in extensions)),
        output.strip(),
        version.strip(),
        function,
    )


def converter(
    *,
    name: str,
    extensions: list[str] | tuple[str, ...],
    output: str,
    description: str = "",
    version: str = "1",
    id: str | None = None,
) -> Callable:
    """Decorate a synchronous function (source: Path, output_dir: Path) -> None."""

    def decorate(function):
        function.__layerflow__ = _script(
            function.__name__,
            name=name,
            extensions=extensions,
            output=output,
            description=description,
            version=version,
            id=id,
        )
        return function

    return decorate


def builtin_scripts() -> dict[str, Script | Tool]:
    from .builtin_tools import TOOLS
    from .converters import BUILTINS

    return {f.__layerflow__.id: f.__layerflow__ for f in (*BUILTINS, *TOOLS)}


def plugin_code(path: Path) -> bytes:
    relative(path.name)
    if linked(path) or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise Problem("リンク・1 MiB を超えるスクリプトは読み込めません。")
    return path.read_bytes()


def definitions(path: Path) -> list[Script | Tool]:
    code = plugin_code(path)
    checksum = hashlib.sha256(code).hexdigest()
    tree = ast.parse(code.decode("utf-8-sig"), filename=path.name)
    functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    counts = Counter(n.name for n in functions)
    found = []
    for node in functions:
        decorated = False
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            symbol = dec.func
            kind = symbol.id if isinstance(symbol, ast.Name) else getattr(symbol, "attr", "")
            if kind not in {"converter", "tool"}:
                continue
            if decorated or counts[node.name] > 1:
                raise Problem(f"{node.name} の関数またはデコレーターが重複しています。")
            decorated = True
            if dec.args or any(key.arg is None for key in dec.keywords):
                raise Problem(f"@{kind} にはキーワード引数を使ってください。")
            if len({key.arg for key in dec.keywords}) != len(dec.keywords):
                raise Problem(f"@{kind} の引数が重複しています。")
            args = node.args
            if kind == "converter" and (
                isinstance(node, ast.AsyncFunctionDef)
                or len(args.posonlyargs + args.args) != 2
                or args.kwonlyargs
                or args.vararg
                or args.kwarg
            ):
                raise Problem(f"{node.name} は 2 引数の同期関数にしてください。")
            try:
                values = {kw.arg: ast.literal_eval(kw.value) for kw in dec.keywords}
                for value in values.values():
                    if isinstance(value, str):
                        value.encode("utf-8")
                if kind == "tool":
                    script = _tool(node.name, discovered_schema(node), **values)
                else:
                    script = _script(node.name, **values)
            except (ValueError, TypeError) as exc:
                raise Problem(
                    f"{node.name} の設定を確認してください。値は定数で書きます。{exc}"
                ) from None
            found.append(replace(script, filename=path.name, checksum=checksum, registered=False))
    if not found:
        raise Problem("@converter または @tool を付けた関数が見つかりません。")
    return found


def discover(directory: Path, approved: dict[str, str]) -> tuple[dict[str, Script | Tool], list[str]]:
    scripts = builtin_scripts()
    errors = []
    if linked(directory) or not directory.is_dir():
        return scripts, ["plugins フォルダを読み込めません。"]
    conflicts = set()
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith((".", "_")):
            continue
        try:
            candidates = definitions(path)
        except (Problem, OSError, SyntaxError, UnicodeError, RecursionError, ValueError) as exc:
            errors.append(f"{path.name} — {exc}")
            continue
        for script in candidates:
            if script.id in conflicts or script.id in scripts:
                errors.append(f"{path.name} — ID「{script.id}」が重複しています。")
                conflicts.add(script.id)
                if script.id in scripts and scripts[script.id].filename:
                    del scripts[script.id]
                continue
            scripts[script.id] = replace(script, registered=approved.get(script.id) == script.checksum)
    return scripts, errors
