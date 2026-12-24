"""Small examples working entirely on argument data without file access."""

from __future__ import annotations

import csv
import io
import math
from typing import Annotated, Literal

from .paths import Problem
from .registry import tool


@tool(
    name="文章の集計",
    description="文章の文字数、行数、キーワードの出現回数を数えます。",
    category="テキスト",
    schedulable=True,
    allow_ai=True,
    timeout=30,
)
def text_stats(
    text: Annotated[str, "集計する文章"],
    keyword: Annotated[str, "検索するキーワード（任意）"] = "",
    ignore_case: Annotated[bool, "英字の大文字・小文字を区別しない"] = True,
) -> dict:
    matches = None
    if keyword:
        matches = text.casefold().count(keyword.casefold()) if ignore_case else text.count(keyword)
    return {
        "characters": len(text),
        "non_whitespace": sum(not c.isspace() for c in text),
        "lines": len(text.splitlines()),
        "keyword_matches": matches,
    }


@tool(
    name="CSV の集計",
    description="見出し付き CSV の行数・列数と、指定した数値列の合計や平均を求めます。",
    category="データ集計",
    schedulable=True,
    allow_ai=True,
    timeout=30,
)
def csv_summary(
    csv_text: Annotated[str, "見出し行とデータを含む CSV テキスト"],
    column: Annotated[str, "集計する列名（空欄なら行数・列数のみ）"] = "",
    delimiter: Annotated[Literal[",", ";", "\t"], "区切り文字"] = ",",
) -> dict:
    reader = csv.reader(
        io.StringIO(csv_text.lstrip("\ufeff"), newline=""), delimiter=delimiter, strict=True
    )
    column = column.strip()
    values = []
    count = 0
    try:
        header = [name.strip() for name in next(reader, [])]
        if not header:
            raise Problem("1 行目に CSV の見出しを入力してください。")
        if column and header.count(column) != 1:
            raise Problem("指定した列名が見つからないか、同名の列が複数あります。")
        index = header.index(column) if column else None
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise Problem(f"{reader.line_num} 行目の列数が見出しと一致しません。")
            count += 1
            if index is not None and row[index].strip():
                try:
                    number = float(row[index].strip())
                    if not math.isfinite(number):
                        raise ValueError
                except ValueError:
                    raise Problem(
                        f"{reader.line_num} 行目の集計対象に数値以外の値があります。"
                    ) from None
                values.append(number)
    except csv.Error:
        raise Problem(f"CSV の {reader.line_num} 行目付近の形式を確認してください。") from None
    result = {"rows": count, "columns": len(header)}
    if column:
        try:
            total = math.fsum(values)
        except OverflowError:
            raise Problem("合計値が大きすぎます。集計する値の範囲を確認してください。") from None
        result.update(
            column=column,
            count=len(values),
            sum=total,
            average=total / len(values) if values else None,
            min=min(values, default=None),
            max=max(values, default=None),
        )
    return result


TOOLS = (text_stats, csv_summary)
