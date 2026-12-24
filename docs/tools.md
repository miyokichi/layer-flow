# Python ツールを作って使う

ToolDock では 1 つの登録済み関数を GUI、CLI、MCP 対応の AI から利用できます。同じ条件で繰り返すときは **ツールと引数をジョブとして保存** し、必要に応じてジョブにスケジュールを設定します。

| やりたいこと | 関数の形式 | 結果の保存先 |
| --- | --- | --- |
| 金額を集計する、文章を調べる | `@tool` で名前付きの引数を受け取り、JSON で表せる値を返す | 実行履歴 |
| Bronze の文書を読み、複数のファイルを作る | `@converter` で原本のコピーと出力用フォルダを受け取る | Silver と実行履歴 |

## 標準ツールを試す

「ツール」から「実行」→「入力例を使う」を選びます。

| ツール ID | 入力と結果 |
| --- | --- |
| `text_stats` | 文章と任意のキーワードから行数・文字数・出現回数を集計 |
| `csv_summary` | CSV または TSV と列名から、数値の合計や平均を計算 |
| `csv_columns` | 表から指定した列を指定順で抽出 |
| `format_json` | JSON 文字列のインデントやキーの並びを整形 |
| `unique_lines` | 空行・空白・英字の大小の扱いを選び、最初に出現した順に重複行を整理 |
| `date_offset` | 開始日と日数から日付・曜日を計算。開始日が空なら実行日の日本時間が基準。土日を除く設定でも祝日は数えます |

## 自分の関数を登録する

次の内容を UTF-8 で `data/plugins/low_stock.py` に保存します。ここでは在庫数が基準以下の商品名を返します。標準以外のワークスペースを使う場合は、その中の `plugins` フォルダに保存してください。

```python
from typing import Annotated

from layerflow import tool


@tool(
    name="補充が必要な商品",
    description="在庫が基準以下の商品を名前順に並べます。",
    category="在庫管理",
    version="1",
    schedulable=True,
    allow_ai=False,
    timeout=30,
)
def low_stock(
    stock: Annotated[dict[str, int], "商品名と在庫数"],
    threshold: Annotated[int, "補充の基準"] = 5,
) -> list[str]:
    if threshold < 0 or any(qty < 0 for qty in stock.values()):
        raise ValueError("在庫数と基準は 0 以上で入力してください。")
    return sorted(name for name, qty in stock.items() if qty <= threshold)
```

GUI の「ツール」で登録候補を再読み込みし、ファイル全体を確認して `low_stock` を登録します。「実行」で `stock` に `{"鉛筆":3,"消しゴム":12}` を入力し、`threshold` を初期値の 5 にすると、結果は `["鉛筆"]` です。

CLI でも同じ操作ができます。以下はプロジェクト直下で仮想環境を有効にした Bash の例です。別のワークスペースを使うときは各コマンドの `start.py` の直後に `--home /path/to/workspace` を加えます。

```bash
python start.py scripts
python start.py scripts --register low_stock
python start.py tools
python start.py tool low_stock --args '{"stock":{"鉛筆":3,"消しゴム":12}}' --dry-run
python start.py tool low_stock --args '{"stock":{"鉛筆":3,"消しゴム":12}}'
```

`scripts --register ID` はその時点のファイルを承認します。`tools` で公開された引数の定義を確認できます。`tool ID --args JSON --dry-run` は実行前の引数チェックです。関数内で行う在庫数の範囲チェックなどは本実行時に行われます。

追加の例は [売上集計](../examples/sales_summary.py) です。組み込みの `text_stats` と `csv_summary` は登録作業なしで試せます。

```bash
python start.py tool text_stats --args '{"text":"出張申請と出張精算","keyword":"出張"}'
python start.py tool csv_summary --args '{"csv_text":"商品,金額\n鉛筆,120\nノート,250","column":"金額"}'
```

## `@tool` の仕様

| 設定 | 既定値 | 用途 |
| --- | --- | --- |
| `name` | 必須 | 表示名。1〜80 文字 |
| `id` | 関数名 | 英小文字で始め、英小文字・数字・`_` で 64 文字まで。組み込み・変換関数を含めて一意にする |
| `description` | 空文字 | 何を受け取り、何を返すか。1,000 文字まで |
| `category` | `"汎用"` | 分類名。1〜80 文字 |
| `version` | `"1"` | 版を表す 1〜80 文字の文字列 |
| `schedulable` | `True` | 定期実行を許可。毎回人の判断が必要な処理では `False` |
| `allow_ai` | `False` | MCP 経由での利用を許可。AI に渡してよい入出力か確認してから `True` にする |
| `timeout` | `180` | 1〜3600 秒の整数。ワークスペースの `timeout_seconds` と短い方を適用 |

トップレベルの同期関数に `@tool(...)` を付けます。デコレーターの設定と引数の初期値はリテラルで書きます。各引数に型を付け、名前で渡せるようにしてください。`*` の後に置くキーワード専用引数も使えます。位置専用引数、`*args`、`**kwargs`、`async def`、`yield` は使えません。

| Python の型 | JSON での例 | 入力の扱い |
| --- | --- | --- |
| `str`、`int`、`float`、`bool` | `"東京"`、`12`、`1.5`、`true` | 数字の文字列や真偽値を整数としては受け付けません。`float` には整数も渡せます |
| `list[T]`、`dict[str, T]` | `[1,2]`、`{"東京":12}` | 要素ごとに型を確認します。入れ子にできます |
| `Literal["sum", "max"]` | `"sum"` | 同じ型の文字列、整数、真偽値から選びます |
| `Optional[int]` または `int \| None` | `null`、`12` | `null` を渡せます。省略を許可する場合は初期値も指定します |
| `Annotated[int, "補充の基準"]` | `5` | GUI や引数の定義に説明文を付けます |

関数からは文字列、有限の数値、真偽値、`None`、リスト、文字列キーの辞書を返します。入力は初期値を含めて 128 KiB、出力は 256 KiB までです。いずれも UTF-8 の JSON にしたときのサイズで、入れ子は 32 階層までです。日時は ISO 8601 の文字列にするなど、独自の型は関数内で変換してください。

## Bronze から Silver へ変換する

ファイル単位で処理する場合は `@converter` を使います。次の関数は UTF-8 のテキストの行数を Silver に出力します。

```python
from pathlib import Path

from layerflow import converter


@converter(name="行数の集計", extensions=[".txt"], output="TXT")
def line_count(source: Path, output_dir: Path) -> None:
    with source.open(encoding="utf-8-sig") as stream:
        count = sum(1 for _ in stream)
    (output_dir / "count.txt").write_text(str(count), encoding="utf-8")
```

`source` は原本のコピー、`output_dir` は一時フォルダです。生成物はこのフォルダの中に書いてください。成功したら LayerFlow が Silver に反映します。対象フォルダや拡張子の絞り込みは変換ルールで設定できます。詳しくは [変換関数の作り方](plugins.md) を参照してください。

登録した変換関数を直接呼ぶこともできます。上の例を `data/plugins/line_count.py` に保存し、Bronze 内の `議事録` フォルダに UTF-8 の `.txt` ファイルを用意した場合は、次の手順で対象を確認して実行します。

```bash
python start.py scripts --register line_count
python start.py tool line_count --args '{"folder":"議事録","pattern":"*.txt"}' --dry-run
python start.py tool line_count --args '{"folder":"議事録","pattern":"*.txt"}'
```

LayerFlow 自体の機能もツールとして利用できます。`layerflow.inventory` は原本や変換結果の件数を集計し、`layerflow.search` は `query` で指定した語を Silver 内で検索します。`layerflow.convert` は保存済みの変換ルールを実行します。

## ジョブとスケジュール

1. 「ジョブ」→「ジョブを作成」でツールを選び、引数と名前を保存します。
2. 「実行」で結果を確認し、「定期実行」で間隔、毎日、毎週、毎月から実行条件を選びます。時刻指定には日本時間か UTC を使います。
3. 次回の実行日時を確認して保存し、ToolDock の GUI サーバーを起動しておきます。ブラウザを閉じてもサーバーが動いていれば実行されます。

GUI サーバーを使わずに定期実行する場合は `python start.py scheduler` を起動しておきます。`python start.py scheduler --once` は期限を迎えたジョブを一度確認して終了します。MCP クライアントを接続しただけでは定期実行は始まりません。

**保存した引数は固定です。** 上の例を繰り返すと同じ在庫数を集計します。毎回新しい資料を処理したい場合は、対象フォルダを指定した変換や、実行時に最新データを読む信頼済みの関数を使ってください。

## AI から使う

MCP クライアントの起動引数で操作範囲を指定します。最初は読み取り専用で一覧を確認し、必要な権限だけを追加してください。引数の変更はクライアントを再起動すると反映されます。

| 起動時の引数 | 許可する操作 |
| --- | --- |
| `mcp --no-layerflow --allow-tools` | 画面の初期設定。AI に公開した汎用ツールとそのジョブ・予定・履歴の参照とプレビュー |
| `mcp --no-layerflow --allow-schedule` | 上記の範囲で実行やジョブ・予定の管理も許可 |
| `mcp` | 資料の検索や変換ルールの確認など、従来の読み取り操作 |
| `mcp --allow-tools` | 資料を共有し、`list_tools`、`list_jobs`、`list_schedules`、`preview_tool`、`preview_schedule` で候補や実行条件を確認。AI に公開した関数の結果も参照可能 |
| `mcp --allow-run` | `run_conversion` で有効な変換ルールを実行 |
| `mcp --allow-tools --allow-run` | 上記に加えて `run_tool`、`run_job` で公開されたツールやジョブを実行 |
| `mcp --allow-schedule` | 上の両権限を含み、さらにジョブやスケジュールを管理 |

追加した `@tool` には関数側の許可も必要です。上の `low_stock` を AI に公開する場合は、`allow_ai=True` に変更して再登録します。定期実行には `schedulable=True` も必要です。MCP の起動引数を変更しても保存済みの予約は残るため、不要な予約は GUI で停止または削除してください。

AI からのファイル変換には、有効なルールを指定する `layerflow.convert` を使います。引数は `{"rule_id":"対象のルールID","force":false}` です。変換関数の ID を直接指定する操作は GUI と CLI で行います。

たとえば AI に「有効な変換ルールを調べて、営業部の月報を毎週月曜の日本時間 9 時に変換する案を作って。対象と次の 3 回の日時を確認してから登録する」と依頼できます。接続手順は [AI 連携と CLI](ai.md) にあります。

## 安全な運用と更新

- **コードを実行する権限**　候補の一覧取得では Python ファイルを構文解析します。実行時はファイル全体のトップレベル処理やインポートも動きます。ワーカーは別プロセスで、OS 上では起動ユーザーと同じ権限を持ちます。共有の投稿先から分離した `plugins` に、内容を確認したコードだけを配置してください。
- **ファイルの更新**　`plugins` 直下に 1 MiB 以下の通常の `.py` ファイルを置きます。`_` または `.` で始まるファイルは登録候補から外れます。ファイルを編集すると、同じファイルに入っている全関数が再承認まで停止します。再登録後は関連するジョブの設定を確認して保存し、必要なスケジュールを再開してください。
- **依存関係**　追加パッケージは起動用の仮想環境に導入します。承認時のハッシュは登録ファイルだけが対象です。別ファイルの補助関数や依存パッケージを更新したら `version` も変更して再登録してください。
- **データの保存**　ジョブの引数、実行時の引数、関数の結果、失敗時のメッセージはローカルの SQLite データベース（標準は `data/.layerflow/index.sqlite3`）に保存されます。パスワードや API キーを引数、戻り値、例外文に含めないでください。データベースとバックアップのアクセス権も確認してください。
