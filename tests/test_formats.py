import csv
import shutil
import subprocess
import zipfile

import pytest
from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from layerflow.catalog import Catalog
from layerflow.demo import SAMPLES, load_demo
from layerflow.models import Selection


def converted(engine):
    key = engine.submit(Selection(), background=False)
    return engine.db.run(key)


def test_demo_and_idempotent_seed(engine):
    load_demo(engine)
    load_demo(engine)
    catalog = Catalog(engine)
    snapshot = catalog.snapshot()
    from layerflow.platform import Platform

    platform = Platform(engine)
    assert len(platform.jobs()) == 5
    assert [row["enabled"] for row in platform.schedules()] == [False, False]
    assert len(snapshot["history"]) == 7
    recent = snapshot["history"][:3]
    assert [row["tool_id"] for row in recent] == ["date_offset", "unique_lines", "csv_summary"]
    assert all(row["status"] == "success" and row["origin"] == "demo" for row in recent)
    assert engine.db.run(recent[2]["id"])["result"]["sum"] == 360000
    assert len(snapshot["bronze"]) == 24
    assert len(snapshot["silver"]) == 23
    assert sum(item["status"] == "pending" for item in snapshot["bronze"]) == 3
    assert len(catalog.search("出張精算")) == 2
    assert len(catalog.search("出張精算", folder="人事部")) == 1
    plan = engine.preview(Selection())
    assert (plan["total"], plan["pending"], plan["unchanged"]) == (21, 3, 18)
    job = converted(engine)
    assert (job["success"], job["skipped"], job["failed"]) == (3, 18, 0)
    assert len(catalog.silver()) == 27
    assert converted(engine)["skipped"] == 21


def test_excel_multiple_sheets_hidden_and_safe_values(engine):
    workbook = Workbook()
    workbook.active.title = "全社"
    workbook.active.append(["見出し", "=2*2", "+2", -100, "項目,1", "行\n2"])
    workbook.create_sheet("非表示").sheet_state = "hidden"
    workbook.create_sheet("経理").append(["部門", "経理部"])
    workbook.save(engine.ws.bronze / "営業.XLSX")
    result = converted(engine)
    assert result["success"] == 1
    files = result["items"][0]["files"]
    assert len(files) == 2 and files[0].endswith("01_全社.csv") and files[1].endswith("03_経理.csv")
    with (engine.ws.silver / files[0]).open(encoding="utf-8-sig", newline="") as stream:
        assert next(csv.reader(stream)) == ["見出し", "'=2*2", "'+2", "-100", "項目,1", "行\n2"]


def test_slide_and_word_tables_hidden_slides(engine):
    slides = Presentation()
    main = slides.slides.add_slide(slides.slide_layouts[5])
    main.shapes.title.text = "商品企画"
    table = main.shapes.add_table(2, 1, Inches(1), Inches(1), Inches(5), Inches(1)).table
    table.cell(0, 0).text = "商品"
    table.cell(1, 0).text = "在庫管理"
    hidden = slides.slides.add_slide(slides.slide_layouts[5])
    hidden.shapes.title.text = "非表示のスライド"
    hidden._element.set("show", "0")
    slides.save(engine.ws.bronze / "提案.pptx")

    word = Document()
    word.add_heading("会議メモ", level=2)
    t = word.add_table(2, 1)
    t.cell(0, 0).text = "担当"
    t.cell(1, 0).text = "佐藤|山田"
    word.add_paragraph("おわり")
    word.save(engine.ws.bronze / "打合せ.docx")

    assert converted(engine)["success"] == 2
    sections = {p.name: p.read_text("utf-8") for p in engine.ws.silver.rglob("*.md")}
    assert "## 1. 商品企画" in sections["slides.md"] and "| 在庫管理 |" in sections["slides.md"]
    assert "非表示" not in sections["slides.md"]
    assert "## 会議メモ" in sections["document.md"] and r"| 佐藤\|山田 |" in sections["document.md"]
    assert sections["document.md"].strip().endswith("おわり")


def test_invalid_inputs_fail_individually(engine, source):
    source("壊れたファイル.pptx", b"unreadable")
    source("作成途中.xlsx", b"unreadable")
    source("pdf.pdf", b"unreadable")
    source("写真.png", b"unreadable")
    source("議事録.txt", "テスト".encode("cp932"))
    source("集計.csv", "名前,値\nみかん,100\n".encode("utf-16"))
    result = converted(engine)
    assert result["total"] == 5 and result["failed"] == 3 and result["success"] == 2
    assert Catalog(engine).search("みかん")
    assert Catalog(engine).search("テスト")
    assert all(x["message"] for x in result["items"] if x["status"] == "failed")


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice not installed")
def test_binary_office_formats(engine, tmp_path):
    profile = (tmp_path / "office-profile").as_uri()
    with zipfile.ZipFile(SAMPLES) as archive:
        for new, old in (("xlsx", "xls"), ("pptx", "ppt")):
            name = next(name for name in archive.namelist() if name.endswith(new))
            sample = tmp_path / ("旧形式." + new)
            sample.write_bytes(archive.read(name))
            subprocess.run(
                [
                    "soffice",
                    "-env:UserInstallation=" + profile,
                    "--headless",
                    "--convert-to",
                    old,
                    "--outdir",
                    str(engine.ws.bronze),
                    str(sample),
                ],
                timeout=120,
                check=True,
            )
    result = converted(engine)
    assert result["success"] == 2
    assert Catalog(engine).search("出店計画")
    assert len(Catalog(engine).search("売上金額")) == 2
