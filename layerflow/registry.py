"""Function metadata. No user code is executed during plugin discovery."""

from __future__ import annotations

import ast
import hashlib
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .paths import Problem, linked, relative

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
    key = function if id is None else id
    if not isinstance(key, str) or not IDENTIFIER.fullmatch(key):
        raise Problem("スクリプト ID には英小文字、数字、_ を使い、英字から始めてください。")
    relative(key)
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


def builtin_scripts() -> dict[str, Script]:
    from .converters import BUILTINS

    return {f.__layerflow__.id: f.__layerflow__ for f in BUILTINS}


def definitions(path: Path) -> list[Script]:
    relative(path.name)
    if linked(path) or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise Problem("リンク・1 MiB を超えるスクリプトは読み込めません。")
    code = path.read_bytes()
    checksum = hashlib.sha256(code).hexdigest()
    tree = ast.parse(code.decode("utf-8-sig"), filename=path.name)
    found = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            symbol = dec.func
            if not (
                (isinstance(symbol, ast.Name) and symbol.id == "converter")
                or (isinstance(symbol, ast.Attribute) and symbol.attr == "converter")
            ):
                continue
            if dec.args or any(key.arg is None for key in dec.keywords):
                raise Problem("@converter にはキーワード引数を使ってください。")
            args = node.args
            if (
                isinstance(node, ast.AsyncFunctionDef)
                or len(args.posonlyargs + args.args) != 2
                or args.kwonlyargs
                or args.vararg
                or args.kwarg
            ):
                raise Problem(f"{node.name} は 2 引数の同期関数にしてください。")
            try:
                values = {kw.arg: ast.literal_eval(kw.value) for kw in dec.keywords}
                script = _script(node.name, **values)
            except (ValueError, TypeError) as exc:
                raise Problem(
                    f"{node.name} の設定を確認してください。値は定数で書きます。{exc}"
                ) from None
            found.append(replace(script, filename=path.name, checksum=checksum, registered=False))
    if not found:
        raise Problem("@converter を付けた関数が見つかりません。")
    return found


def discover(directory: Path, approved: dict[str, str]) -> tuple[dict[str, Script], list[str]]:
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
