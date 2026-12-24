import {$,actions,ago,api,button,cancel,clipboard,close,empty,error,link,modal,nav,notice,inLayerFlow,pages,spin,state,toast} from './ui.js'
import {sidebar,topbar,home,moduleBar,preferences} from './workspace.js'
import {layerflowView,rulesView,scriptsView,historyView,aiView,settingsView,
  filteredRules,filteredScripts,historyList} from './views.js'
import {filesView,updateFiles} from './files.js'
import {jobsView,schedulesView} from './jobs.js'
import './rules.js'
import './scripts.js'
import './runs.js'
import './uploads.js'

const views={dashboard:home,layerflow:layerflowView,preferences,jobs:jobsView,schedules:schedulesView,files:filesView,rules:rulesView,scripts:scriptsView,history:historyView,ai:aiView,settings:settingsView}
const perPage=40
let updating=0
let logVersion=0
async function history(reset=true) {
  const offset=reset?0:state.history.length
  const version=++logVersion
  const params=new URLSearchParams({limit:perPage+1,offset,status:state.historyFilter,origin:state.historyOrigin,group:state.historyGroup})
  const runs=await api('runs?'+params)
  if(version!==logVersion)return
  state.historyMore=runs.length>perPage
  state.history=(reset?[]:state.history).concat(runs.slice(0,perPage))
}
let configVersion=0
async function config() {
  const version=++configVersion
  const on=key=>$('[data-action="'+key+'"]').getAttribute('aria-checked')==='true'
  const run=on('ai-permission'), tools=on('ai-tools'), schedule=on('ai-schedule')
  const docs=on('ai-docs')
  const enabled=tools||docs
  const copy=$('#config-code').closest('.code-box').querySelector('button')
  copy.disabled=true
  $('#config-code').textContent=enabled?'設定を作成中…':'参照する対象を選んでください。'
  $('[data-action="ai-permission"]').disabled=!enabled
  $('[data-action="ai-schedule"]').disabled=!enabled
  $('#ai-capabilities').hidden=!enabled
  if(!enabled)return
  const content=await api(`mcp?allow_run=${run}&allow_tools=${tools}&allow_schedule=${schedule}&no_layerflow=${!docs}`)
  if(version!==configVersion||state.page!=='ai'||!$('#config-code'))return
  copy.disabled=false
  $('#config-code').textContent=JSON.stringify(content,null,2)
  $('#ai-doc-list').hidden=!docs
  $('#allow-tool').hidden=!run||!docs
  $('#ai-tools-list').hidden=!tools
  $('#ai-tools-run').hidden=!run||!tools
  $('#ai-schedules-list').hidden=!schedule
}
function render() {
  $('#sidebar').innerHTML=sidebar()
  $('#topbar').innerHTML=topbar()
  $('#main').dataset.page=state.page
  $('#main').innerHTML=(inLayerFlow()?moduleBar():'')+views[state.page]()
  if(state.page==='ai')config().catch(error)
}
state.reload=async(full=false)=>{
  const token=++updating
  const quick=state.page==='settings'&&!full
  const basic=!full&&!inLayerFlow()
  const d=await api('snapshot'+(quick?'?settings_only=true':basic?'?platform_only=true':''))
  if(token!==updating)return
  if(state.data && d.locations.revision!==state.data.locations.revision){
    Object.assign(state.files,{term:'',folder:'',status:'',page:0})
    state.files.selection.clear()
    if($('#modal').open)close()
  }
  state.data=d
  if(!quick&&!basic)for(const path of state.files.selection)if(!d.bronze.some(x=>x.path===path))state.files.selection.delete(path)
  if(state.page==='history')await history()
  if(token===updating)render()
}
state.navigate=async()=>{
  const key=location.hash==='#tools'?'scripts':location.hash.slice(1)
  state.page=Object.hasOwn(pages,key)?key:'dashboard'
  document.body.classList.remove('menu-open')
  $('#menu').hidden=true
  if($('#modal').open)close()
  document.title=pages[state.page][1]+(inLayerFlow()?' | LayerFlow':'')+' | ToolDock'
  window.scrollTo({top:0,behavior:'instant'})
  const requested=state.page
  if(state.data)$('#sidebar').innerHTML=sidebar()
  $('#main').innerHTML=spin+(!inLayerFlow()||requested==='settings'?'':`<div class="loading-settings">${link('フォルダ設定を開く','go','data-page="settings"','folder-cog')}</div>`)
  try {
    await state.reload()
  } catch(e) {
    if(state.page!==requested)return
    $('#main').innerHTML=empty('wifi-off','読み込めませんでした',e.message,button('再試行','refresh-cw','reload')+
      (!inLayerFlow()||requested==='settings'?'':button('フォルダ設定','folder-cog','go','','data-page="settings"')))
  }
}
actions.go=el=>nav(el.dataset.page)
actions.close=close
actions.reload=async el=>{
  el.querySelector('svg')?.classList.add('rotating')
  await state.reload()
  toast('最新の状態に更新しました')
}
actions.sidebar=()=>{
  if(matchMedia('(max-width: 960px)').matches)document.body.classList.toggle('menu-open')
  else {
    document.body.classList.toggle('collapsed')
    try{localStorage.setItem('sidebar',document.body.classList.contains('collapsed')?'closed':'open')}catch{}
  }
}
actions.watch=async()=>{
  const next={...state.data.settings,watch:!state.data.settings.watch}
  await api('settings','PUT',next)
  await state.reload()
  toast(next.watch?'フォルダ監視を開始しました':'フォルダ監視を停止しました')
}
actions.interval=async()=>{
  const input=$('#interval')
  if(!input.reportValidity()||!input.value)throw new Error('3〜3600 秒で指定してください。')
  await api('settings','PUT',{...state.data.settings,interval:Number(input.value)})
  await state.reload()
  toast('スキャン間隔を保存しました')
}
actions['history-more']=async()=>{
  await history(false)
  if($('#history-list'))$('#history-list').innerHTML=historyList()
}
actions['ai-permission']=actions['ai-tools']=actions['ai-schedule']=actions['ai-docs']=el=>{
  const on=el.getAttribute('aria-checked')!=='true'
  el.setAttribute('aria-checked',String(on))
  if(on&&el.dataset.action==='ai-schedule'){
    for(const key of ['ai-tools','ai-permission'])$('[data-action="'+key+'"]').setAttribute('aria-checked','true')
  } else if(!on&&el.dataset.action!=='ai-docs')$('[data-action="ai-schedule"]').setAttribute('aria-checked','false')
  if(!on&&['ai-tools','ai-docs'].includes(el.dataset.action)){
    $('[data-action="ai-permission"]').setAttribute('aria-checked','false')
    $('[data-action="ai-schedule"]').setAttribute('aria-checked','false')
  }
  return config()
}
actions['copy-path']=el=>clipboard(el.dataset.path)
actions['copy-code']=el=>clipboard(el.closest('.code-box,.preview-text').querySelector('pre').textContent)
actions.help=()=>{
  if(!inLayerFlow()){
    modal('ToolDock の使い方',`<div class="guide">
      ${state.data.demo?notice('サンプルで動作を確認できます。社内情報はローカル版で扱ってください。','warn'):''}
      <h3>ツールを実行する</h3><p>ホームからツールを選ぶか、Ctrl / ⌘ + K で名前を検索します。「入力例を使う」で引数を試せます。実行内容を確認してから「実行する」を押してください。</p>
      ${link('ツール一覧を開く','go','data-page="scripts"')}
      <h3>ジョブとして保存する</h3><p>繰り返し使う設定は実行前の確認画面から保存できます。ジョブの「定期実行」から、指定した間隔や曜日・時刻で実行できます。予定の実行にはサーバーの起動が必要です。</p>
      ${link('ジョブを開く','go','data-page="jobs"')}
      <h3>Python 関数を登録する</h3><p>「ツールを登録」で保存場所とサンプルコードを確認できます。登録するファイルは、実行権限と内容を必ず確認してください。</p>
      ${link('登録手順を見る','register')}
      <h3>AI から実行する</h3><p>MCP クライアントに接続設定を追加します。実行、予定の変更、資料の参照は必要に応じて許可します。</p>
      ${link('AI 連携を開く','go','data-page="ai"')}
      <h3>資料の整理と変換</h3><p>アプリの LayerFlow で共有フォルダ、ファイル変換、検索をまとめて管理できます。</p>
      ${link('LayerFlow を開く','go','data-page="layerflow"')}
    </div>`,cancel('閉じる'),'wide')
    return
  }
  modal('LayerFlow の使い方',`<div class="guide">
    ${state.data.demo?notice('ここは架空の社内資料を使ったデモ環境です。'+(state.data.cloud?'機密資料はクラウドに追加せず、ローカル版でご利用ください。':''),'warn'):''}
    <h3>1. Bronze の場所を選ぶ</h3><p>「フォルダ設定」で共有先と変換結果の保存先を指定できます。「フォルダを登録」で入力や出力を個別に保存したり、セットに名前を付けて切り替えたりできます。原本を直接置いたら右上の更新ボタンを押します。</p>
    ${link('フォルダ設定を開く','go','data-page="settings"')}
    <h3>2. 変換ルールを決める</h3><p>フォルダ、拡張子、ファイル名を指定します。「一括実行」は有効なルールだけを実行します。ファイル一覧で個別に選択することもできます。</p>
    <h3>3. Silver で結果を確認</h3><p>原本はそのまま残ります。変換済みのファイルは「ファイル一覧」の Silver でプレビュー、ダウンロードできます。上部の検索欄では本文も探せます。</p>
    <h3>標準の変換形式</h3><ul><li>PowerPoint → Markdown（旧形式 .ppt は LibreOffice が必要）</li>
       <li>Excel → シートごとの CSV</li><li>Word（.docx）→ Markdown</li>
       <li>PDF → テキスト（画像の OCR は含みません）</li><li>テキスト・CSV → UTF-8</li></ul>
    <h3>ツールとジョブ</h3><p>「フォルダ監視」を有効にすると起動中に新規・更新ファイルを変換します。「ツール」で Python 関数を登録して引数を入力し、実行内容を確認できます。よく使う設定はジョブに保存し、「スケジュール」で繰り返し実行できます。</p>
    <div class="actions">${link('ツールを開く','go','data-page="scripts"')}${link('AI 連携を設定','go','data-page="ai"')}</div>
    </div>`,cancel('閉じる'),'wide')
}

document.addEventListener('click',async e=>{
  if(e.target.closest('.skip')) {e.preventDefault();$('#main').focus();return}
  const el=e.target.closest('[data-action]')
  const menu=$('#menu')
  if(!menu.hidden && (!el||el.dataset.action!=='rule-menu'))menu.hidden=true
  if(e.target.matches('input,select,textarea')||e.target.closest('.check-col'))return
  if(e.target.closest('#sidebar a')) document.body.classList.remove('menu-open')
  if(!el||el.disabled||el.dataset.busy)return
  const fn=actions[el.dataset.action]
  if(!fn)return
  const feedback=$('#modal .feedback')
  if(feedback) feedback.innerHTML=''
  el.dataset.busy='1'
  try {await fn(el,e)}
  catch(e){error(e)}
  finally {delete el.dataset.busy}
})
document.addEventListener('input',e=>{
  const {id,value}=e.target
  if(id==='file-query'){state.files.term=value;state.files.page=0;updateFiles()}
  if(id==='rule-query'){state.ruleQuery=value;$('#rules-list').innerHTML=filteredRules()}
  if(id==='script-query'){state.scriptQuery=value;$('#scripts-list').innerHTML=filteredScripts()}
})
document.addEventListener('change',e=>{
  const {id,value}=e.target
  const key={'folder-select':'folder','file-filter':'status','order-select':'order'}[id]
  if(key){state.files[key]=value;state.files.page=0;updateFiles()}
  if(id==='rule-filter'){state.ruleFilter=value;$('#rules-list').innerHTML=filteredRules()}
  if(id==='script-filter'){state.scriptFilter=value;$('#scripts-list').innerHTML=filteredScripts()}
  const historyKey={'history-filter':'historyFilter','history-origin':'historyOrigin','history-group':'historyGroup'}[id]
  if(historyKey){
    state[historyKey]=value
    history().then(()=>{if($('#history-list'))$('#history-list').innerHTML=historyList()}).catch(error)
  }
})
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){
    $('#menu').hidden=true
    document.body.classList.remove('menu-open')
  }
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'&&state.data&&!$('#modal').open) {
    e.preventDefault()
    if(inLayerFlow())actions.search().catch(error)
    else actions.launch()
  }
})
$('#modal').addEventListener('click',e=>{
  if(e.target!==$('#modal'))return
  const b=e.target.getBoundingClientRect()
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)close()
})
window.addEventListener('scroll',()=>{$('#menu').hidden=true},{passive:true})
window.addEventListener('resize',()=>{$('#menu').hidden=true})
window.addEventListener('hashchange',state.navigate)
try {if(localStorage.getItem('sidebar')==='closed')document.body.classList.add('collapsed')}catch{}
state.navigate()

let every=0, checking=false
setInterval(async()=>{
  if (checking||!state.data||document.hidden||state.page==='ai'||state.page==='settings'||$('#jobs-query')?.value||$('#modal').open||!$('#menu').hidden||
      document.activeElement?.matches('input,select,textarea'))return
  const active=state.data.history[0]?.status==='running'
  if(!active && ++every%5!==0)return
  checking=true
  try {
    const latest=(await api('runs?limit=1'))[0]
    const last=state.data.history[0]
    if(latest?.id!==last?.id||latest?.status!==last?.status||active||(['dashboard','jobs','schedules'].includes(state.page)&&every%15===0))await state.reload()
  } catch {} finally {checking=false}
},1200)


// Refresh relative times without replacing controls the user may be interacting with.
setInterval(()=>{
  if(!document.hidden)document.querySelectorAll('time[datetime]').forEach(el=>{el.textContent=ago(el.dateTime)})
},30000)
