"""Local, file-to-directory converters. Imports are lazy to keep startup inexpensive."""

from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import date, datetime, time
from pathlib import Path

from .paths import INVALID, MAX_OUTPUT, Problem
from .registry import converter


def _check_package(source: Path):
    if not zipfile.is_zipfile(source):
        raise Problem("Office ファイルを開けません。パスワード、破損、拡張子を確認してください。")
    with zipfile.ZipFile(source) as archive:
        if len(archive.filelist) > 20000 or sum(f.file_size for f in archive.filelist) > MAX_OUTPUT:
            raise Problem("展開後の Office ファイルが大きすぎます。分割してお試しください。")
        if any(entry.flag_bits & 1 for entry in archive.filelist):
            raise Problem("暗号化された Office ファイルには対応していません。")


def _text(dest: Path, content: str) -> None:
    dest.write_text(content.rstrip() + "\n", encoding="utf-8", newline="\n")


def _table(rows) -> str:
    values = [
        [str(cell).replace("|", r"\|").replace("\r", "").replace("\n", "<br>").strip() for cell in row]
        for row in rows
    ]
    if not values or not values[0]:
        return ""
    values.insert(1, ["---"] * len(values[0]))
    return "\n".join("| " + " | ".join(row) + " |" for row in values)


def _legacy_ppt(source: Path, dest: Path) -> Path:
    """Convert a legacy binary .ppt with a separate, macro-restricted office profile."""
    candidates = [
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        str(Path(os.getenv("PROGRAMFILES", r"C:\Program Files")) / "LibreOffice/program/soffice.exe"),
    ]
    office = next((p for p in candidates if p and Path(p).is_file()), None)
    if not office:
        raise Problem(
            "旧形式 .ppt には LibreOffice が必要です。PowerPoint で .pptx に保存しても使えます。"
        )
    profile = dest / "profile"
    (profile / "user").mkdir(parents=True)
    (profile / "user/registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry">'
        '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
        '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>'
        "</item></oor:items>",
        encoding="utf-8",
    )
    try:
        result = subprocess.run(
            [
                office,
                f"-env:UserInstallation={profile.as_uri()}",
                "--headless",
                "--norestore",
                "--convert-to",
                "pptx",
                "--outdir",
                str(dest),
                str(source),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=110,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise Problem("LibreOffice での変換がタイムアウトしました。") from None
    target = dest / (source.stem + ".pptx")
    if result.returncode or not target.exists():
        raise Problem("旧形式のスライドを開けません。PowerPoint で .pptx として保存してください。")
    return target


def _slide_blocks(shapes, title_id):
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for shape in shapes:
        if shape.shape_id == title_id:
            continue
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _slide_blocks(shape.shapes, None)
        elif shape.has_table:
            yield _table([cell.text for cell in row.cells] for row in shape.table.rows)
        elif shape.has_text_frame:
            lines = []
            for p in shape.text_frame.paragraphs:
                line = p.text.replace("\v", "\n").strip()
                if line:
                    lines.append(("  " * p.level + "- " if p.level else "") + line)
            if lines:
                yield "\n\n".join(lines)


@converter(
    name="PowerPoint → Markdown",
    extensions=["pptx", "pptm", "ppt"],
    output="Markdown",
    description="スライドごとに見出し、本文、表を抽出します。旧形式の .ppt には LibreOffice が必要です。",
)
def pptx_to_md(source: Path, output_dir: Path) -> None:
    from pptx import Presentation

    with tempfile.TemporaryDirectory(dir=source.parent) as work:
        path = _legacy_ppt(source, Path(work)) if source.suffix.lower() == ".ppt" else source
        _check_package(path)
        presentation = Presentation(str(path))
        sections = []
        has_text = False
        for number, slide in enumerate(presentation.slides, start=1):
            if slide._element.get("show") in ("0", "false"):
                continue
            title = slide.shapes.title
            heading = title.text.strip() if title is not None else ""
            parts = list(_slide_blocks(slide.shapes, title.shape_id if title is not None else None))
            has_text |= bool(heading or any(parts))
            label = f"## {number}" + (f". {heading}" if heading else " 枚目")
            sections.append("\n\n".join([label, *parts]))
        if not has_text:
            raise Problem("表示中のスライドに抽出できる文字がありません。画像の OCR は対象外です。")
        _text(output_dir / "slides.md", f"# {source.stem}\n\n" + "\n\n".join(sections))


def _csv_value(value):
    if value is None:
        return ""
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, str) and (
        value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        or value.startswith(("\r", "\t", "\n"))
    ):
        # Avoid accidental evaluation when CSV output is opened by spreadsheet software.
        return "'" + value
    return value


def _write_sheet(dest: Path, index: int, name: str, rows):
    safe_name = INVALID.sub("_", name).strip(" .")[:40] or "Sheet"
    file = dest / f"{index:02d}_{safe_name}.csv"
    count = 0
    with file.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\r\n")
        for row in rows:
            count += len(row)
            if count > 5_000_000:
                raise Problem("シートが大きすぎます。不要な空白行・列を削除してお試しください。")
            writer.writerow(_csv_value(value) for value in row)


@converter(
    name="Excel → CSV",
    extensions=["xlsx", "xlsm", "xls"],
    output="CSV",
    description="表示中のシートを一つずつ UTF-8 の CSV にします。数式を再計算せず、文字列として残します。",
)
def excel_to_csv(source: Path, output_dir: Path) -> None:
    if source.suffix.lower() == ".xls":
        import xlrd

        book = xlrd.open_workbook(str(source), on_demand=True)
        try:

            def value(cell):
                if cell.ctype == xlrd.XL_CELL_DATE:
                    return xlrd.xldate_as_datetime(cell.value, book.datemode)
                if cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    return bool(cell.value)
                return cell.value

            for idx, sheet in enumerate(book.sheets(), 1):
                if not sheet.visibility:
                    _write_sheet(
                        output_dir,
                        idx,
                        sheet.name,
                        ([value(cell) for cell in sheet.row(r)] for r in range(sheet.nrows)),
                    )
        finally:
            book.release_resources()
    else:
        _check_package(source)
        from openpyxl import load_workbook

        book = load_workbook(source, read_only=True, keep_links=False, data_only=False)
        try:
            for idx, sheet in enumerate(book.worksheets, 1):
                if sheet.sheet_state == "visible":
                    if (sheet.max_row or 1) * (sheet.max_column or 1) > 5_000_000:
                        raise Problem("シートが大きすぎます。不要な空白行・列を削除してお試しください。")
                    _write_sheet(output_dir, idx, sheet.title, sheet.iter_rows(values_only=True))
        finally:
            book.close()


@converter(
    name="Word → Markdown",
    extensions=["docx"],
    output="Markdown",
    description="段落、見出し、表を本文の順に並べ、検索しやすいテキストに変換します。",
)
def docx_to_md(source: Path, output_dir: Path) -> None:
    _check_package(source)
    from docx import Document
    from docx.table import Table

    blocks = []
    for item in Document(str(source)).iter_inner_content():
        if isinstance(item, Table):
            blocks.append(_table([cell.text for cell in row.cells] for row in item.rows))
        elif body := item.text.strip():
            style = item.style.name if item.style else ""
            heading = re.search(r"(?:heading|見出し)\s*([1-9])", style, flags=re.IGNORECASE)
            if heading:
                body = "#" * min(6, int(heading[1])) + " " + body
            elif style == "Title":
                body = "# " + body
            elif style.startswith("List Bullet"):
                body = "- " + body
            blocks.append(body)
    if not any(blocks):
        raise Problem("本文に抽出できる文字がありません。")
    _text(output_dir / "document.md", "\n\n".join(blocks))


@converter(
    name="PDF → テキスト",
    extensions=["pdf"],
    output="TXT",
    description="ページ番号を付けて本文を抽出します。画像のみのスキャン PDF は対象外です。",
)
def pdf_to_text(source: Path, output_dir: Path) -> None:
    from pypdf import PdfReader

    book = PdfReader(str(source))
    if book.is_encrypted and not book.decrypt(""):
        raise Problem("PDF にパスワードが設定されています。")
    pages, has_text = [], False
    for index, page in enumerate(book.pages, 1):
        body = (page.extract_text() or "").strip()
        has_text |= bool(body)
        pages.append(f"--- {index} ページ ---\n{body}")
    if not has_text:
        raise Problem("PDF から文字を抽出できません。画像のみの場合は OCR が必要です。")
    _text(output_dir / "pages.txt", "\n\n".join(pages))


@converter(
    name="テキスト → UTF-8",
    extensions=["txt", "md", "csv", "tsv"],
    output="UTF-8",
    description="UTF-8、CP932、BOM 付き UTF-16 の文書を UTF-8 に統一します。",
)
def normalize_text(source: Path, output_dir: Path) -> None:
    data = source.read_bytes()
    for encoding in (
        ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp932")
    ):
        try:
            body = data.decode(encoding)
            if "\x00" not in body:
                break
        except UnicodeDecodeError:
            pass
    else:
        raise Problem("文字コードを判定できません。UTF-8 または CP932 形式でお試しください。")
    ext = source.suffix.lower()
    target = output_dir / ("text" + ext)
    if ext in (".csv", ".tsv"):
        delimiter = "," if ext == ".csv" else "\t"
        with target.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=delimiter)
            for row in csv.reader(io.StringIO(body, newline=""), delimiter=delimiter):
                writer.writerow(_csv_value(value) for value in row)
    else:
        target.write_text(body.replace("\r\n", "\n").replace("\r", "\n"), encoding="utf-8", newline="\n")


BUILTINS = (pptx_to_md, excel_to_csv, docx_to_md, pdf_to_text, normalize_text)
