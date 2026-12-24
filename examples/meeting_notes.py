"""このファイルを plugins にコピーして「スクリプト」画面で登録します。"""

from pathlib import Path

from layerflow import converter


@converter(
    name="議事メモから TODO を抽出",
    extensions=[".txt", ".md"],
    output="Markdown",
    description="TODO: または TODO：で始まる行だけを抜き出します。",
)
def meeting_tasks(source: Path, output_dir: Path) -> None:
    lines = source.read_text(encoding="utf-8-sig").splitlines()
    tasks = [line.strip()[5:].strip() for line in lines if line.strip().startswith(("TODO:", "TODO："))]
    body = "\n".join("- [ ] " + task for task in tasks if task) or "未完了の項目はありません。"
    (output_dir / "tasks.md").write_text(f"# {source.stem}\n\n{body}\n", encoding="utf-8")
