import {$,$$,actions,attr,button,cancel,close,documentPages,empty,esc,icon,iconBtn,inLayerFlow,link,
  modal,nav,notice,origins,pages,stamp,state,status,title,toast} from './ui.js'

import {folderSwitcher} from './folder-presets.js'

const appMark='<img class="app-mark" src="/static/mark.svg" alt="" width="21" height="21">'
const toolStyles={
  text_stats:['align-left','indigo'], csv_summary:['chart-no-axes-combined','teal'],
  unique_lines:['list-checks','cyan'], format_json:['braces','amber'],
  date_offset:['calendar-days','violet'], csv_columns:['table-2','mint'],
  'layerflow.convert':['workflow','violet'], 'layerflow.inventory':['layers-3','violet'],
  'layerflow.search':['file-search','violet']
}
const style=t=>Object.hasOwn(toolStyles,t.id)?toolStyles[t.id]:
  t.kind==='function'?['square-terminal','indigo']:['layers-3','violet']
export function toolIcon(t,small=false){
  const [glyph,tint]=style(t)
  return `<span class="tool-art ${tint}${small?' compact':''}">${icon(glyph,small?17:22)}</span>`
}
function pinIcon(selected) {
  return `<svg class="ico" width="17" height="17" viewBox="0 0 24 24" aria-hidden="true">
    <path d="m12 3 2.8 5.9 6.5.9-4.7 4.6 1.1 6.4-5.7-3.1-5.7 3.1 1.1-6.4-4.7-4.6 6.5-.9z" fill="${selected?'currentColor':'none'}"/></svg>`
}
export function sidebar(){
  const d=state.data
  const item=key=>{
    const lf=key==='layerflow'
    const active=lf?inLayerFlow():state.page===key
    return `<a href="#${key}" ${active?'class="active" aria-current="page"':''}>
      ${lf?appMark:icon(pages[key][0],19)}<span>${lf?'LayerFlow':pages[key][1]}</span>
      ${lf?icon('chevron-right',15):key==='history'&&d.history[0]?.status==='running'?icon('loader-circle',16,'rotating'):''}</a>`
  }
  return `<div class="brand-row"><a class="brand" href="#dashboard"><img src="/static/dock.svg" width="36" height="36" alt="">ToolDock</a>
    ${iconBtn('x','メニューを閉じる','sidebar','','mobile')}</div>
    <nav aria-label="ToolDock">
      <div class="nav-title">ワークスペース</div>
      ${['dashboard','scripts','jobs','schedules','history'].map(item).join('')}
      <div class="nav-line"></div>
      <div class="nav-title">アプリ</div>
      ${item('layerflow')}
      <div class="nav-line"></div>
      <div class="nav-title">システム</div>
      ${item('ai')}${item('preferences')}
    </nav>
    <div class="sidebar-foot">
      ${d.downloadable?`<a class="download-app" href="/LayerFlow.zip" download="LayerFlow.zip">${icon('download',16)}ローカル版を入手</a>`:''}
      <a class="scheduler-link" href="#schedules"><i class="alive ${!d.scheduler.running||d.scheduler.error?'inactive':''}"></i>
       スケジューラー${d.scheduler.error?'要確認':d.scheduler.running?'稼働中':'停止中'}</a>
      <a class="workspace" href="#preferences">
        <span class="env-icon">${icon(d.cloud?'cloud-upload':'hard-drive',18)}</span>
        <span><strong>${d.demo?'デモ環境':d.cloud?'クラウド環境':'ローカル環境'}</strong><small>ToolDock v${esc(d.version)}</small></span>${icon('settings',16)}
      </a>
    </div>`
}
export function topbar(){
  const lf=inLayerFlow()
  const hint=lf?'資料を検索':'ツール・ジョブを検索'
  const root=lf?'LayerFlow':'ワークスペース'
  return `<div class="bread">${iconBtn('panel-left','メニューを切り替え','sidebar')}
    <span class="vline"></span><a class="crumb-root" href="#${lf?'layerflow':'dashboard'}">${root}</a>${icon('chevron-right',14,'crumb-root')}
    <span class="current">${pages[state.page][1]}</span></div>
    <div class="top-actions">
     <button class="search-bar" data-action="${lf?'search':'launch'}" title="${hint}" aria-label="${hint}">${icon('search',17)}<span>${hint}</span>
     <kbd>${navigator.platform?.includes('Mac')?'⌘':'Ctrl'} K</kbd></button>
     ${iconBtn('refresh-cw','再読み込み','reload')}${iconBtn('circle-help','使い方','help')}
    </div>`
}
export function moduleBar(){
  const watch=state.data.settings.watch
  return `<section class="module-bar">
    <a href="#layerflow">${appMark}LayerFlow</a>
    <nav aria-label="LayerFlow" id="layer-nav">${documentPages.map(page=>`<a href="#${page}" ${state.page===page?'aria-current="page"':''}>${icon(pages[page][0],16)}${pages[page][1]}</a>`).join('')}</nav>
    ${folderSwitcher()}
    <a class="watch-state ${watch?'watching':''}" href="#settings">${icon('radio',16)}監視 ${watch?'オン':'オフ'}</a>
  </section>`
}

const pinKey=()=>'tooldock.quick.'+(state.data.demo?'demo':'local')
const available=()=>state.data.tools.filter(t=>t.registered)
const tool=id=>state.data.tools.find(t=>t.id===id)
function pins(){
  const registered=available()
  const defaults=['text_stats','csv_summary','format_json','date_offset']
  let ids=defaults
  try{
    const saved=JSON.parse(localStorage.getItem(pinKey()))
    if(Array.isArray(saved))ids=saved
  }catch{}
  return ids.map(id=>registered.find(t=>t.id===id)).filter(Boolean).slice(0,8)
}
export function pinButton(t){
  const selected=pins().some(x=>x.id===t.id)
  const label=selected?'クイック実行から外す':'クイック実行に追加'
  return `<button class="icon-btn pin" aria-label="${attr(t.name)}を${label}" title="${label}" data-action="pin" data-tool="${attr(t.id)}" aria-pressed="${selected}">${pinIcon(selected)}</button>`
}
function savePins(ids){
  if(ids.length>8)throw new Error('クイック実行に追加できるのは 8 件までです。')
  try{localStorage.setItem(pinKey(),JSON.stringify(ids))}
  catch{throw new Error('ブラウザの設定でサイトデータの保存を許可してください。')}
}
actions.pin=el=>{
  const id=el.dataset.tool, ids=pins().map(t=>t.id)
  const remove=ids.includes(id)
  savePins(remove?ids.filter(k=>k!==id):[...ids,id])
  el.outerHTML=pinButton(tool(id))
  toast(remove?'クイック実行から外しました':'ホームのクイック実行に追加しました')
}
actions['choose-pins']=()=>{
  const selected=pins().map(t=>t.id)
  modal('クイック実行を編集',`<p>ホームから起動するツールを 8 件まで選べます。このブラウザに保存されます。</p>
    <label class="input-search global">${icon('search',17)}<input id="pin-query" type="search" placeholder="ツールを検索" autofocus></label>
    <div id="pin-items">${available().sort((a,b)=>(a.kind!=='function')-(b.kind!=='function')).map(t=>`<label class="pin-option" data-label="${attr([t.name,t.id,t.category].join(' '))}">
      ${toolIcon(t,true)}<span>${esc(t.name)}<small>${esc(t.id)}</small></span>
      <input type="checkbox" value="${attr(t.id)}" ${selected.includes(t.id)?'checked':''}></label>`).join('')}</div><p id="pin-empty" hidden>該当するツールがありません。</p>`,
    `<span id="pin-count"></span>`+cancel()+button('保存する','check','save-pins','primary'),'pin-editor')
  const checked=()=>$$('#pin-items input:checked').map(el=>el.value)
  const update=()=>{
    const total=checked().length
    $('#pin-count').textContent=total+' / 8 件'
    for(const input of $$('#pin-items input'))input.disabled=!input.checked&&total>=8
  }
  update()
  $('#pin-items').addEventListener('change',update)
  $('#pin-query').addEventListener('input',e=>{
    let hits=0
    for(const row of $$('.pin-option')){
      row.hidden=!row.dataset.label.toLowerCase().includes(e.target.value.toLowerCase().trim())
      if(!row.hidden)hits++
    }
    $('#pin-empty').hidden=hits>0
  })
  actions['save-pins']=()=>{
    const ids=checked()
    savePins([...selected.filter(id=>ids.includes(id)),...ids.filter(id=>!selected.includes(id))])
    close()
    if($('#quick-tiles'))$('#quick-tiles').innerHTML=quickTiles()
    toast('クイック実行を更新しました')
  }
}

function quickTiles(){
  const list=pins()
  return list.map(t=>{
    const [glyph,tint]=style(t)
    return `<button data-action="invoke-tool" data-tool="${attr(t.id)}" class="quick-run ${tint}" aria-label="${attr(t.name)}を実行">
      <span class="quick-art">${icon(glyph,23)}</span><span class="quick-arrow">${icon('play',15)}</span>
      <strong>${esc(t.name)}</strong><small>${esc(t.kind==='function'?t.category:'LayerFlow')}</small>
      <svg class="waves" viewBox="0 0 200 100" aria-hidden="true">${Array.from({length:11},(_,i)=>`<path d="M -2 ${58+i*4} Q 42 ${114+i*2} 93 ${55+i*3.2} T 202 ${22+i*5}"/>`).join('')}</svg>
    </button>`
  }).join('')||(`<button class="quick-empty" data-action="choose-pins">${icon('plus',20)}よく使うツールを選択</button>`)
}
function metrics(){
  const d=state.data, active=d.schedules.filter(s=>s.enabled)
  const today=d.activity.days.at(-1)
  const totals=[
    ['scripts','boxes','indigo','登録済みツール',available().length],
    ['jobs','briefcase-business','violet','保存済みジョブ',d.jobs.length],
    ['schedules','calendar-clock','amber','有効なスケジュール',active.length],
    ['history','activity','teal','今日の実行',today.total]
  ]
  return `<section class="metrics" aria-label="ワークスペースの概要">${totals.map(([href,glyph,tint,label,n])=>`<a href="#${href}" class="${tint}">
    <span class="metric-icon">${icon(glyph,22)}</span><span><small>${label}</small><strong>${n.toLocaleString('ja-JP')}</strong></span>${icon('chevron-right',16)}</a>`).join('')}</section>`
}
function sectionTitle(heading,page,label='すべて見る'){
  return `<div class="card-head"><h2>${heading}</h2>${link(label,'go',`data-page="${page}"`)}</div>`
}
function runRows(){
  const rows=state.data.activity.recent.slice(0,6)
  if(!rows.length)return empty('history','まだ実行履歴はありません','ツールを選んで実行すると、ここから結果を確認できます。',button('ツールを選ぶ','play','launch','sm'))
  return `<div class="home-runs">${rows.map(row=>{
    const t=tool(row.tool_id)
    return `<button data-action="show-run" data-id="${attr(row.id)}">
      ${toolIcon(t||{kind:row.kind},true)}
      <span class="home-name"><strong>${esc(row.label)}</strong><small>${esc(t?.name===row.label?t.category:t?.name||row.tool_id||'LayerFlow')}</small></span>
      <span class="via">${esc(origins[row.origin]||row.origin)}</span>
      ${status(row.status)}
      <span class="start-time" title="${attr(stamp(row.started,true))}">${stamp(row.started)}</span>${icon('chevron-right',15,'muted-icon')}
    </button>`
  }).join('')}</div>`
}
function scheduleRows(){
  const d=state.data
  const schedules=[...d.schedules].sort((a,b)=>(a.next_run||'z').localeCompare(b.next_run||'z')).slice(0,3)
  if(!schedules.length)return `<div class="compact-empty"><p>実行予定はありません。</p>${d.jobs.some(j=>!j.problem&&tool(j.tool_id)?.schedulable)?link('スケジュールを追加','new-schedule','','plus'):link('ジョブを作成','new-job','','plus')}</div>`
  return schedules.map(s=>{
    const job=d.jobs.find(j=>j.id===s.job_id)
    const next=s.next_run?new Intl.DateTimeFormat('ja-JP',{timeZone:s.timezone,month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(s.next_run))+' '+(s.timezone==='UTC'?'UTC':'JST'):''
    const week=s.weekdays.map(i=>'月火水木金土日'[i]).join('・')
    const label={monthly:`毎月 ${s.day} 日`,weekly:`毎週${week}曜`,daily:'毎日',interval:`${s.interval_minutes} 分ごと`}[s.frequency]
    const time=s.frequency==='interval'?'':` ${s.time}`
    return `<a class="home-plan" href="#schedules"><span class="plan-glyph">${icon(s.enabled?'calendar-clock':'pause',17)}</span>
      <span class="home-name"><strong>${esc(job?.name||'ジョブ')}</strong><small>${esc(label+time)}</small></span>
      <small class="${s.enabled?'next':'paused'}">${s.last_error||job?.problem?'要確認':s.enabled?esc(next||'開始中'):'停止中'}</small>
    </a>`
  }).join('')
}
function jobRows(){
  const jobs=state.data.jobs.slice(0,3)
  if(!jobs.length)return `<div class="compact-empty"><p>よく使う処理を引数と一緒に保存できます。</p>${link('ジョブを作成','new-job','','plus')}</div>`
  return jobs.map(job=>`<div class="home-job">${toolIcon(tool(job.tool_id)||{},true)}
    <button class="home-name" data-action="edit-job" data-id="${attr(job.id)}"><strong>${esc(job.name)}</strong><small>${esc(job.problem?'要確認':tool(job.tool_id)?.name||job.tool_id)}</small></button>
    ${iconBtn('play',job.name+'を実行','run-job',`data-id="${attr(job.id)}" ${job.problem?'disabled':''}`)}
  </div>`).join('')
}
export function home(){
  const d=state.data
  const issues=d.jobs.filter(j=>j.problem).length
  const banner=d.scheduler.error|| (issues?`設定を確認する必要があるジョブが ${issues} 件あります。`:'')
  return title('ホーム',button('ジョブを作成','plus','new-job')+button('ツールを登録','plus','register','primary'))+
    (banner?notice(banner,'warn','triangle-alert'):'')+
    metrics()+`<section class="quick"><div class="quick-heading"><h2>クイック実行</h2>
      ${button('編集','sliders-horizontal','choose-pins','sm plain')}</div>
      <div id="quick-tiles">${quickTiles()}</div></section>
    <div class="home-panels">
      <section class="card recent-card">${sectionTitle('最近の実行','history')}${runRows()}</section>
      <div class="right-rail">
        <section class="card">${sectionTitle('スケジュール','schedules','管理する')}${scheduleRows()}</section>
        <section class="card">${sectionTitle('ジョブ','jobs')}${jobRows()}</section>
      </div>
    </div>`
}
export function preferences(){
  const d=state.data
  return title('設定')+`<div class="settings-wrap">
    <section class="card setting"><h2>${icon('settings-2',19)}ワークスペース</h2>
      <div class="setting-line"><div><h3>クイック実行</h3><p>ホームに表示するツールをこのブラウザで選びます。</p></div>${button('編集','sliders-horizontal','choose-pins','sm')}</div>
      <div class="setting-line"><div><h3>ツールの登録先</h3><code class="path">${esc(d.paths.plugins)}</code></div>
        ${iconBtn('copy','登録先をコピー','copy-path',`data-path="${attr(d.paths.plugins)}"`)}</div>
      <div class="setting-line"><div><h3>スケジューラー</h3><p>${d.scheduler.error?esc(d.scheduler.error):d.scheduler.running?'稼働中です。ブラウザを閉じても、サーバーの起動中は予定が実行されます。':'停止しています。'}</p></div>${link('予定を管理','go','data-page="schedules"')}</div>
      <div class="setting-line"><div><h3>AI 連携</h3><p>MCP の実行権限と接続設定を確認します。</p></div>${link('接続設定','go','data-page="ai"')}</div>
    </section>
    <section class="card setting"><h2>${icon('puzzle',19)}アプリ</h2>
      <div class="setting-line"><div><h3>LayerFlow</h3><p>入力・出力フォルダの登録と切り替え、フォルダ監視を設定します。</p></div>${link('フォルダ設定','go','data-page="settings"')}</div>
    </section>
    <section class="card setting"><h2>${icon('info',19)}ToolDock について</h2>
    <p>バージョン ${esc(d.version)} ・ ${d.demo?'デモ環境':'ローカル環境'}　${link('使い方','help')}</p></section></div>`
}
actions['layer-tools']=()=>{
  state.scriptFilter='layerflow'
  state.scriptQuery=''
  nav('scripts')
}
actions.launch=()=>{
  modal('ツール・ジョブを検索',`<label class="input-search global">${icon('search',20)}
    <input id="launch-input" type="search" autocomplete="off" placeholder="名前、ツール ID、カテゴリで検索" autofocus></label>
    <div id="launch-list"></div>`,'','wide search-modal')
  const input=$('#launch-input'), list=$('#launch-list')
  function result(t,name,sub,action,data){
    return `<button class="launch-entry" data-action="${action}" ${data}>${toolIcon(t,true)}<span class="home-name">
      <strong>${esc(name)}</strong><small>${esc(sub)}</small></span>${icon('arrow-up-right',15)}</button>`
  }
  function update(){
    const term=input.value.trim().toLowerCase()
    const match=values=>values.join(' ').toLowerCase().includes(term)
    const jobs=state.data.jobs.filter(j=>!j.problem&&match([j.name,j.tool_id,tool(j.tool_id)?.name]))
    const tools=available().filter(t=>match([t.name,t.id,t.category,t.description])).sort((a,b)=>(a.kind!=='function')-(b.kind!=='function'))
    list.innerHTML=(jobs.length?`<h3>ジョブ</h3>${jobs.map(j=>result(tool(j.tool_id)||{},j.name,tool(j.tool_id)?.name||j.tool_id,'run-job',`data-id="${attr(j.id)}"`)).join('')}`:'')+
      (tools.length?`<h3>ツール</h3>${tools.map(t=>result(t,t.name,t.id,'invoke-tool',`data-tool="${attr(t.id)}"`)).join('')}`:'')
    if(!list.childElementCount)list.innerHTML=empty('search-x','一致する項目がありません')
  }
  input.addEventListener('input',update)
  $('#modal').onkeydown=e=>{
    if(!input.isConnected||e.isComposing)return
    const items=$$('.launch-entry',list), index=items.indexOf(document.activeElement)
    if(e.key==='Enter'&&e.target===input){e.preventDefault();items[0]?.click()}
    if(['ArrowDown','ArrowUp'].includes(e.key)){
      e.preventDefault()
      const next=index+(e.key==='ArrowDown'?1:-1)
      if(next<0||!items.length)input.focus()
      else items[Math.min(items.length-1,next)].focus()
    }
  }
  update()
}
