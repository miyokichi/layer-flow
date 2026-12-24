"""General-purpose local tools. Inputs come entirely from the supplied arguments."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from .paths import Problem
from .registry import tool
from .tool_schema import MAX_RESULT, json_bytes

EXAMPLES = {
    "text_stats": {
        "text": "今月の会議は水曜日です。\n会議の資料は前日までに共有してください。",
        "keyword": "会議",
        "ignore_case": True,
    },
    "csv_summary": {
        "csv_text": "部門,予算\n営業,180000\n人事,60000\n開発,120000",
        "column": "予算",
        "delimiter": ",",
    },
    "format_json": {
        "text": '{"project":"新商品企画","tasks":["調査","試作"],"approved":false}',
        "indent": 2,
        "sort_keys": False,
    },
    "unique_lines": {
        "text": "営業部\n開発部\n 営業部 \n\n人事部\n開発部",
        "trim": True,
        "ignore_case": False,
        "skip_empty": True,
    },
    "date_offset": {"days": 5, "start_date": "", "weekdays_only": True},
    "csv_columns": {
        "csv_text": "品番,商品名,単価,在庫数\nA01,ノート,240,12\nB02,鉛筆,80,48",
        "columns": ["商品名", "在庫数"],
        "delimiter": ",",
    },
}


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


def _csv_rows(csv_text: str, delimiter: str):
    reader = csv.reader(
        io.StringIO(csv_text.lstrip("\ufeff"), newline=""), delimiter=delimiter, strict=True
    )
    try:
        header = [name.strip() for name in next(reader, [])]
        if not header:
            raise Problem("1 行目に CSV の見出しを入力してください。")
        yield reader.line_num, header
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise Problem(f"{reader.line_num} 行目の列数が見出しと一致しません。")
            yield reader.line_num, row
    except csv.Error:
        raise Problem(f"CSV の {reader.line_num} 行目付近の形式を確認してください。") from None


def _column(header: list[str], name: str) -> int:
    if not name or header.count(name) != 1:
        raise Problem("指定した列名が見つからないか、同名の列が複数あります。")
    return header.index(name)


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
    rows = _csv_rows(csv_text, delimiter)
    _, header = next(rows)
    column = column.strip()
    index = _column(header, column) if column else None
    values = []
    count = 0
    for line_num, row in rows:
        count += 1
        if index is not None and row[index].strip():
            try:
                number = float(row[index].strip())
                if not math.isfinite(number):
                    raise ValueError
            except ValueError:
                raise Problem(f"{line_num} 行目の集計対象に数値以外の値があります。") from None
            values.append(number)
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


def _distinct_keys(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise Problem("JSON に同名のキーが複数あります。重複を解消してください。")
    return data


def _decimal_number(token: str):
    # A formatter must not silently round a high-precision decimal.
    number = float(token)
    if not math.isfinite(number) or Decimal(str(number)) != Decimal(token):
        raise Problem("JSON に正確に表せない数値があります。文字列として入力してください。")
    return number


@tool(
    name="JSON の整形",
    description="JSON の構文を確認し、字下げやキーの並べ替えで読みやすく整えます。",
    category="データ整形",
    schedulable=True,
    allow_ai=True,
    timeout=30,
)
def format_json(
    text: Annotated[str, "整形する JSON テキスト"],
    indent: Annotated[Literal[2, 4, 0], "字下げの空白数（0 は改行なし）"] = 2,
    sort_keys: Annotated[bool, "キーを昇順に並べる"] = False,
) -> str:
    try:
        data = json.loads(
            text.removeprefix("\ufeff"),
            object_pairs_hook=_distinct_keys,
            parse_float=_decimal_number,
            parse_constant=_decimal_number,
        )
    except json.JSONDecodeError as exc:
        raise Problem(f"JSON の {exc.lineno} 行 {exc.colno} 列付近の構文を確認してください。") from None
    except (ValueError, RecursionError, InvalidOperation):
        raise Problem("JSON の数値の桁数または入れ子が上限を超えています。") from None
    json_bytes(data, MAX_RESULT, "JSON")
    result = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=sort_keys,
        indent=indent or None,
        separators=None if indent else (",", ":"),
    )
    json_bytes(result, MAX_RESULT, "整形結果")
    return result


@tool(
    name="重複行の整理",
    description="同じ内容の行を最初の 1 行だけ残し、元の順序で一覧にします。",
    category="テキスト",
    schedulable=True,
    allow_ai=True,
    timeout=30,
)
def unique_lines(
    text: Annotated[str, "1 行に 1 件ずつ入力"],
    trim: Annotated[bool, "行の前後の空白を取り除く"] = True,
    ignore_case: Annotated[bool, "英字の大文字・小文字を区別しない"] = False,
    skip_empty: Annotated[bool, "空行を取り除く"] = True,
) -> str:
    lines = {}
    for raw in text.splitlines():
        line = raw.strip() if trim else raw
        if line or not skip_empty:
            lines.setdefault(line.casefold() if ignore_case else line, line)
    return "\n".join(lines.values())


@tool(
    name="日付の計算",
    description="基準日から指定した日数だけ前後の日付と曜日を求めます。土日を除く計算もできます。",
    category="日付",
    schedulable=True,
    allow_ai=True,
    timeout=30,
)
def date_offset(
    days: Annotated[int, "日数（過去は負の数、前後 36,500 日まで）"],
    start_date: Annotated[str, "基準日（YYYY-MM-DD、空欄なら実行日の日本時間）"] = "",
    weekdays_only: Annotated[bool, "土日を除く（祝日は平日として数えます）"] = False,
) -> dict:
    if not -36500 <= days <= 36500:
        raise Problem("日数は -36,500 から 36,500 までで指定してください。")
    start_date = start_date.strip()
    try:
        if start_date:
            start = date.fromisoformat(start_date)
            if start.isoformat() != start_date:
                raise ValueError
        else:
            start = datetime.now(timezone(timedelta(hours=9))).date()
    except ValueError:
        raise Problem("基準日は YYYY-MM-DD 形式で実在する日付を指定してください。") from None
    try:
        result = start
        if weekdays_only:
            step = timedelta(days=1 if days > 0 else -1)
            remaining = abs(days)
            while remaining:
                result += step
                if result.weekday() < 5:
                    remaining -= 1
        else:
            result += timedelta(days=days)
    except OverflowError:
        raise Problem("計算後の日付が 1〜9999 年の範囲を超えています。") from None
    return {
        "start_date": start.isoformat(),
        "date": result.isoformat(),
        "weekday": "月火水木金土日"[result.weekday()] + "曜日",
        "days": days,
        "weekdays_only": weekdays_only,
    }


def _spreadsheet_cell(value: str) -> str:
    # Keep signed decimals usable, but quote formula-like cells for spreadsheet users.
    if value.startswith(("\n", "\r", "\t")) or (
        value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        and not re.fullmatch(r"[+-][0-9]+(?:\.[0-9]+)?", value)
    ):
        return "'" + value
    return value


@tool(
    name="CSV の列を抽出",
    description="見出しを指定して必要な列だけを順番に取り出します。数式に見える値には先頭に ' を付けます。",
    category="データ整形",
    schedulable=True,
    allow_ai=True,
    timeout=30,
)
def csv_columns(
    csv_text: Annotated[str, "見出し行とデータを含む CSV テキスト"],
    columns: Annotated[list[str], '抽出する列名を順番に指定（例 ["商品名","在庫数"]）'],
    delimiter: Annotated[Literal[",", ";", "\t"], "区切り文字"] = ",",
) -> str:
    columns = [name.strip() for name in columns]
    if not 1 <= len(columns) <= 100 or len(set(columns)) != len(columns):
        raise Problem("抽出する列名は重複しないように 1〜100 件で指定してください。")
    rows = _csv_rows(csv_text, delimiter)
    _, header = next(rows)
    indices = [_column(header, name) for name in columns]
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=delimiter)
    writer.writerow(_spreadsheet_cell(name) for name in columns)
    for _, row in rows:
        writer.writerow(_spreadsheet_cell(row[index]) for index in indices)
    result = output.getvalue()
    json_bytes(result, MAX_RESULT, "抽出結果")
    return result


TOOLS = (text_stats, csv_summary, format_json, unique_lines, date_offset, csv_columns)
