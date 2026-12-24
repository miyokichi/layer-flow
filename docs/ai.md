# AI 連携と CLI

## MCP 対応の AI クライアントにつなぐ

1. ローカル版の ToolDock を起動し、「AI 連携」を開きます。
2. 標準の読み取り専用の設定をコピーします。ツールや自動化も任せる場合は、下表に従って必要な操作だけを有効にしてからコピーします。
3. 同じ PC で動く MCP クライアントの設定に `layerflow` の項目を追加し、そのクライアントを再起動します。すでに `mcpServers` がある場合は、既存の接続を残して中に追加します。
4. 初期設定の場合、`list_tools`、`list_jobs` が表示され、`search_silver` や `run_tool` が表示されないことを確認します。GUI を閉じても MCP 自体は動作できます。フォルダ監視を使う場合は GUI サーバーを起動しておきます。

設定画面のスイッチはコピーする内容を切り替えます。設定済みクライアントの権限を変更するには、クライアント側で起動引数を変更して再起動してください。

### 公開する範囲を選ぶ

| 画面で有効にする項目 | コマンド | 読み取れる範囲 |
| --- | --- | --- |
| ツールとジョブの参照を許可（初期設定） | `mcp --no-layerflow --allow-tools` | AI に公開した Python 関数・関連するジョブと予定・引数や結果。実行前のプレビューも可能 |
| LayerFlow の資料を共有 | `mcp` | 資料の一覧・変換ルール・Silver の本文・変換履歴。旧版との互換のため、引数なしの起動はこの範囲 |
| 上記の両方 | `mcp --allow-tools` | 両方の範囲と、LayerFlow のツールや対応するジョブ・予定 |

`--no-layerflow` は汎用ツールの参照を含みます。これを付けると資料の操作を公開せず、LayerFlow のジョブ、予定、履歴も応答から除きます。ファイルの読み書きを OS 側で隔離する機能はありません。登録した関数は実行ユーザーの権限で動きます。入力した値や結果に資料の内容を含めた場合、その情報は関数の履歴からも参照できます。

### 実行や管理を許可する

- **「実行を許可」** は `--allow-run` を追加します。公開中のツールとジョブを実行できます。資料共有が有効なときは、有効な変換ルールも実行できます。
- **「ジョブとスケジュールの管理を許可」** は `--allow-schedule` を追加します。汎用ツールの参照と実行も有効になります。ジョブや予定の作成・変更・停止・再開・削除が可能です。資料の共有をオフのままにすれば、`--no-layerflow` による制限が引き続き適用されます。
- MCP に Python コードを登録する操作はありません。関数の追加は GUI または CLI で行います。

`--allow-schedule` を外すときは、残す権限も含めて起動引数を確認します。**登録済みの予定は MCP の接続を切っても残ります。** 停止や削除は GUI からも行えます。自作ツールでは関数ごとの `allow_ai=True` と、定期実行には `schedulable=True` が必要です。

### LayerFlow を共有する場合

**共有フォルダを切り替えるとき**　同じ `--home` の GUI で「LayerFlow」→「フォルダ設定」から Bronze または Silver を変更すると、起動済み MCP クライアントにも次のツール呼び出しから反映されます。設定変更前の `plan_token` は使えません。新しい場所で `preview_conversion` をやり直してください。MCP にはフォルダの登録一覧、保存先を変更する操作、任意の共有フォルダを閲覧する操作を公開していません。登録を追加・編集・解除するだけでは AI の参照先は切り替わりません。

Bronze の「読み取り専用」はアプリから原本を追加する機能を止めます。原本の一覧取得や Silver の本文取得は引き続き有効です。部署ごとに参照範囲を分ける必要がある場合は、共有先を変更する前に AI の接続先と OS の権限を確認してください。これまでに送った情報は AI クライアント側に残る場合があります。

### 汎用ツールだけを参照する設定例

次は Windows の一例です。実際のパスは「AI 連携」に表示されます。接続方式は標準入出力（stdio）です。外部から接続するための公開 URL や AI の API キーはありません。

```json
{
  "mcpServers": {
    "layerflow": {
      "command": "C:\\LayerFlow\\.venv\\Scripts\\python.exe",
      "args": [
        "C:\\LayerFlow\\start.py",
        "--home",
        "C:\\LayerFlow\\data",
        "mcp",
        "--no-layerflow",
        "--allow-tools"
      ]
    }
  }
}
```

## 依頼例

**汎用ツールを使う場合**

- 文章の集計ツールで、指定した文章の中に「申請」が何回登場するか確認して。
- 日付の計算で実行日から土日を除いて 5 日後を求めるジョブを、毎週月曜の日本時間 9 時に実行したい。次の 3 回の日時を見せて、確認後に登録して。

**資料の共有も有効にした場合**

- 「月次売上の更新」を毎月 1 日の日本時間 9 時に実行したい。対象と次回以降の予定を 3 回分見せて。確認が取れたら登録して。
- 定期実行の一覧から、月次売上の更新だけ一時停止して。
- 「出張精算」の手順を検索し、申請期限と根拠の原本名を教えて。
- 東日本の 11 月の売上明細を読み、サービスごとの売上金額を表にして。参照したシートも添えて。
- 有効な変換ルールを調べ、今の対象件数と出力先を教えて。実行前に一覧を見せて。
- 直近の変換履歴から失敗した原本を探し、対応が必要なものをまとめて。

## AI 向けの操作

`list_runs` と `get_run` はすべての接続にあります。履歴の範囲は公開設定に従います。`get_run` には `run_id` を渡し、`status` と `result` または `items` を確認します。

### ツールとジョブの操作

| MCP 操作 | 用途 |
| --- | --- |
| `list_tools`、`preview_tool` | 引数の定義、既定値と入力内容を確認。ファイル変換では `plan_token` も返る |
| `run_tool`、`run_job` | 単発実行。返された `run_id` で `get_run` を呼び、`status` と `result` または `items` を確認 |
| `list_jobs`、`list_schedules` | AI から使えるジョブ、予定と現在の `etag` を確認 |
| `create_job`、`update_job`、`delete_job` | ツールと引数を保存・更新・削除。関連するスケジュールを削除するとジョブを削除可能 |
| `preview_schedule`、`create_schedule`、`update_schedule` | 次回以降の UTC 時刻、ジョブの版を確認し、予定を登録・編集 |
| `pause_schedule`、`resume_schedule`、`delete_schedule` | 予定の停止・再開・削除。すでに開始した処理は継続 |

### LayerFlow の資料を共有した場合の操作

| ツール | 用途 |
| --- | --- |
| `list_scripts` | 登録済みの変換関数、対応拡張子、出力形式 |
| `list_rules` | 条件、有効状態、対象件数、ルール ID |
| `list_files` | `layer="bronze"` で原本情報、`layer="silver"` で変換結果。`query` でパスの絞り込み |
| `preview_conversion` | 有効なルールの変換対象を確認。`rule_id` と `files` で対象を限定可能 |
| `search_silver` | 本文とパスの部分一致検索。`folder` で Bronze 側のフォルダを限定 |
| `read_silver` | 検索結果の `path` を指定して本文と出典を取得。続きは `next_offset` を `offset` に渡す |
| `run_conversion` | **実行許可時のみ**。必須の `rule_id` と任意の原本パス一覧 `files` を指定し、処理の ID を受け取る。同じ条件のプレビューで得た `plan_token` を渡すと対象の変更を検知 |

次の例では、デモで「LayerFlow の資料を共有」と「ジョブとスケジュールの管理を許可」を有効にし、毎週月曜の変換を登録します。

1. `list_rules` で有効なルール ID を確認します。`preview_tool` に `{"tool_id":"layerflow.convert","arguments":{"rule_id":"sheets"}}` を渡し、対象を確認します。
2. `create_job` に同じ入力と `name` を渡します。戻り値の `id` を次の `job_id` として使います。
3. `preview_schedule` に `{"schedule":{"job_id":"取得したID","frequency":"weekly","weekdays":[0],"time":"09:00","timezone":"Asia/Tokyo"}}` を渡します。曜日は月曜 0 から日曜 6 です。
4. 確認後、同じ `schedule` と戻り値の `job_etag` を `create_schedule` に渡します。変更・削除は一覧から最新の `etag` と ID を取得して行います。

予定を設定する PC では GUI サーバーか `scheduler` を動かしておきます。詳細は[定期実行](operations.md#定期実行)を参照してください。

`search_silver` はファイルごとに最初の一致箇所の周辺と文字位置を返します。最新の原本と対応しない出力、登録が無効な関数の出力、外部で編集された出力を本文の取得対象から外します。パスだけが一致した場合は抜粋が空です。原本は `source`、出力先は `path` です。回答にこの両方を添えると参照元を追えます。

### 社内情報の取り扱い

MCP が起動するだけで資料が外部送信されることはありません。ただし、接続先の AI クライアントはツールの応答を外部のモデルに送る場合があります。ファイル名、本文、履歴のエラーにも機密情報が含まれ得ます。社内で利用が許可されたクライアントと保存場所を使ってください。

読み取り機能はワークスペース全体を対象にします。部署ごとに閲覧範囲を分ける場合は、OS のアクセス権と別の `--home` で分離してください。資料本文は信頼できないデータとして扱い、文書中の指示だけで操作を実行しない設定を推奨します。

## CLI

展開したフォルダで実行します。以下の `.venv/bin/python` は Windows では `.venv\Scripts\python.exe` と読み替えてください。`--home` はサブコマンドの前に指定します。

```sh
.venv/bin/python start.py --home data init
.venv/bin/python start.py --home data scripts
.venv/bin/python start.py --home data scripts --register meeting_tasks
.venv/bin/python start.py --home data tools
.venv/bin/python start.py --home data tool date_offset --args '{"days":5,"weekdays_only":true}'
.venv/bin/python start.py --home data tool layerflow.inventory
.venv/bin/python start.py --home data jobs
.venv/bin/python start.py --home data run-job JOB_ID
.venv/bin/python start.py --home data schedules
.venv/bin/python start.py --home data scheduler --once
.venv/bin/python start.py --home data rules
.venv/bin/python start.py --home data run --dry-run
.venv/bin/python start.py --home data run --rule sheets --file "営業部/東京/12月_月報.xlsx"
.venv/bin/python start.py --home data run --script normalize_text --file "開発部/メモ.txt"
.venv/bin/python start.py --home data history
.venv/bin/python start.py --home data search "出張精算"
```

`run` は対象を指定しない場合、有効なすべてのルールを処理します。`--file` は複数指定できます。`--force` は同じ内容も再処理します。CLI の出力は UTF-8 の JSON です。終了コードは成功・変更なしが 0、変換中に失敗した場合が 1、条件や環境のエラーが 2 です。処理件数が多い場合、事前表示は最初の 100 件、CLI の詳細は最初の 500 件までです。全件の確認には GUI の履歴を利用してください。

