import {$,actions,api,attr,button,cancel,close,confirmBox,esc,icon,iconBtn,link,modal,nav,option,state,toast} from './ui.js'

export const layers=['bronze','silver']
export const kinds={pair:'フォルダセット',bronze:'入力フォルダ',silver:'出力フォルダ'}
export const presets=()=>state.data.locations.presets||[]
export const currentFolders=()=>({
  bronze:state.data.paths.bronze, silver:state.data.paths.silver,
  bronze_read_only:state.data.locations.bronze_read_only, revision:state.data.locations.revision
})
export const sameFolders=(a,b)=>layers.every(k=>a[k]===b[k])&&a.bronze_read_only===b.bronze_read_only
export function presetById(id){
  const item=presets().find(p=>p.id===id)
  if(!item)throw new Error('登録が見つかりません。画面を更新してください。')
  return item
}
const inUse=(item,current)=>item.kind==='pair'?sameFolders(item,current):
  item.kind==='silver'?item.silver===current.silver:
  item.bronze===current.bronze&&item.bronze_read_only===current.bronze_read_only
export const matchingPair=current=>presets().find(p=>p.kind==='pair'&&sameFolders(p,current))
export function currentName(){
  const current=currentFolders()
  return matchingPair(current)?.name||
    (sameFolders(current,state.data.locations.defaults)?'標準フォルダ':'個別指定')
}

// Each field can also reuse one side of a pair, without changing the other field.
export function folderOptions(layer,selected){
  const choices=presets().filter(p=>p[layer]).sort((a,b)=>(a.kind==='pair')-(b.kind==='pair'))
  if(!choices.length)return ''
  return `<select class="folder-choices" id="${layer}-choices" aria-label="登録済みの${kinds[layer]}から選択">
    <option value="" disabled ${selected?"":"selected"}>登録から選択</option>${choices.map(p=>option(p.id,(p.kind==='pair'?'セット ・ ':'')+p.name,p.id===selected)).join('')}
  </select>`
}

const glyphs={pair:'folders',bronze:'folder-input',silver:'folder-output'}
function pathLines(p){
  return layers.filter(k=>p[k]).map(k=>`<div class="preset-path" title="${attr(p[k])}">
    <span class="${k}">${k==='bronze'?'入力':'出力'}</span><span class="preset-root"><bdi dir="ltr">${esc(p[k])}</bdi></span></div>`).join('')
}
function row(p,chooser=false){
  const active=inUse(p,currentFolders()),id=`data-id="${attr(p.id)}"`
  const paired=p.kind==='pair'
  const use=paired?'切り替え':'選択'
  const action=paired?'switch-preset':'select-folder'
  return `<div class="preset-row${active?' current':''}" ${id}>
    <div class="preset-row-head"><span class="preset-symbol ${p.kind}">${icon(glyphs[p.kind],17)}</span>
      <strong title="${attr(p.name)}">${esc(p.name)}</strong>
      ${active?`<span class="preset-current">${icon('check',13)}使用中</span>`:''}
      ${chooser?'':`<div class="preset-edit-actions">
        ${iconBtn('pencil',p.name+'を編集','edit-preset',id)}
        ${iconBtn('trash-2',p.name+'の登録を解除','delete-preset',id)}</div>`}
    </div>
    ${pathLines(p)}
    <div class="preset-row-foot">${p.bronze?`<span>${icon(p.bronze_read_only?'lock':'unlock',13)}${p.bronze_read_only?'読み取り専用':'追加を許可'}</span>`:''}
      ${active&&paired?'':button(use,paired?'arrow-right-left':'check',action,'sm',id+` aria-label="${attr(p.name)}${paired?'に切り替え':'を選択'}"`)}
    </div>
  </div>`
}

let category='pair', query=''
const matches=(p,q)=>[p.name,p.bronze,p.silver].join(' ').toLowerCase().includes(q.trim().toLowerCase())
function results(){
  const items=presets().filter(p=>p.kind===category&&matches(p,query))
  if(!items.length){
    if(query)return '<p class="preset-blank">一致する登録がありません。</p>'
    return `<div class="preset-blank"><span class="preset-symbol ${category}">${icon(glyphs[category],24)}</span>
      <strong>${kinds[category]}は未登録です</strong>
      <p>${category==='pair'?'入力と出力をまとめて登録すると、セット名で切り替えられます。':'よく使う場所に名前を付けて、一覧から選べます。'}</p>
      ${button(kinds[category]+'を登録','plus','new-preset','sm',`data-kind="${category}"`)}</div>`
  }
  return items.map(p=>row(p)).join('')
}
export function presetLibrary(){
  const tabs=Object.keys(kinds).map((kind,i)=>{
    const n=presets().filter(p=>p.kind===kind).length
    return `<button type="button" data-action="preset-tab" data-kind="${kind}" aria-pressed="${category===kind}">
      ${['セット','入力','出力'][i]}<span>${n}</span></button>`
  }).join('')
  return `<section class="card preset-library" id="preset-library" aria-label="登録済みフォルダ">
    <div class="preset-library-head"><h2>${icon('book-marked',19)}登録済みフォルダ</h2>
      ${iconBtn('plus',kinds[category]+'を追加','new-preset',`data-kind="${category}"`)}</div>
    <div class="preset-tabs" role="group" aria-label="登録の種類">${tabs}</div>
    ${presets().length>4||query?`<label class="input-search">${icon('search',16)}
      <input id="preset-query" type="search" aria-label="登録名やパスで検索" placeholder="登録名やパスで検索" value="${attr(query)}"></label>`:''}
    <div id="preset-rows">${results()}</div>
  </section>`
}
export function selectCategory(kind){
  category=kind
  query=''
}
actions['preset-tab']=el=>{
  selectCategory(el.dataset.kind)
  $('#preset-library').outerHTML=presetLibrary()
  $('#preset-library [aria-pressed=true]').focus({preventScroll:true})
}
document.addEventListener('input',e=>{
  if(e.target.id==='preset-query'){
    query=e.target.value
    $('#preset-rows').innerHTML=results()
  }
})
export const presetUrl=p=>'locations/presets/'+p.id+'?etag='+encodeURIComponent(p.etag)
actions['delete-preset']=el=>{
  const p=presetById(el.dataset.id)
  confirmBox('登録を解除',`「${p.name}」を一覧から外します。使用中の設定、ファイル、ジョブ、実行履歴はそのまま残ります。`,
    '登録を解除',async()=>{
      await api(presetUrl(p),'DELETE')
      close()
      await state.reload()
      toast('登録を解除しました')
    },true)
}

export function folderSwitcher(){
  const name=currentName()
  return `<button class="folder-switcher" data-action="show-folder-sets" aria-label="フォルダセットを切り替え　${attr(name)}" title="使用中　${attr(name)}">
    ${icon('folders',16)}<strong>${esc(name)}</strong>${icon('chevrons-up-down',15)}</button>`
}
actions['show-folder-sets']=()=>{
  const pairs=presets().filter(p=>p.kind==='pair')
  const defaults=state.data.locations.defaults
  if(!pairs.some(p=>sameFolders(p,defaults)))pairs.push({...defaults,id:'default',kind:'pair',name:'標準フォルダ'})
  modal('フォルダセットを切り替え',`<div class="switcher-list">
    <p>使用する入力と出力を選び、接続先を確認してから切り替えます。</p>
    ${pairs.length>4?`<label class="input-search global">${icon('search',16)}<input type="search" id="switch-query" placeholder="セット名やパスで検索" aria-label="セットを検索" autofocus></label>`:''}
    <div id="switch-rows"></div></div>`,cancel('閉じる')+button('フォルダ設定を開く','folder-cog','manage-presets','primary'))
  const filter=()=>{
    const found=pairs.filter(p=>matches(p,$('#switch-query')?.value||''))
    $('#switch-rows').innerHTML=found.map(p=>row(p,true)).join('')||'<p class="preset-blank">一致するセットがありません。</p>'
  }
  $('#switch-query')?.addEventListener('input',filter)
  filter()
}
actions['manage-presets']=()=>{
  close()
  if(state.page==='settings')$('#preset-library').scrollIntoView({block:'nearest'})
  else nav('settings')
}
