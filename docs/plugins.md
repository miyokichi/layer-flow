# 変換関数の作り方

ファイルの入出力を扱うツールには `@converter` を使います。集計などの一般的な処理には [@tool のガイド](tools.md) を参照してください。関数は原本 1 ファイルにつき 1 回呼び出され、複数のファイルを出力できます。

## 動かせる例

次のコードを UTF-8 で `data/plugins/clean_text.py` に保存します。保存場所は「設定」で確認できます。

```python
from pathlib import Path
from layerflow import converter


@converter(
    name="空白行を除去",
    extensions=[".txt", ".md"],
    output="TXT",
    version="1",
    description="UTF-8 の原稿から空白行を削除します。",
)
def clean_text(source: Path, output_dir: Path) -> None:
    text = source.read_text(encoding="utf-8-sig")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("本文が空です。")
    (output_dir / "clean.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
```

「ツール」→「ツールを登録」→「再読み込み」→「確認して登録」と進みます。次に、スクリプトの「実行」で対応する原本を試すか、「ルール作成」で対象フォルダや条件を指定します。

**信頼できる Python ファイルだけを追加してください。** 一覧の読み込みでは構文と設定を調べます。実行時にはファイル全体のトップレベルの処理やインポートも実行されます。別プロセスで実行しますが、OS の権限を制限するサンドボックスではありません。原本フォルダや共有の投稿先にプラグインを置かず、`plugins` への書き込みは管理者本人に限定してください。

## 関数の約束

- `@converter(...)` を付けたトップレベルの同期関数を定義します。1 つの Python ファイルに複数の関数を書けます。ファイル名が `_` または `.` で始まるものは登録候補に入りません。
- 第 1 引数は原本の**コピー**の `pathlib.Path` です。ファイル名と拡張子は原本と同じです。親は一時フォルダなので、部署名などの判定はルールに任せます。
- 第 2 引数は空の作業フォルダの `Path` です。この中だけに通常のファイルを作ります。サブフォルダも使えます。戻り値は使いません。リンク、絶対パス、隠しファイル、Windows で使えない名前は避けてください。
- 変換できない場合は分かりやすい例外を投げます。処理中のファイルを公開せず、前回の成功結果を保持します。例外のメッセージは履歴や AI の履歴確認に表示されるため、資料の本文や秘密情報を含めないでください。
- AI 検索やプレビューで使う出力は UTF-8 の `.md`、`.txt`、`.csv`、`.tsv`、`.json`、`.jsonl`、`.xml`、`.yaml`、`.yml`、`.log` にします。ほかの形式もファイルとして保存・ダウンロードできます。
- 依存パッケージは起動用の `.venv` に導入してください。処理用の Python は分離モードで起動するため、ユーザーの `PYTHONPATH` には依存できません。

### デコレーターの引数

| 引数 | 必須 | 意味 |
| --- | --- | --- |
| `name` | はい | 画面の表示名 |
| `extensions` | はい | 対象拡張子のリストまたはタプル。先頭のドットは省略可 |
| `output` | はい | 画面に表示する出力形式。例は `Markdown`、`CSV` |
| `id` | 任意 | 省略時は関数名。先頭に英小文字、以降は英小文字・数字・アンダースコア、最大 64 文字 |
| `version` | 任意 | 版を表す文字列。省略時は `"1"` |
| `description` | 任意 | 一覧に表示する説明文 |

設定はキーワード引数とリテラルで書きます。関数の ID は全プラグインと標準関数の間で一意にします。ID を変えると既存のルールが参照できなくなります。

## 既存の関数を利用する

既存関数を呼ぶ薄い関数を用意します。たとえば `data/plugins/_company.py` に既存の `normalize` があるときは、別ファイルに次のように書きます。

```python
from layerflow import converter


@converter(name="社内書式を整える", extensions=["txt"], output="TXT", version="2")
def company_text(source, output_dir):
    from _company import normalize

    result = normalize(source.read_text("utf-8"))
    (output_dir / "normalized.txt").write_text(result, encoding="utf-8")
```

登録した Python ファイルの内容が変わると、そのファイル内の関数は再登録まで停止します。**別ファイルの補助関数、設定、ライブラリの変更は自動検出しません。** その場合は上記の `version` を更新して再登録するか、手動実行で「変更のないファイルも再変換する」を選びます。

## 保存先

ルール経由の出力は `silver/出力フォルダ/原本の相対パス/生成したファイル` です。出力フォルダを省略した場合とスクリプト単独実行では `silver/関数ID/原本の相対パス/` を使います。ルールの動作を試すときはルールの「実行」を押してください。

変換済みのフォルダは LayerFlow が管理します。追記・編集したいときは別の利用用フォルダへコピーしてください。管理対象外のファイルや編集済みファイルを検出した場合は、上書きを防ぐために停止します。

