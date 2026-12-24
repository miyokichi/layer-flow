# AI 連携と CLI

## MCP 対応の AI クライアントにつなぐ

1. LayerFlow を一度起動し、「AI 連携」を開きます。
2. 標準の読み取り専用の設定をコピーします。ツールや自動化も任せる場合は、下表に従って必要な操作だけを有効にしてからコピーします。
3. 同じ PC で動く MCP クライアントの設定に `layerflow` の項目を追加し、そのクライアントを再起動します。すでに `mcpServers` がある場合は、既存の接続を残して中に追加します。
4. ツール一覧に `list_rules` と `search_silver` が表示されることを確認します。GUI を閉じても MCP 自体は動作できます。フォルダ監視を使う場合は GUI サーバーを起動しておきます。

設定画面のスイッチはコピーする内容を切り替えます。設定済みクライアントの権限を変更するには、クライアント側で起動引数を変更して再起動してください。

| 起動引数 | 追加する権限 |
| --- | --- |
| `--allow-tools` | AI 対応ツールとそのジョブ、スケジュール、引数や結果の参照、プレビュー |
| `--allow-run` | 有効な変換ルールの実行。`--allow-tools` と併用するとツールとジョブも実行可能 |
| `--allow-schedule` | 上記の両権限に加え、ジョブやスケジュールの作成・変更・停止・再開・削除 |

`--allow-schedule` を外すときは、残す権限も含めて起動引数を確認します。**登録済みの予定は MCP の接続を切っても残ります。** 停止や削除は GUI からも行えます。自作ツールでは関数ごとの `allow_ai=True` と、定期実行には `schedulable=True` が必要です。

**共有フォルダを切り替えるとき**　同じ `--home` の GUI で「設定」→「フォルダ設定」から Bronze または Silver を変更すると、起動済み MCP クライアントにも次のツール呼び出しから反映されます。設定変更前の `plan_token` は使えません。新しい場所で `preview_conversion` をやり直してください。MCP には保存先を変更する操作や任意の共有フォルダを閲覧する操作を公開していません。

Bronze の「読み取り専用」はアプリから原本を追加する機能を止めます。原本の一覧取得や Silver の本文取得は引き続き有効です。部署ごとに参照範囲を分ける必要がある場合は、共有先を変更する前に AI の接続先と OS の権限を確認してください。これまでに送った情報は AI クライアント側に残る場合があります。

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
        "mcp"
      ]
    }
  }
}
```

### 依頼例

- 「月次売上の更新」を毎月 1 日の日本時間 9 時に実行したい。対象と次回以降の予定を 3 回分見せて。確認が取れたら登録して。
- 定期実行の一覧から、月次売上の更新だけ一時停止して。
- 文章の集計ツールを使って、指定した文章の中に「申請」が何回登場するか確認して。

- 「出張精算」の手順を検索し、申請期限と根拠の原本名を教えて。
- 東日本の 11 月の売上明細を読み、サービスごとの売上金額を表にして。参照したシートも添えて。
- 有効な変換ルールを調べ、今の対象件数と出力先を教えて。実行前に一覧を見せて。
- 直近の変換履歴から失敗した原本を探し、対応が必要なものをまとめて。

## AI 向けの操作

| ツール | 用途 |
| --- | --- |
| `list_scripts` | 登録済みの変換関数、対応拡張子、出力形式 |
| `list_rules` | 条件、有効状態、対象件数、ルール ID |
| `list_files` | `layer="bronze"` で原本情報、`layer="silver"` で変換結果。`query` でパスの絞り込み |
| `preview_conversion` | 有効なルールの変換対象を確認。`rule_id` と `files` で対象を限定可能 |
| `search_silver` | 本文とパスの部分一致検索。`folder` で Bronze 側のフォルダを限定 |
| `read_silver` | 検索結果の `path` を指定して本文と出典を取得。続きは `next_offset` を `offset` に渡す |
| `list_runs` | 最近の変換履歴を確認 |
| `get_run` | `run_id` からファイルごとの状態、エラー、出力先を確認 |
| `run_conversion` | **実行許可時のみ**。必須の `rule_id` と任意の原本パス一覧 `files` を指定し、処理の ID を受け取る。同じ条件のプレビューで得た `plan_token` を渡すと対象の変更を検知 |

### ツールとジョブの操作

| MCP 操作 | 用途 |
| --- | --- |
| `list_tools`、`preview_tool` | 引数の定義、既定値と入力内容を確認。ファイル変換では `plan_token` も返る |
| `run_tool`、`run_job` | 単発実行。返された `run_id` で `get_run` を呼び、`status` と `result` または `items` を確認 |
| `list_jobs`、`list_schedules` | AI から使えるジョブ、予定と現在の `etag` を確認 |
| `create_job`、`update_job`、`delete_job` | ツールと引数を保存・更新・削除。関連するスケジュールを削除するとジョブを削除可能 |
| `preview_schedule`、`create_schedule`、`update_schedule` | 次回以降の UTC 時刻、ジョブの版を確認し、予定を登録・編集 |
| `pause_schedule`、`resume_schedule`、`delete_schedule` | 予定の停止・再開・削除。すでに開始した処理は継続 |

デモで毎週月曜に変換する流れは次のとおりです。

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

