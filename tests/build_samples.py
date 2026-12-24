"""Rebuild the synthetic demo fixtures locally with reportlab, never user documents."""

import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from pptx import Presentation
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas


def build():
    target = Path(__file__).parents[1] / "layerflow/samples/demo.zip"
    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for project, detail in (
            ("新店舗の出店計画", "駅前エリアでのテスト出店と来店者インタビュー"),
            ("物流システム改善提案", "出荷照合の自動化による作業時間の短縮"),
            ("法人向けサービス提案", "法人窓口の一本化と定期レポートの提供"),
            ("展示会出展プラン", "体験ブースの設置と商談の事前受付"),
            ("業務効率化プロジェクト", "定例会議の資料作成と共有方法の見直し"),
            ("新規顧客向け説明会", "導入説明会と運用相談会の開催"),
        ):
            doc = Presentation()
            slide = doc.slides.add_slide(doc.slide_layouts[0])
            slide.shapes.title.text = project
            slide.placeholders[1].text = "営業部　|　企画案　　サンプル資料"
            slide = doc.slides.add_slide(doc.slide_layouts[1])
            slide.shapes.title.text = "提案の概要"
            slide.placeholders[1].text = detail + "\n想定期間　3 か月\n担当　営業企画チーム"
            slide = doc.slides.add_slide(doc.slide_layouts[1])
            slide.shapes.title.text = "進め方"
            slide.placeholders[
                1
            ].text = "初月に現状を調査\n2 か月目に試験運用\n3 か月目に結果を評価して報告"
            content = io.BytesIO()
            doc.save(content)
            archive.writestr("営業部/提案資料/" + project + ".pptx", content.getvalue())

        for month in (7, 8, 9, 10, 11, 12):
            book = Workbook()
            for region, factor in [("東日本", 321), ("西日本", 218)]:
                sheet = book.active if region == "東日本" else book.create_sheet()
                sheet.title = region
                sheet.append(["対象月", "サービス", "受注数", "単価", "売上金額"])
                for i, (product, unit) in enumerate(
                    (
                        ("導入支援", 75000),
                        ("基本プラン", 5000),
                        ("法人プラン", 9000),
                        ("保守契約", 32000),
                    )
                ):
                    count = (month + i + 1) * factor % 89 + 5
                    sheet.append([f"2026-{month:02d}", product, count, unit, unit * count])
                for col in "ABCDE":
                    sheet.column_dimensions[col].width = 18
                    sheet[f"{col}1"].fill = PatternFill("solid", fgColor="424676")
                    sheet[f"{col}1"].font = Font(color="FFFFFF", bold=True)
                sheet.freeze_panes = "A2"
            data = io.BytesIO()
            book.save(data)
            prefix = "新規_" if month == 12 else ""
            archive.writestr(
                f"経理部/月次売上/{prefix}売上明細_2026年{month:02d}月.xlsx", data.getvalue()
            )

        for title, body in (
            ("営業企画ミーティング", "来期の提案資料のテンプレートを統一する。"),
            ("広報チーム定例", "次回の社内報で物流システムの取り組みを紹介する。"),
            ("部門横断会議", "出張精算の手順を全社ポータルに掲載する。"),
            ("プロジェクト進捗会議", "金曜日までに試験運用の結果をまとめる。"),
            ("新規サービス検討会", "初期費用と定期費用を分けて試算する。"),
        ):
            word = Document()
            word.add_heading(title, 0)
            word.add_paragraph("社内共有用　／　サンプル議事録")
            word.add_heading("決定事項", 1)
            word.add_paragraph(body)
            word.add_heading("次回までの対応", 1)
            word.add_paragraph("担当チームは資料を共有フォルダに保存し、関係者に連絡する。")
            data = io.BytesIO()
            word.save(data)
            archive.writestr("全社共有/議事録/" + title + ".docx", data.getvalue())

        for title, body in (
            ("出張旅費規程", "出張精算は帰着日から 5 営業日以内に申請します。"),
            ("テレワーク規程", "在宅勤務の予定は原則として前営業日までに登録します。"),
            ("有給休暇の申請手順", "勤怠システムの休暇申請画面で希望日を選択します。"),
            ("社内研修の受講案内", "受講後は完了報告を研修担当者に提出します。"),
        ):
            data = io.BytesIO()
            pdf = canvas.Canvas(data, pagesize=(595, 842), invariant=True)
            pdf.setTitle(title)
            pdf.setFont("HeiseiKakuGo-W5", 12)
            pdf.drawString(50, 750, "人事部　／　サンプル資料")
            pdf.setFont("HeiseiKakuGo-W5", 24)
            pdf.drawString(50, 690, title)
            pdf.setFont("HeiseiKakuGo-W5", 14)
            pdf.drawString(50, 620, body)
            pdf.drawString(50, 585, "不明点がある場合は人事部までお問い合わせください。")
            pdf.save()
            archive.writestr("人事部/社内規程/" + title + ".pdf", data.getvalue())
        for title in ("開発メモ", "作業分担", "リリース手順"):
            archive.writestr(
                "開発部/メモ/" + title + ".txt", f"{title}\nTODO: 試験結果の共有\nTODO: 手順を確認\n"
            )


if __name__ == "__main__":
    build()
