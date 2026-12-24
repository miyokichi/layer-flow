import {$,actions,api,attr,button,cancel,close,confirmBox,esc,fileIcon,iconBtn,link,modal,
  notice,pill,state,stamp,toast} from './ui.js'

const byId=id=>state.data.tools.find(t=>t.id===id)
const sample=`from layerflow import tool


@tool(name="売上合計", category="集計",
      description="単価と個数から売上を計算します。",
      allow_ai=True, schedulable=True)
def total_sales(price: int, count: int = 1) -> dict:
    return {"total": price * count}`

const example=`from pathlib import Path
from layerflow import converter


@converter(name="空行を除去", extensions=["txt", "md"],
           output="TXT", version="1")
def clean_text(source: Path, output_dir: Path) -> None:
    text = source.read_text(encoding="utf-8-sig")
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    (output_dir / "clean.txt").write_text(
        "\\n".join(lines) + "\\n", encoding="utf-8"
    )`
function pendingPlugins() {
  const list=state.data.tools.filter(s=>!s.registered)
  return `<h3>登録候補　${list.length} 件</h3>
    ${state.data.plugin_errors.map(e=>notice(e,'warn','triangle-alert')).join('')}
    ${list.length?list.map(s=>`<div class="candidate"><div><strong>${esc(s.name)}</strong>
      <code>${esc(s.filename)} ・ ${esc(s.function)}</code></div>
      ${button('確認して登録','','approve-script','sm',`data-id="${s.id}"`)}</div>`).join('') :
      '<p class="subtle">未登録の関数はありません。</p>'}`
}
actions.register=()=>{
  const path=state.data.paths.plugins
  modal('ツールを登録',`<div class="guide">
    <h3>1. Python ファイルを作成</h3>
    <p>関数に <code>@tool</code> を付けて型を指定すると、引数の入力フォームが自動で作られます。戻り値は JSON で表せる値にします。</p>
    <div class="code-box"><div><span>sales.py</span>${button('コピー','copy','copy-code','sm')}</div><pre>${esc(sample)}</pre></div>
    <p><code>allow_ai=True</code> で AI 連携の対象になります。<code>schedulable=False</code> で定期実行を禁止できます。引数と結果は履歴に残るので、パスワードなどは入力しないでください。</p>
    <details><summary>ファイル変換用の関数を登録する場合</summary>
    <p>下の例を <code>clean.py</code> などの名前で保存します。第 1 引数は原本のコピー、第 2 引数は空の出力フォルダです。</p>
    <div class="code-box"><div><span>clean.py</span>${button('コピー','copy','copy-code','sm')}</div><pre id="config-code">${esc(example)}</pre></div></details>
    <h3>2. plugins フォルダに配置</h3>
    <div class="path-line"><code>${esc(path)}</code>${iconBtn('copy','フォルダの場所をコピー','copy-path',`data-path="${attr(path)}"`)}</div>
    ${state.data.cloud ? notice('プレビューはクラウド上で動いています。手元の Python ファイルを登録するには、ダウンロードしたアプリでこの操作を行ってください。','warn'):''}
    <h3>3. 再読み込みして登録</h3>
    <p>登録後にコードを変更した場合も、もう一度確認してから登録します。</p>
    ${notice('関数は実行ユーザーと同じ権限で動きます。内容を確認した信頼できるコードだけを登録してください。','warn','shield-alert')}
    <div id="candidates">${pendingPlugins()}</div></div>`,cancel('閉じる')+button('再読み込み','refresh-cw','rescan','primary'),'wide')
}
actions.rescan=async()=>{
  await state.reload()
  $('#candidates').innerHTML=pendingPlugins()
  $('#candidates').scrollIntoView({block:'end'})
  toast('登録候補を更新しました')
}
actions['approve-script']=el=>{
  const script=byId(el.dataset.id), allow=!script.registered
  confirmBox(allow?'関数を登録':'登録を解除',allow ?
    `「${script.name}」を登録します。${script.filename} 内のコードは利用者の権限で動作します。AI 連携は${script.allow_ai?"許可":"対象外"}です。信頼できるファイルであることを確認してください。` :
    `「${script.name}」を使用するジョブやルールは実行できなくなります。保存したファイルと履歴は残ります。`,
    allow?'登録する':'登録を解除',async()=>{
      await api('plugins/'+script.id,'POST',{checksum:script.checksum,registered:allow})
      close()
      await state.reload()
      toast(allow?'関数を登録しました':'登録を解除しました')
    },!allow)
}
actions['script-detail']=async el=>{
  const s=byId(el.dataset.id)
  if(!s) throw new Error('関数が見つかりません。一覧を更新してください。')
  const rules=state.data.rules||(s.kind==='converter'?(await api('snapshot?settings_only=true')).rules:[])
  if(!el.isConnected)return
  const linked=rules.filter(r=>r.script_id===s.id), data=`data-id="${s.id}"`, tool=`data-tool="${s.id}"`
  const stats=state.data.activity.tools.find(t=>t.tool_id===s.id)
  const info=[['ツール ID',s.id],['バージョン',s.version],['実装',s.filename||'組み込み'],
    ['AI 連携',s.allow_ai?'許可':s.kind==='converter'?'変換ルール経由のみ':'対象外'],['定期実行',s.schedulable?'許可':'対象外']]
  if(stats)info.push(['直近 30 日',stats.count+' 回実行'],['最終実行',stamp(stats.last_run,true)])
  if(s.extensions)info.push(['対象拡張子',s.extensions.join(' / ')],['出力形式',s.output])
  modal('ツール詳細',`<div class="detail-title">${fileIcon(s.extensions?.[0]||'py',36)}
     <div><h3>${esc(s.name)}</h3>${pill(s.builtin?'標準':s.registered?'登録済み':'未登録','gray')}</div></div>
    <p class="body-text">${esc(s.description || '説明がありません。')}</p>
    <dl class="meta">${info.map(([label,v])=>`<dt>${label}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <details class="tool-params"><summary>引数の定義</summary><div class="code-box"><pre>${esc(JSON.stringify(s.input_schema,null,2))}</pre></div></details>
    ${linked.length?`<h3>使用中のルール</h3><div class="tag-list">${linked.map(r=>link(r.name,'edit-rule',`data-id="${r.id}"`)).join('')}</div>`:''}
    ${!s.builtin&&s.registered?button('登録を解除','trash-2','approve-script','sm text-red',data):''}`,
    s.registered?button('ジョブ作成','plus','new-job','',tool)+button('実行','play','invoke-tool','primary',tool):
       button('確認して登録','plus','approve-script','primary',data))
}
