"""Shared validation and matching for the UI, command line and MCP."""

from __future__ import annotations

import fnmatch
import unicodedata
from pathlib import PurePosixPath
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .paths import Problem, relative
from .registry import Script, extension


def folded(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def clean_path(value: str) -> str:
    try:
        return relative(value)
    except Problem as exc:
        raise ValueError(str(exc)) from None


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rule(Request):
    name: str = Field(min_length=1, max_length=80)
    script_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    folder: str = ""
    recursive: bool = True
    pattern: str = Field(default="*", max_length=200)
    exclude: str = Field(default="", max_length=200)
    extensions: list[str] = Field(default_factory=list, max_length=50)
    destination: str = ""
    enabled: bool = True

    @field_validator("folder", "destination")
    @classmethod
    def valid_folder(cls, value: str):
        return clean_path(value)

    @field_validator("pattern", "exclude")
    @classmethod
    def valid_pattern(cls, value: str):
        if any(char in value for char in ("/", "\\", "\x00")):
            raise ValueError("パターンにはファイル名のみを入力してください。")
        return value.strip()

    @field_validator("extensions")
    @classmethod
    def valid_extensions(cls, values):
        try:
            return list(dict.fromkeys(extension(x) for x in values))
        except Problem as exc:
            raise ValueError(str(exc)) from None

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if not value.strip():
            raise ValueError("ルール名を入力してください。")
        return value.strip()

    def validate_script(self, script: Script | None):
        if not isinstance(script, Script) or not script.registered:
            raise Problem("登録済みのスクリプトを選んでください。", 409)
        if not set(self.extensions).issubset(script.extensions):
            raise Problem("スクリプトに対応していない拡張子が選ばれています。")

    def matches(self, path: str, script: Script) -> bool:
        file = PurePosixPath(path)
        if file.suffix.lower() not in (self.extensions or script.extensions):
            return False
        prefix = tuple(folded(p) for p in PurePosixPath(self.folder).parts)
        folders = tuple(folded(p) for p in file.parent.parts)
        if folders[: len(prefix)] != prefix or (not self.recursive and len(folders) != len(prefix)):
            return False
        name = folded(file.name)
        return fnmatch.fnmatchcase(name, folded(self.pattern or "*")) and not (
            self.exclude and fnmatch.fnmatchcase(name, folded(self.exclude))
        )

    def target(self, source: str) -> str:
        return relative(f"{self.destination or self.script_id}/{source}", allow_empty=False)


class Selection(Request):
    rule_id: str | None = Field(default=None, max_length=80)
    script_id: str | None = Field(default=None, max_length=80)
    files: list[str] | None = Field(default=None, min_length=1, max_length=5000)
    force: bool = False
    draft: Rule | None = None
    plan_token: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        if sum(value is not None for value in (self.rule_id, self.script_id, self.draft)) > 1:
            raise ValueError("ルールかスクリプトのどちらか一方を選んでください。")
        if self.files:
            for path in self.files:
                if not clean_path(path):
                    raise ValueError("ファイル名を入力してください。")
        return self


class Settings(Request):
    watch: bool = False
    interval: int = Field(default=15, ge=3, le=3600)


class Locations(Request):
    bronze: str = Field(min_length=1, max_length=4096)
    silver: str = Field(min_length=1, max_length=4096)
    bronze_read_only: bool = Field(default=True, strict=True)
    revision: str = Field(min_length=1, max_length=64)
    create_silver: bool = Field(default=False, strict=True)
    repair_silver: bool = Field(default=False, strict=True)
    # The GUI can select either a pair or two separate saved folders.
    preset_versions: dict[str, str] = Field(default_factory=dict, max_length=2)


class FolderPreset(Request):
    kind: Literal["pair", "bronze", "silver"]
    name: str = Field(min_length=1, max_length=80)
    bronze: str | None = Field(default=None, min_length=1, max_length=4096)
    silver: str | None = Field(default=None, min_length=1, max_length=4096)
    bronze_read_only: bool = Field(default=True, strict=True)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        name = unicodedata.normalize("NFC", value.strip())
        if not name or any(unicodedata.category(c) == "Cc" for c in name):
            raise ValueError("登録名を入力してください。改行や制御文字は使えません。")
        return name

    @model_validator(mode="after")
    def valid_paths(self) -> Self:
        if (self.bronze is not None) != (self.kind != "silver") or (self.silver is not None) != (
            self.kind != "bronze"
        ):
            raise ValueError("登録の種類に合わせて入力・出力フォルダを指定してください。")
        if self.kind == "silver":
            self.bronze_read_only = True
        return self


class Browse(Request):
    layer: Literal["bronze", "silver"]
    path: str = Field(default="", max_length=4096)
    offset: int = Field(default=0, ge=0)


class Approval(Request):
    checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    registered: bool


def default_rules() -> list[tuple[str, Rule]]:
    return [
        ("slides", Rule(name="プレゼン資料の変換", script_id="pptx_to_md", destination="スライド")),
        ("sheets", Rule(name="Excel のシート分割", script_id="excel_to_csv", destination="表データ")),
        ("documents", Rule(name="Word 文書の整理", script_id="docx_to_md", destination="文書")),
        ("pdf", Rule(name="PDF のテキスト抽出", script_id="pdf_to_text", destination="PDF本文")),
        ("texts", Rule(name="文字コードの統一", script_id="normalize_text", destination="テキスト")),
    ]
