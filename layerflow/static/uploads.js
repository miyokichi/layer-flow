import {$,inLayerFlow,actions,api,attr,button,bytes,cancel,close,error,esc,extension,fileIcon,icon,iconBtn,
  modal,notice,state,toast} from './ui.js'

let queue=[]
function uploadDialog(initial=[]) {
  if(state.data.locations.bronze_read_only)throw new Error('Bronze は読み取り専用です。')
  if(state.data.location_errors.bronze)throw new Error(state.data.location_errors.bronze)
  const folder=state.page==='files'&&state.files.layer==='bronze'?state.files.folder:''
  queue=initial
  modal('ファイルを追加',`<div class="upload-panel">
    <label class="field">Bronze 内の保存先
      <span class="input-path"><span>bronze /</span><input id="upload-path" placeholder="直下に保存 ／ フォルダ名を入力" list="folders" value="${attr(folder)}">
      <datalist id="folders">${state.data.folders.map(p=>`<option value="${attr(p)}">`).join('')}</datalist></span>
      <span class="hint">存在しないフォルダは自動的に作成します。</span>
    </label>
    <div class="drop">
      <div class="badge-icon">${icon('cloud-upload',26)}</div><h3>ファイルやフォルダをドロップ</h3>
      <p>1 ファイルあたり最大 128 MiB</p>
      <div class="actions">${button('ファイルを選択','file-plus','choose-files','sm')}${button('フォルダを選択','folder-plus','choose-folder','sm')}</div>
      <input type="file" id="choose-files" multiple hidden>
      <input type="file" id="choose-folder" webkitdirectory multiple hidden>
    </div>
    <div class="upload-queue"></div>
    ${notice(state.data.cloud?'このプレビューに追加した資料はクラウド上に保存されます。機密資料には手元の PC 上のアプリをお使いください。':'同名の原本は上書きしません。フォルダを追加すると階層も引き継ぎます。',state.data.cloud?'warn':'')}
    </div>`,cancel()+button('追加する','upload','send-files','primary','disabled'))
  for(const id of ['choose-files','choose-folder']) {
    const input=$('#'+id)
    input.addEventListener('change',()=>{
      queue.push(...Array.from(input.files,file=>({file,path:file.webkitRelativePath||file.name})))
      input.value=''
      update()
    })
  }
  update()
}
function update() {
  $('.upload-queue').innerHTML=queue.length ?
    `<div class="queue-title"><strong>${queue.length} ファイル</strong>${button('選択を解除','','clear-upload','sm plain')}</div>
    <div class="queue-list">${queue.slice(0,100).map(({file,path},i)=>
      `<div class="item">${fileIcon(extension(path),24)}<span>${esc(path)}</span><small>${bytes(file.size)}</small>
        ${iconBtn('x','選択から外す','remove-upload',`data-index="${i}"`)}</div>`).join('')}
        ${queue.length>100?`<small>ほか ${queue.length-100} ファイル</small>`:''}</div>`:''
  $('[data-action="send-files"]').disabled=!queue.length
}
actions.upload=()=>uploadDialog()
actions['choose-files']=()=>$('#choose-files').click()
actions['choose-folder']=()=>$('#choose-folder').click()
actions['remove-upload']=el=>{queue.splice(Number(el.dataset.index),1);update()}
actions['clear-upload']=()=>{queue=[];update()}
actions['send-files']=async()=>{
  if(!queue.length) return
  const dir=$('#upload-path').value.trim().replace(/\/+$/,'')
  const items=queue
  const failed=[],added=[]
  let abort=false
  modal('原本を追加中',`<div class="upload-progress"><strong>0 / ${items.length}</strong><progress value="0" max="${items.length}"></progress>
    <p>処理中のファイルが完了したところで中止できます。</p></div>`,button('中止','','stop-upload'))
  const panel=$('.upload-progress')
  actions['stop-upload']=()=>{abort=true}
  const onClose=()=>{abort=true}
  $('#modal').addEventListener('close',onClose,{once:true})
  for (const {file,path} of items) {
    if(abort) break
    try {
      if(file.size>128*1024*1024) throw new Error('128 MiB を超えています。')
      const form=new FormData()
      form.append('file',file)
      form.append('path',dir ? dir+'/'+path : path)
      added.push((await api('bronze','POST',form)).path)
    } catch(e) {
      failed.push(path+'　'+e.message)
    }
    $('progress',panel).value=added.length+failed.length
    $('strong',panel).textContent=`${added.length+failed.length} / ${items.length}`
  }
  $('#modal').removeEventListener('close',onClose)
  queue=[]
  await state.reload()
  if(!panel.isConnected||!$('#modal').open) {
    toast(`${added.length} 件追加、${failed.length} 件失敗`)
    return
  }
  const matched=added.filter(path=>state.data.bronze.find(x=>x.path===path)?.rules.length)
  modal('追加結果',`<div class="upload-done">
    <span class="badge-icon">${icon(added.length?'circle-check':'triangle-alert',26)}</span>
    <h3>Bronze に ${added.length} 件追加しました</h3>
    <p>${matched.length} 件が有効なルールの対象です。</p></div>
    ${added.length>matched.length?notice('条件に一致しない原本はそのまま保存しました。「変換ルール」で条件を追加できます。'):''}
    ${failed.length?notice(failed.slice(0,20).join('\n'),'warn','triangle-alert'):''}
    ${abort?notice('途中で中止しました。'):''}`,
    cancel('閉じる')+(matched.length?button('変換を確認','play','upload-run','primary'):button('ルールを追加','plus','new-rule','primary')))
  actions['upload-run']=()=>import('./runs.js').then(m=>m.preview({files:matched}))
}

async function unpack(entry) {
  if (entry.isFile) {
    const file=await new Promise((resolve,reject)=>entry.file(resolve,reject))
    return [{file,path:entry.fullPath.replace(/^\//,'')}]
  }
  const reader=entry.createReader(), output=[]
  while(true) {
    const items=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject))
    if(!items.length) break
    for(const item of items) output.push(...await unpack(item))
  }
  return output
}
const dropping = () => !$('#modal').open || !!$('.upload-panel')
function highlight(on) {
  $('#dropover').hidden=!on||$('#modal').open
  $('.drop')?.classList.toggle('dragging',on)
}
document.addEventListener('dragover',e=>{
  if(!Array.from(e.dataTransfer.types).includes('Files'))return
  e.preventDefault()
  if (dropping()&&inLayerFlow()&&state.page!=='settings'&&!state.data?.locations.bronze_read_only) highlight(true)
})
document.addEventListener('dragleave',e=>{if(!e.relatedTarget)highlight(false)})
document.addEventListener('drop',async e=>{
  e.preventDefault()
  highlight(false)
  if(!dropping()||!state.data||!inLayerFlow())return
  try {
    if(state.page==='settings')throw new Error('フォルダの場所は「参照」から選ぶか、パスを入力してください。')
    if(state.data.locations.bronze_read_only)throw new Error('Bronze は読み取り専用のため追加できません。')
    const files=[...e.dataTransfer.files]
    const roots=Array.from(e.dataTransfer.items,entry=>entry.webkitGetAsEntry?.()).filter(Boolean)
    const entries=roots.length ? (await Promise.all(roots.map(unpack))).flat() : files.map(file=>({file,path:file.name}))
    if(!entries.length)throw new Error('ファイルを取得できませんでした。ファイル選択から追加してください。')
    if($('#modal').open){queue.push(...entries);update()}else uploadDialog(entries)
  } catch(e) {error(e)}
})

