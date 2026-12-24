# ToolDock の構成

たとえば、日付を計算する Python 関数が **ツール**、その関数に「土日を除いて 5 日後」という引数を付けて保存したものが **ジョブ** です。**スケジュール** はジョブを起動する時刻と繰り返し方を決めます。単発でツールを試すこともでき、どの経路の処理も **実行履歴** に残ります。

```mermaid
flowchart TD
    gui["日本語 GUI / ローカル HTTP API"] --> platform["Platform"]
    ai["AI エージェント / MCP"] --> platform
    cli["CLI"] --> platform
    scheduler["スケジューラー"] --> platform
    platform <--> registry["ツール定義・引数・利用権限"]
    platform <--> jobs["SQLite / ジョブ・スケジュール"]
    scheduler --> jobs
    platform --> runner["Runner / 実行管理"]
    runner --> fn["Python 関数 / @tool"]
    runner --> documents["LayerFlow / 変換・検索・棚卸し"]
    documents --> file["ファイル変換 / @converter"]
    documents <--> storage["Bronze と Silver"]
    runner --> log["SQLite / 実行履歴と結果"]
```

## 画面とデータの読み込み

- `static/workspace.js` がホーム、ツールとジョブの検索、クイック実行、設定を担当します。ホームなどの `GET /api/snapshot?platform_only=true` はローカルの登録情報、ジョブ、予定、実行状況を返します。共有フォルダのファイル一覧と本文は走査しません。
- `activity.py` は直近の実行、日本時間の 14 日分の日別集計、直近 30 日分のツール別集計を返します。`GET /api/runs` では種類（`group`）、実行方法（`origin`）、状態（`status`）で絞り込んでからページを切り出します。
- 資料管理は「アプリ」内の [LayerFlow](layerflow.md) に集約しています。概要、ファイル一覧、変換ルールでは資料のカタログを読み込みます。「フォルダ設定」は一覧の走査を省けるので、共有先の接続を変更する場合は `#settings` に直接移動できます。
- AI の `mcp --no-layerflow` は、公開を許可した汎用ツールと関連するジョブ・予定・履歴に限定します。資料用の MCP 操作は登録しません。GUI の軽量な読み込みオプションとは別の権限設定です。

### フォルダ登録と切り替え

`GET /api/locations/presets` は使用先に関係なくワークスペースの登録一覧を返します。`POST` で `pair`、`bronze`、`silver` の各種類を登録し、編集・解除は `/api/locations/presets/{id}?etag=...` に `PUT` または `DELETE` を送ります。登録内容は SQLite の `folder_presets` に保存します。登録時には使用中の `locations` とその `revision` を変更しません。

GUI は選択したパス、入力の読み取り専用設定、使用先の `revision`、選択元の ID と `etag` の対応表 `preset_versions` を `POST /api/locations/check` に送り、確認後に `PUT /api/locations` で反映します。反映時にも内容を検証し、保存先の変更と監視・予定の停止を同じトランザクションで行います。MCP に登録一覧や保存先を変更する操作は公開しません。

## 拡張する場所

| 目的 | 担当 |
| --- | --- |
| 社内用の計算や集計を追加する | `plugins/*.py` の [`@tool`](tools.md)。引数の型からフォームと JSON Schema を生成 |
| 変換処理を追加する | [`@converter`](plugins.md)。原本のコピーと一時出力フォルダを受け取る |
| LayerFlow 自身の機能を使う | `adapters.py` が `layerflow.convert`、`layerflow.search`、`layerflow.inventory` と各変換関数を共通のツール定義に変換 |
| 呼び出し元を追加する | `web.py`、`ai.py`、`cli.py` と同じように `Platform` をリクエスト単位で生成する |
| 実行日時の扱いを変更する | `automation.py` が予定の保存・時刻計算・実行の重複防止を担当。`platform.py` の `Scheduler` が予定を確認 |
| 起動方法や実行結果の扱いを変更する | `execution.py` が共通のロック・起動・キャンセル・完了を管理。`store.py` が履歴を永続化 |

## 実行までの流れ

1. `registry.py` が登録ファイルを構文解析し、承認済みのハッシュと照合します。`tool_schema.py` が引数の型とサイズを検証します。
2. `Platform.preview` は引数を検証し、変換の場合は対象ファイルと出力先も確認します。確認時の `revision` と `plan_token` を実行時に渡すと変更を検出できます。
3. ジョブにはツール ID、引数、版を保存します。ルールによる変換ではルールの設定と変換関数の版も組み込みます。予定を作る時点ではファイルの一覧を固定しません。
4. 実行時に `Runner.dispatch` がワークスペースのロックを取り、現在の許可と定義を確認したうえで処理を開始します。Python 関数は別プロセスで実行します。組み込みの検索と棚卸しはアプリ内で動作します。
5. 実行履歴には実行経路、ツール ID、引数、結果、該当するジョブとスケジュールの ID を記録します。変換ではファイルごとの結果を使い、正常に作成できた出力を Silver に反映します。従来の一括変換・選択変換・フォルダ監視も同じ実行ロックと履歴を使います。

## 運用の境界

ジョブ・予定・履歴は従来どおり Bronze と Silver の組み合わせで区切ります。汎用ジョブにも同じ区切りを適用し、別の保存先に切り替えたときに以前の予定が起動することを防ぎます。

同じ PC で GUI、MCP、コマンドが同じ `--home` を参照する構成です。データベースと `plugins` は信頼できるローカルの場所に置きます。Bronze と Silver は共有フォルダを指定できます。外部アクセス用の認証機能は備えていません。定期実行を続ける方法は[運用ガイド](operations.md#定期実行)、AI への公開範囲は[接続ガイド](ai.md)にまとめています。
