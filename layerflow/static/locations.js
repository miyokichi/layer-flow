import {$,actions,api,attr,button,cancel,clipboard,close,esc,icon,iconBtn,link,modal,notice,spin,state,toast} from './ui.js'

const layers = ['bronze','silver']
const titles = {bronze:'Bronze', silver:'Silver'}
const labels = {bronze:'原本', silver:'変換結果'}
const keys = [...layers,'bronze_read_only']
const folderName = (value,layer)=>{
  const name=value.trim().replace(/[\\/"]+$/,'').split(/[\\/]/).at(-1)
  return [labels[layer],layer].includes(name?.toLowerCase())?'':name
}
const same = (a,b) => keys.every(k=>a[k]===b[k])
const saved = () => ({
  bronze:state.data.paths.bronze, silver:state.data.paths.silver,
  bronze_read_only:state.data.locations.bronze_read_only, revision:state.data.locations.revision
})
let draft, checked, pending=0

function field(layer) {
  const label = titles[layer], readonly = draft.bronze_read_only
  const desc = layer==='bronze' ?
    `<label class="check guard"><input type="checkbox" id="bronze-read-only" ${readonly?'checked':''}>
      <span>読み取り専用にする<small>オンにするとアプリから原本を追加できません。</small></span></label>` :
    `<p class="hint">${state.data.locations.limited?'変換した資料を保存するフォルダです。':'書き込み可能な専用フォルダを選びます。新しいフォルダは保存時に作成できます。'}</p>`
  const hint = state.data.locations.windows ? (layer==='bronze'?String.raw`\\server\共有\営業部`:String.raw`D:\変換結果`) :
    layer==='bronze'?'/mnt/共有/営業部':'/mnt/変換結果'
  return `<div class="location-field">
    <div class="location-caption">
      <label for="${layer}-path"><span class="tiny-stack ${layer}">${icon('layers',19)}</span>${label}<span>${labels[layer]}</span>
        <small class="folder-name" id="${layer}-name">${esc(folderName(draft[layer],layer))}</small></label>
      <span class="location-status" id="${layer}-status"></span>
    </div>
    <div class="location-control">
      <div class="input-path">${icon('folder',17)}
        <input type="text" id="${layer}-path" name="${layer}" autocomplete="off" autocorrect="off" spellcheck="false" maxlength="4096"
         placeholder="${attr(hint)}" value="${attr(draft[layer])}" title="${attr(draft[layer])}" aria-label="${label} のフォルダ" ${state.data.locations.limited?'readonly':''}>
        ${iconBtn('copy',label+' の場所をコピー','copy-location',`data-layer="${layer}"`)}
      </div>
      ${button('参照','folder-open','browse-location','',`data-layer="${layer}" aria-label="${label} のフォルダを参照"`)}
    </div>${desc}
  </div>`
}

export function locationsPanel() {
  const d=state.data, dirty=draft && draft.revision===d.locations.revision && !same(draft,saved())
  if(!dirty)draft=saved()
  checked=null
  return `<section id="locations" class="card setting">
    <div class="location-head"><h2>${icon('folders',20)}フォルダ設定</h2>
      ${link('共有フォルダの使い方','path-help','','circle-help')}</div>
    <p>${d.locations.limited?'デモでは「参照」からサンプルの場所を選べます。社内の共有フォルダはローカル版で指定してください。':
      'フォルダを選ぶか、パスを直接入力します。変更しても元のファイルは移動しません。'}</p>
    ${layers.map(field).join('')}
    <div id="location-message" role="status" aria-live="polite"></div>
    <div class="location-actions">
      <span class="location-reset">${button('標準に戻す','rotate-ccw','default-locations','plain sm',same(draft,d.locations.defaults)?'disabled':'')}</span>
      <div class="actions">
        ${button('元に戻す','','undo-locations','plain sm',dirty?'':'hidden')}
        ${button('接続を確認','plug','check-locations')}
        ${button('変更を保存','save','save-locations','primary',dirty?'':'disabled')}
      </div>
    </div>
  </section>`
}
function update(next,reset=true) {
  draft=next
  const panel=$('#locations')
  if(!panel)return
  if(reset) {
    pending++
    checked=null
    $('#location-message').innerHTML=''
    for(const layer of layers)$('#'+layer+'-status').innerHTML=''
  }
  for(const layer of layers) {
    const input=$('#'+layer+'-path')
    if(input.value!==next[layer])input.value=next[layer]
    input.title=next[layer]
    $('#'+layer+'-name').textContent=folderName(next[layer],layer)
  }
  $('#bronze-read-only').checked=next.bronze_read_only
  const changed=!same(next,saved())
  $('[data-action="save-locations"]').disabled=!changed&&!checked?.repair_silver
  $('[data-action="undo-locations"]').hidden=!changed
  $('[data-action="default-locations"]').disabled=same(next,state.data.locations.defaults)
  $('[data-action="check-locations"]').disabled=false
}
function setPath(layer,path) {
  const next = {...draft,[layer]:path}
  if(layer==='bronze'&&path!==draft.bronze) {
    const defaults=state.data.locations.defaults
    next.bronze_read_only=path===state.data.paths.bronze?saved().bronze_read_only:
      path===defaults.bronze?defaults.bronze_read_only:true
  }
  update(next)
}
document.addEventListener('input',e=>{
  if(e.target.id==='bronze-read-only')update({...draft,bronze_read_only:e.target.checked})
  for(const layer of layers)if(e.target.id===layer+'-path')setPath(layer,e.target.value)
})
document.addEventListener('keydown',e=>{
  if(e.key==='Enter'&&!e.isComposing&&layers.some(k=>e.target.id===k+'-path')) {
    e.preventDefault()
    $('[data-action="check-locations"]').click()
  }
})
actions['copy-location']=el=>clipboard(draft[el.dataset.layer])
actions['default-locations']=()=>update({...draft,...state.data.locations.defaults})
actions['undo-locations']=()=>update(saved())
actions['path-help']=()=>{
  const windows=String.raw`\\fileserver\営業部\提案資料`
  modal('共有フォルダの使い方',`<div class="guide">
    <h3>1. いつものアカウントで共有先を開く</h3>
    <p>LayerFlow を起動した PC からアクセスできるフォルダを使います。ログインや VPN 接続は先に OS 側で行ってください。</p>
    <h3>2. Bronze に既存のフォルダを指定</h3>
    <p>Windows はエクスプローラーからパスをコピーできます。ネットワークドライブも使えます。</p>
    <div class="path-example"><code>${esc(windows)}</code><code>Z:\\提案資料</code></div>
    <p>macOS・Linux では共有先をマウントし、<code>/Volumes/営業部/提案資料</code> などのパスを指定します。原本の読み取り権限があれば変換できます。</p>
    <h3>3. Silver は別のフォルダへ</h3>
    <p>変換結果を保存する専用の場所を指定してください。Bronze と同じ場所や、その親・子フォルダは選べません。</p>
    ${notice('接続確認では Bronze を参照し、Silver には小さな一時フォルダを作成して削除します。パスワードは保存しません。','','shield-check')}
    <p>保存先を変更すると、フォルダ監視と定期実行が停止します。ジョブ・予定・履歴は保存先の組み合わせごとに管理されます。</p>
    </div>`,cancel('閉じる'),'wide')
}

async function check(review) {
  const rev=++pending, panel=$('#locations'), message=$('#location-message')
  const current=()=>pending===rev&&panel.isConnected
  if(!draft.bronze.trim()||!draft.silver.trim()) {
    message.innerHTML=notice('Bronze と Silver の両方を指定してください。','danger','triangle-alert')
    $(!draft.bronze.trim()?'#bronze-path':'#silver-path').focus()
    return
  }
  for(const layer of layers)$('#'+layer+'-status').innerHTML=''
  checked=null
  $('[data-action="save-locations"]').disabled=true
  $('[data-action="check-locations"]').disabled=true
  message.innerHTML=`<div class="location-progress"><span class="spin"></span>フォルダの接続と権限を確認しています…</div>`
  try {
    const result=await api('locations/check','POST',draft)
    if(!current())return
    checked=result
    $('#bronze-status').innerHTML=icon('circle-check',15)+'読み取り可'
    $('#silver-status').innerHTML=icon('circle-check',15)+(result.create_silver?'保存時に新規作成':'書き込み可')
    message.innerHTML=result.create_silver?notice('Silver はまだ存在しません。保存時に新しいフォルダを作成します。'):
      result.repair_silver?notice('Silver の管理ファイルが見つかりません。接続先が正しければ「変更を保存」で再設定できます。','warn'):''
    if(review)showReview(result)
  } catch(exc) {
    if(current()) {
      message.innerHTML=notice(exc.message,'danger','triangle-alert')
      message.scrollIntoView({block:'nearest'})
    }
  } finally {
    if(current())update(draft,false)
  }
}
actions['check-locations']=()=>check(false)
actions['save-locations']=()=>check(true)

function showReview(result) {
  const changePaths=layers.some(layer=>result[layer]!==state.data.paths[layer])
  const paths=layers.map(layer=>`<div class="review-location"><h3><span class="tiny-stack ${layer}">${icon('layers',18)}</span>
    ${titles[layer]}<small>${layer==='bronze'?(result.bronze_read_only?'読み取り専用':'追加を許可'):result.create_silver?'新規作成':'書き込み可'}</small></h3>
    <code>${esc(result[layer])}</code></div>`).join('')
  const body=`<div class="review-body">${paths}
    <p>原本や以前の変換結果は移動しません。変換ルールと登録済みのスクリプトは引き継ぎます。</p>
    ${changePaths?notice('変換結果と履歴はこのフォルダの組み合わせで表示されます。以前の場所に戻せば、過去の履歴を確認できます。') : ''}
    ${result.repair_silver?notice('Silver の管理ファイルを作り直します。ネットワーク共有を利用中の場合は、正しいドライブに接続されていることを確認してください。','warn','triangle-alert'):''}
    ${(changePaths||result.repair_silver||result.create_silver)&&state.data.schedules.some(s=>s.enabled)?notice('現在の定期実行を一時停止します。元の場所に戻した後も再開には確認が必要です。','warn','calendar-clock'):''}
    ${(changePaths||result.repair_silver||result.create_silver)&&state.data.settings.watch?notice('フォルダ監視をオフにします。変換ルールを確認してから再開してください。','warn','radio'):''}
    ${!result.bronze_read_only?notice('このアプリから Bronze にファイルやフォルダを追加できます。','warn','unlock'):''}
    </div>`
  modal('フォルダの変更を確認',body,cancel()+button(result.create_silver?'作成して保存':'保存する','check','apply-locations','primary'))
  const payload={...draft,...result}
  actions['apply-locations']=async el=>{
    el.disabled=true
    const container=$('.review-body')
    try {
      const applied=await api('locations','PUT',payload)
      if(container.isConnected)close()
      draft=null
      await state.reload()
      toast(applied.paused?'保存しました。フォルダ監視をオフにしました。':'フォルダ設定を保存しました')
    } finally {el.disabled=false}
  }
}

actions['browse-location']=el=>{
  const layer=el.dataset.layer
  const title=titles[layer], limited=state.data.locations.limited
  const makeNew=layer==='silver'&&!limited
  modal(title+' のフォルダを選択',`<div class="folder-browser">
    <div class="picker-tools">
      ${button('場所一覧','home','picker-home','sm places-btn','title="場所の一覧" aria-label="場所の一覧"')}
      ${iconBtn('arrow-up','上のフォルダ','picker-up','disabled')}
      <input id="picker-path" aria-label="フォルダのパス" value="${attr(draft[layer])}" placeholder="${limited?'フォルダを選択':'フォルダのパスを入力'}" autocomplete="off" spellcheck="false" ${limited?'readonly':''}>
      ${button('開く','','picker-go','sm',limited?'hidden':'')}
    </div>
    <div class="picker-caption"><strong>場所の一覧</strong>
      ${makeNew?button('新しいフォルダ','folder-plus','picker-new','plain sm','hidden'):''}</div>
    <div id="picker-browser">${spin}</div>
    <div id="picker-pager"></div>
    <div id="picker-create" hidden><label class="field">新しいフォルダ名<input id="picker-name" autocomplete="off" maxlength="255"
      placeholder="例　変換結果"></label><p class="hint">「変更を保存」で確定すると作成されます。</p></div>
    <p class="hint">${limited?'デモ用の場所から選択してください。':'一覧に表示されない共有先はパスを入力して「開く」を押してください。'}</p>
  </div>`,cancel()+button('このフォルダを選択','check','choose-location','primary','disabled'),'wide picker-dialog')
  const area=$('.folder-browser'), target=$('#picker-path'), body=$('#picker-browser')
  const save=$('[data-action="choose-location"]'), up=$('[data-action="picker-up"]')
  const create=$('#picker-create'), name=$('#picker-name'), add=$('[data-action="picker-new"]')
  const caption=$('.picker-caption strong'), pager=$('#picker-pager')
  const feedback=$('#modal .feedback')
  let seq=0, page
  const toggleName=show=>{
    create.hidden=!show
    name.value=''
    if(show)name.focus()
    save.disabled=show||!page?.selectable
    if(add)add.setAttribute('aria-expanded',String(show))
  }
  async function open(path='',offset=0) {
    const call=++seq
    page=null
    toggleName(false)
    target.value=path
    target.scrollLeft=target.scrollWidth
    if(add)add.hidden=true
    up.disabled=true
    feedback.innerHTML=''
    pager.innerHTML=''
    body.innerHTML=spin
    caption.textContent=path?'フォルダ':'場所の一覧'
    try {
      const data=await api('locations/browse','POST',{layer,path,offset})
      if(!area.isConnected||call!==seq)return
      page=data
      target.value=data.path
      target.scrollLeft=target.scrollWidth
      up.disabled=!data.path
      save.disabled=!data.selectable
      if(add)add.hidden=!data.path
      const rows=data.directories
      const top=!data.path
      body.classList.toggle('shortcuts',top)
      caption.textContent=top?'場所の一覧':`フォルダ　${data.total.toLocaleString('ja-JP')} 件`
      body.innerHTML=rows.map((dir,i)=>`<button type="button" class="picker-row" data-action="picker-child" data-index="${i}">
        <span class="dir-icon">${icon(top?(dir.name==='共有サンプル'?'network':'hard-drive'):'folder',19)}</span>
        <span>${esc(dir.name)}${top?`<small>${esc(dir.path)}</small>`:''}</span>${icon('chevron-right',16)}</button>`).join('') ||
        `<div class="picker-empty">${icon('folder-open',28)}<p>この中にサブフォルダはありません。</p></div>`
      body.scrollTop=0
      if(data.total>rows.length)pager.innerHTML=`<div class="pager">${offset+1}〜${offset+rows.length} 件
        ${iconBtn('chevron-left','前のページ','picker-prev',offset?'':'disabled')}
        ${iconBtn('chevron-right','次のページ','picker-next',offset+rows.length<data.total?'':'disabled')}</div>`
    } catch(exc) {
      if(area.isConnected&&call===seq) {
        body.innerHTML=`<div class="picker-empty">${icon('folder-search',26)}<p>${esc(exc.message)}</p>${button('場所の一覧に戻る','arrow-left','picker-home','sm')}</div>`
      }
    }
  }
  const visit=()=>open(target.value.trim())
  target.addEventListener('input',()=>{
    seq++
    toggleName(false)
    save.disabled=true
    if(add)add.hidden=true
    if(!page)body.innerHTML='<div class="picker-empty"><p>パスを入力して「開く」を押してください。</p></div>'
  })
  target.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();visit()}})
  name.addEventListener('input',()=>{save.disabled=!name.value.trim()})
  name.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();save.click()}})
  actions['picker-home']=()=>open()
  actions['picker-up']=()=>open(page?.parent)
  actions['picker-go']=visit
  actions['picker-child']=row=>open(page.directories[Number(row.dataset.index)].path)
  actions['picker-prev']=()=>open(page.path,Math.max(0,page.offset-150))
  actions['picker-next']=()=>open(page.path,page.offset+page.directories.length)
  actions['picker-new']=()=>toggleName(create.hidden)
  actions['choose-location']=()=>{
    if(!page||save.disabled)return
    let path=page.path
    if(!create.hidden) {
      const part=name.value.trim()
      if(!part||part.startsWith('.')||/[<>:"/\\|?*\x00-\x1f]|[ .]$/.test(part))throw new Error('区切り文字を含まないフォルダ名を入力してください。')
      path=path.replace(/[\\/]$/,'')+(state.data.locations.windows?'\\':'/')+part
    }
    close()
    setPath(layer,path)
    $('#'+layer+'-path').focus()
  }
  return open(limited?'':draft[layer].trim())
}

