import {$,actions,api,attr,button,cancel,close,confirmBox,esc,fileIcon,iconBtn,link,modal,
  notice,pill,scriptById,state,toast} from './ui.js'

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
  const list=state.data.scripts.filter(s=>!s.registered)
  return `<h3>登録候補　${list.length} 件</h3>
    ${state.data.plugin_errors.map(e=>notice(e,'warn','triangle-alert')).join('')}
    ${list.length?list.map(s=>`<div class="candidate"><div><strong>${esc(s.name)}</strong>
      <code>${esc(s.filename)} ・ ${esc(s.function)}</code></div>
      ${button('確認して登録','','approve-script','sm',`data-id="${s.id}"`)}</div>`).join('') :
      '<p class="subtle">未登録の関数はありません。</p>'}`
}
actions.register=()=>{
  const path=state.data.paths.plugins
  modal('スクリプトを登録',`<div class="guide">
    <h3>1. 変換関数を Python ファイルに保存</h3>
    <p>下の例を <code>clean.py</code> などの名前で保存します。第 1 引数は原本のコピー、第 2 引数は空の出力フォルダです。</p>
    <div class="code-box"><div><span>clean.py</span>${button('コピー','copy','copy-code','sm')}</div><pre id="config-code">${esc(example)}</pre></div>
    <h3>2. plugins フォルダに配置</h3>
    <div class="path-line"><code>${esc(path)}</code>${iconBtn('copy','フォルダの場所をコピー','copy-path',`data-path="${attr(path)}"`)}</div>
    ${state.data.cloud ? notice('プレビューはクラウド上で動いています。手元の Python ファイルを登録するには、ダウンロードしたアプリでこの操作を行ってください。','warn'):''}
    <h3>3. 再読み込みして登録</h3>
    <p>登録後にコードを変更した場合も、もう一度確認してから登録します。</p>
    ${notice('変換関数は実行ユーザーと同じ権限で動きます。内容を確認した信頼できるコードだけを登録してください。','warn','shield-alert')}
    <div id="candidates">${pendingPlugins()}</div></div>`,cancel('閉じる')+button('再読み込み','refresh-cw','rescan','primary'),'wide')
}
actions.rescan=async()=>{
  await state.reload()
  $('#candidates').innerHTML=pendingPlugins()
  $('#candidates').scrollIntoView({block:'end'})
  toast('登録候補を更新しました')
}
actions['approve-script']=el=>{
  const script=scriptById(el.dataset.id), allow=!script.registered
  confirmBox(allow?'関数を登録':'登録を解除',allow ?
    `「${script.name}」を登録します。${script.filename} 内のすべてのコードが変換時に動作します。信頼できるファイルであることを確認してください。` :
    `「${script.name}」を使用するルールは実行できなくなります。保存したファイルと履歴は残ります。`,
    allow?'登録する':'登録を解除',async()=>{
      await api('plugins/'+script.id,'POST',{checksum:script.checksum,registered:allow})
      close()
      await state.reload()
      toast(allow?'関数を登録しました':'登録を解除しました')
    },!allow)
}
actions['script-detail']=el=>{
  const s=scriptById(el.dataset.id)
  if(!s) throw new Error('関数が見つかりません。一覧を更新してください。')
  const linked=state.data.rules.filter(r=>r.script_id===s.id), data=`data-id="${s.id}"`
  modal('スクリプト詳細',`<div class="detail-title">${fileIcon(s.extensions[0],36)}
     <div><h3>${esc(s.name)}</h3>${pill(s.builtin?'標準':s.registered?'登録済み':'未登録','gray')}</div></div>
    <p class="body-text">${esc(s.description || '説明がありません。')}</p>
    <dl class="meta">${[['関数 ID',s.id],['バージョン',s.version],['対象拡張子',s.extensions.join(' / ')],['出力形式',s.output],
      ['実装',s.filename || '組み込み'],['関数名',s.function],['単独実行の出力先','silver/'+s.id+'/']].map(([label,v])=>
        `<dt>${label}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <h3>使用中のルール</h3><div class="tag-list">${linked.map(r=>link(r.name,'edit-rule',`data-id="${r.id}"`)).join('') || 'なし'}</div>
    ${!s.builtin&&s.registered?button('登録を解除','trash-2','approve-script','sm text-red',data):''}`,
    s.registered?button('ルール作成','plus','new-rule','',`data-script="${s.id}"`)+button('単独で実行','play','run-script','primary',data):
       button('確認して登録','plus','approve-script','primary',data))
}

