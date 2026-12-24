import {$,$$,actions,api,attr,basename,button,bytes,cancel,close,count,dirname,empty,error,esc,extension,fileIcon,
  icon,iconBtn,link,modal,nav,notice,option,ruleById,saveBlob,scriptById,stamp,state,status,title,toast} from './ui.js'
import {filterInput,folderSettings} from './views.js'
import {preview} from './runs.js'

const size=30
const f=state.files
export function setLayer(layer, folder='') {
  Object.assign(f,{layer,term:'',folder,status:'',order:'recent',page:0})
  f.selection.clear()
  nav('files')
}
actions.layer=el=>setLayer(el.dataset.layer)
export function filesView() {
  const d=state.data, bronze=f.layer==='bronze'
  const canAdd=bronze&&!d.locations.bronze_read_only&&!d.location_errors.bronze
  const list=d[f.layer]
  const folders=bronze ? d.folders : [...new Set(list.flatMap(v=>{
    const parts=dirname(v.target).split('/')
    return parts.map((_,i)=>parts.slice(0,i+1).join('/'))
  }))].sort()
  const statuses=bronze ? [['pending','未変換'],['done','変換済み'],['excluded','対象外']] :
    [['current','最新'],['stale','更新あり'],['old_script','要確認'],['edited','編集あり'],['orphan','原本なし']]
  return title('ファイル一覧',button('再読み込み','refresh-cw','reload') +
    (bronze?(canAdd?button('ファイルを追加','upload','upload','primary'):folderSettings()):button('本文を検索','search','search','primary'))) +
  `<div class="tabs" role="group" aria-label="レイヤー">
     ${[['bronze','Bronze','原本'],['silver','Silver','変換済み']].map(([k,name,label])=>
       `<button class="${k===f.layer?'selected':''}" data-action="layer" data-layer="${k}"><span class="tiny-stack ${k}">${icon('layers',18)}</span>
        ${name}<span>${label}</span><small>${count(d[k].length)}</small></button>`).join('')}
   </div>
   <div class="path-bar">${icon('folder-open',17)}<code title="${attr(d.paths[f.layer])}">${esc(d.paths[f.layer])}</code>
     ${iconBtn('copy','場所をコピー','copy-path',`data-path="${attr(d.paths[f.layer])}"`)}
     ${iconBtn('folder-cog','フォルダ設定を開く','go','data-page="settings"')}
     ${canAdd?button('新規フォルダ','folder-plus','new-folder','sm'):bronze&&d.locations.bronze_read_only?`<span class="read-lock">${icon('lock',14)}読み取り専用</span>`:''}
   </div>
   ${d.location_errors[f.layer]?notice(d.location_errors[f.layer],'warn','triangle-alert'):''}
   <section class="card file-shell">
     <div class="card-tools file-tools">${filterInput('file-query','ファイル名やパスを検索',f.term)}
       <select aria-label="対象フォルダ" id="folder-select">${option('','すべてのフォルダ')}
         ${folders.map(dir=>option(dir,dir,dir===f.folder)).join('')}</select>
       <select aria-label="ステータス" id="file-filter">${option('','すべての状態')}${statuses.map(([k,v])=>option(k,v,k===f.status)).join('')}</select>
       <select aria-label="並び順" id="order-select">${option('recent','新しい順',f.order==='recent')}${option('name','名前順',f.order==='name')}${option('size','サイズ順',f.order==='size')}</select>
     </div>
     <div id="file-list">${fileList()}</div>
   </section>`
}
function filtered() {
  const bronze=f.layer==='bronze'
  return state.data[f.layer].filter(x=>(!f.folder || x.path.startsWith(f.folder+'/')) &&
    (!f.status || f.status===x.status) && (x.path+' '+(x.source||'')).toLowerCase().includes(f.term.toLowerCase()))
    .sort((a,b)=>f.order==='name'? a.path.localeCompare(b.path,'ja',{numeric:true}):
      f.order==='size'?b.size-a.size:new Date(bronze?b.modified:b.updated)-new Date(bronze?a.modified:a.updated))
}
function resultsLabel(item) {
  if (!item.outputs.length) return '<span class="subtle">—</span>'
  return link(`${item.outputs.length} 件`,'open-bronze',`data-path="${attr(item.path)}"`)
}
export function fileList() {
  if(state.data.location_errors[f.layer])return empty('wifi-off','フォルダに接続できません','接続を確認して再読み込みするか、別の場所を選んでください。',folderSettings())
  const bronze=f.layer==='bronze', entries=filtered(), overall=state.data[f.layer].length
  if (!entries.length) return empty(overall?'search-x':'folder-open',overall?'一致するファイルはありません':'ファイルはまだありません',
    overall?'検索条件を変更してください。':bronze?'原本をフォルダに追加してください。':'変換後のファイルがここに表示されます。',
    overall?button('条件をクリア','','clear-filters','sm'):bronze?(state.data.locations.bronze_read_only||state.data.location_errors.bronze?
      folderSettings():button('ファイルを追加','upload','upload','sm')):button('変換ルールを見る','workflow','go','sm','data-page="rules"'))
  f.page=Math.max(0,Math.min(f.page,Math.ceil(entries.length/size)-1))
  const start=f.page*size, slice=entries.slice(start,start+size)
  const all=slice.every(x=>f.selection.has(x.path))
  return `${bronze&&f.selection.size?`<div class="selection"><strong>${f.selection.size} 件選択中</strong>
    ${link('選択を解除','unselect','','')}${button('選択して実行','play','selected-run','sm primary')}</div>`:''}
    <div class="table-wrap"><table class="file-table">
      <thead><tr>${bronze?`<th class="check-col"><input type="checkbox" aria-label="このページを全選択" id="select-all" ${all?'checked':''}></th>`:''}
       <th>ファイル名</th><th>状態</th><th class="col-result">${bronze?'変換結果':'原本'}</th><th class="col-size">サイズ</th>
       <th class="col-date">${bronze?'更新日時':'変換日時'}</th><th></th></tr></thead>
      <tbody>${slice.map(x=>{
        const data=`data-path="${attr(x.path)}"`
        return `<tr class="clickable ${bronze&&f.selection.has(x.path)?'selected':''}" data-action="open-${f.layer}" ${data}>
          ${bronze?`<td class="check-col"><input type="checkbox" class="choose-file" aria-label="${attr(x.path)} を選択" value="${attr(x.path)}" ${f.selection.has(x.path)?'checked':''}></td>`:''}
          <td><button type="button" class="row-title" title="${attr(x.path)}">${fileIcon(extension(x.path),31)}
            <span><strong>${esc(basename(x.path))}</strong><small>${esc(dirname(x.path)||'bronze /')}</small></span></button></td>
          <td>${status(x.status)}</td>
          <td class="col-result">${bronze?resultsLabel(x):`<button class="text-action" data-action="open-bronze" data-path="${attr(x.source)}">${esc(basename(x.source))}</button>`}</td>
          <td class="col-size">${bytes(x.size)}</td>
          <td class="col-date">${stamp(bronze?x.modified:x.updated)}</td>
          <td>${iconBtn('download','ダウンロード','download',`data-layer="${f.layer}" ${data}`)}</td></tr>`
      }).join('')}</tbody>
    </table></div>
    <div class="pager"><span>${entries.length} 件中 ${start+1}〜${start+slice.length} 件</span>
      ${iconBtn('chevron-left','前のページ','file-prev',start?'':'disabled')}
      ${iconBtn('chevron-right','次のページ','file-next',entries.length>start+size?'':'disabled')}</div>`
}
export const updateFiles = () => { if($('#file-list')) $('#file-list').innerHTML=fileList() }
actions['file-prev']=()=>{f.page--;updateFiles()}
actions['file-next']=()=>{f.page++;updateFiles()}
actions['clear-filters']=()=>setLayer(f.layer)
actions.unselect=()=>{f.selection.clear();updateFiles()}
actions['selected-run']=()=>preview({files:[...f.selection]})
actions['run-one']=el=>preview({files:[el.dataset.path]})
actions.download=async el=>{
  const {layer,path}=el.dataset
  const data=await api('download?'+new URLSearchParams({layer,path}))
  saveBlob(data,basename(path))
}
document.addEventListener('change',e=>{
  const el=e.target
  if(el.id==='select-all'||el.classList.contains('choose-file')) {
    const selected=el.id==='select-all'?$$('.choose-file'):[el]
    selected.forEach(input=>{if(el.checked) f.selection.add(input.value);else f.selection.delete(input.value)})
    updateFiles()
  }
})

const outputLink=path=>`<button class="file-link" type="button" data-action="open-silver" data-path="${attr(path)}">
  ${fileIcon(extension(path),24)}<span>${esc(path)}</span>${icon('chevron-right',15)}</button>`
actions['open-bronze']=el=>{
  const path=el.dataset.path
  const x=state.data.bronze.find(v=>v.path===path)
  if(!x) throw new Error('原本が見つかりません。再読み込みしてください。')
  modal('原本の詳細',`<div class="detail-title">${fileIcon(extension(path),38)}
      <div><h3>${esc(basename(path))}</h3>${status(x.status)}</div></div>
    <dl class="meta"><dt>原本</dt><dd>bronze/${esc(path)}</dd><dt>更新日時</dt><dd>${stamp(x.modified,true)}</dd>
      <dt>サイズ</dt><dd>${bytes(x.size)}</dd><dt>対象ルール</dt>
      <dd>${x.rules.map(key=>link(ruleById(key)?.name,'edit-rule',`data-id="${attr(key)}"`)).join('')||'一致するルールがありません'}</dd></dl>
    <h3>変換結果　${x.outputs.length} 件</h3>
    <div class="output-links">${x.outputs.map(outputLink).join('')||'<p class="subtle">まだ変換されていません。</p>'}</div>`,
     button('原本をダウンロード','download','download','',`data-layer="bronze" data-path="${attr(path)}"`) +
     (x.rules.length?button('変換を実行','play','run-one','primary',`data-path="${attr(path)}"`):
       button('ルールを追加','plus','new-rule','primary')))
}
async function openSilver(path,offset=0) {
  const x=state.data.silver.find(v=>v.path===path)
  if(!x) throw new Error('変換結果が見つかりません。フォルダを再読み込みしてください。')
  const data=x.readable?await api('read?'+new URLSearchParams({path,offset,limit:20000})):null
  modal('変換結果のプレビュー',`<div class="detail-title">${fileIcon(extension(path),36)}
      <div><h3>${esc(basename(path))}</h3>${status(x.status)}</div></div>
    <dl class="meta compact"><dt>保存先</dt><dd>silver/${esc(path)}</dd>
      <dt>原本</dt><dd>${link(x.source,'open-bronze',`data-path="${attr(x.source)}"`)}</dd>
      <dt>変換</dt><dd>${esc(scriptById(x.script_id)?.name||x.script_id)}　${link(stamp(x.updated,true),'show-run',`data-id="${x.run_id}"`)}</dd>
    </dl>
    ${x.status!=='current'?notice('原本または出力に変更があります。最新の資料と照合してください。','warn'):''}
    ${data ? `<div class="preview-text"><div class="preview-head">本文 <span>${bytes(x.size)}</span>${button('表示部分をコピー','copy','copy-code','sm')}</div>
       <pre id="config-code">${esc(data.text)}</pre></div>
       ${offset||data.next_offset ? `<div class="pager">${button('前へ','','read-prev','sm',offset?'':'disabled')}
       ${offset+1} 文字目から ${button('次へ','','read-next','sm',data.next_offset?'':'disabled')}</div>` : ''}`:
       notice('プレビュー対象外の形式です。ダウンロードして確認してください。')}`,
    cancel('閉じる')+button('ダウンロード','download','download','primary',`data-layer="silver" data-path="${attr(path)}"`),'wide')
  actions['read-next']=()=>openSilver(path,data.next_offset)
  actions['read-prev']=()=>openSilver(path,Math.max(0,offset-20000))
}
actions['open-silver']=async el=>{
  if(state.data.platform_only||state.data.settings_only)await state.reload(true)
  return openSilver(el.dataset.path, Number(el.dataset.offset)||0)
}
actions['new-folder']=()=>{
  modal('Bronze に新規フォルダを作成',`<label class="field">フォルダ名または相対パス
    <input id="new-directory" placeholder="例：営業部/提案資料" autofocus value="${attr(f.folder?f.folder+'/':'')}"></label>`,
    cancel()+button('作成','folder-plus','create-folder','primary'),'narrow')
}
actions['create-folder']=async()=>{
  const path=$('#new-directory').value.trim()
  if(!path) throw new Error('フォルダ名を入力してください。')
  const form=new FormData()
  form.append('path',path)
  await api('folders','POST',form)
  close()
  f.folder=path
  await state.reload()
  toast('フォルダを作成しました')
}
actions.search=async()=>{
  if(state.data.settings_only||state.data.platform_only)await state.reload(true)
  modal('ファイルを検索',`<label class="input-search global">${icon('search',20)}<input id="global-query" type="search"
    maxlength="200" autofocus placeholder="原本のファイル名、変換後の本文やパスを検索"></label>
    <div id="search-list"><p class="subtle">キーワードを入力すると、Bronze のファイル名と Silver の本文・パスを検索します。</p></div>`,'','wide search-modal')
  let rev=0
  const query=$('#global-query'), list=$('#search-list')
  query.addEventListener('input',async()=>{
    const q=query.value.trim(), token=++rev
    if(!q) { list.innerHTML='';return }
    list.innerHTML='<div class="loading"><span class="spin"></span>検索中…</div>'
    await new Promise(resolve=>setTimeout(resolve,220))
    if(token!==rev) return
    try {
      const outputs=await api('search?'+new URLSearchParams({query:q,limit:40}))
      if(token!==rev)return
      const originals=state.data.bronze.filter(x=>x.path.toLowerCase().includes(q.toLowerCase())).slice(0,30)
      const hits=(array,layer,label)=>array.length?`<h3>${label}　${array.length} 件</h3>
       ${array.map(x=>`<button class="search-hit" data-action="open-${layer}" data-path="${attr(x.path)}" data-offset="${Math.max(0,(x.offset||0)-200)}">
         ${fileIcon(extension(x.path),28)}<span><strong>${esc(x.path)}</strong>${x.snippet?`<small>${esc(x.snippet)}</small>`:''}</span>
         ${icon('chevron-right',16)}</button>`).join('')}`:''
      list.innerHTML=(hits(outputs,'silver','Silver ・ 変換結果')+hits(originals,'bronze','Bronze ・ 原本')) ||
        empty('search-x','一致する資料はありません','別のキーワードでお試しください。')
    } catch(e) {if(token===rev) error(e)}
  })
  query.addEventListener('keydown',e=>{if(e.key==='Enter' && !e.isComposing) $('.search-hit',list)?.click()})
}

