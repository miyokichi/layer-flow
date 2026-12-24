import {$,actions,api,attr,button,cancel,close,confirmBox,esc,icon,menu,modal,option,ruleById,
  getRuleSpec,scriptById,state,toast} from './ui.js'

function editor(rule, scriptId, duplicate=false) {
  const scripts=state.data.scripts.filter(s=>s.registered)
  const id=rule?.id && !duplicate ? rule.id : ''
  const r=rule || {name:'',folder:'',destination:'',pattern:'*',exclude:'',extensions:[],recursive:true,enabled:true}
  const chosen=scriptId||r.script_id||scripts[0]?.id
  modal(id?'ルールを編集':duplicate?'ルールを複製':'ルールを追加',`<form id="rule-form" data-id="${id}">
    <label class="field">ルール名<input name="name" required maxlength="80" placeholder="例：営業資料の変換"
      value="${attr(duplicate?r.name+' のコピー':r.name)}" autofocus></label>
    <label class="field">変換スクリプト<select name="script_id" required>
      ${!scripts.some(s=>s.id===chosen)?'<option value="">登録済みの関数を選択</option>':''}
      ${scripts.map(s=>option(s.id,s.name,s.id===chosen)).join('')}</select></label>
    <div class="field"><span>対象フォルダ</span>
      <div class="input-path"><span>bronze /</span><input list="dir-list" aria-label="対象フォルダ" name="folder" placeholder="すべてのフォルダ" value="${attr(r.folder)}" autocomplete="off">
      <datalist id="dir-list">${state.data.folders.map(f=>option(f,f)).join('')}</datalist></div>
      <label class="check"><input type="checkbox" name="recursive" ${r.recursive?'checked':''}>サブフォルダを含める</label>
    </div>
    <div class="field"><span>対象の拡張子</span><div id="extensions" class="extensions"></div></div>
    <div class="pair">
      <label class="field">ファイル名の条件<input name="pattern" maxlength="200" placeholder="例：*月報*" value="${attr(r.pattern)}"></label>
      <label class="field">除外する名前<input name="exclude" maxlength="200" placeholder="例：*下書き*" value="${attr(r.exclude)}"></label>
    </div>
    <div class="hint">拡張子を含む名前に適用します。* は任意の文字列、? は 1 文字に一致します。</div>
    <label class="field">出力フォルダ
      <span class="input-path"><span>silver /</span><input name="destination" aria-label="出力フォルダ" value="${attr(r.destination)}"></span>
      <span class="hint">この下に Bronze のフォルダ構成と原本名を引き継ぎます。</span>
    </label>
    <label class="check"><input type="checkbox" name="enabled" ${r.enabled?'checked':''}>ルールを有効にする</label>
    <div id="match-preview" class="live-preview" aria-live="polite"></div>
  </form>`,'<span id="live-count" role="status">確認中…</span>'+cancel()+button(id?'変更を保存':'ルールを追加',id?'check':'plus','save-rule','primary'),'rule-editor')
  const form=$('#rule-form'), count=$('#live-count')
  function extOptions(value) {
    const script=scriptById(form.elements.script_id.value)
    $('#extensions').innerHTML=(script?.extensions||[]).map(ext=>
      `<label class="ext-option"><input type="checkbox" name="ext" value="${attr(ext)}" ${!value.length||value.includes(ext)?'checked':''}>${esc(ext)}</label>`).join('')
    form.elements.destination.placeholder=script?.id||'出力フォルダ'
  }
  extOptions(r.extensions)
  let revision=0
  async function live() {
    const token=++revision
    await new Promise(resolve=>setTimeout(resolve,160))
    if(token!==revision||!form.isConnected) return
    const box=$('#match-preview',form)
    try {
      const p=await api('preview','POST',{draft:readRule(form)})
      if (token!==revision) return
      count.textContent=`対象 ${p.total} 件`
      box.innerHTML=`<strong>${icon('scan',16)} 一致する原本　${p.total} 件</strong>
        ${p.items.length ? `<span>出力例　silver/${esc(p.items[0].target)}/</span>` : '<span>今後追加するファイルも対象です。</span>'}`
    } catch(e) {
      if(token!==revision) return
      count.textContent='条件を確認'
      box.innerHTML=`<span class="bad">${esc(e.message)}</span>`
    }
  }
  form.elements.script_id.addEventListener('change',()=>{extOptions([]);live()})
  form.addEventListener('input',live)
  form.addEventListener('submit',e=>{e.preventDefault();$('[data-action="save-rule"]').click()})
  live()
}
function readRule(form) {
  const fd=new FormData(form), exts=fd.getAll('ext')
  if(!exts.length) throw new Error('拡張子を 1 つ以上選択してください。')
  return {
    name:fd.get('name').trim() || 'プレビュー',script_id:fd.get('script_id'),recursive:fd.has('recursive'),
    folder:fd.get('folder').trim(),enabled:fd.has('enabled'),destination:fd.get('destination').trim(),
    pattern:fd.get('pattern').trim() || '*',exclude:fd.get('exclude').trim(),extensions:exts
  }
}
async function prepareRule() {
  if(state.data.platform_only||state.data.settings_only)await state.reload(true)
}
actions['new-rule']=async el=>{await prepareRule();editor(null,el.dataset.script)}
actions['edit-rule']=async el=>{await prepareRule();editor(ruleById(el.dataset.id))}
actions['copy-rule']=el=>editor(ruleById(el.dataset.id),null,true)
actions['save-rule']=async()=>{
  const form=$('#rule-form')
  if(!form.reportValidity()) return
  if(!form.elements.name.value.trim()) throw new Error('ルール名を入力してください。')
  const id=form.dataset.id
  await api(id?'rules/'+id:'rules',id?'PUT':'POST',readRule(form))
  close()
  await state.reload()
  toast(id?'ルールを更新しました':'ルールを追加しました')
}
actions['toggle-rule']=async el=>{
  const rule=ruleById(el.dataset.id)
  await api('rules/'+rule.id,'PUT',{...getRuleSpec(rule),enabled:!rule.enabled})
  await state.reload()
  toast(rule.enabled?'ルールを無効にしました':'ルールを有効にしました')
}
actions['delete-rule']=el=>{
  const rule=ruleById(el.dataset.id)
  confirmBox('ルールを削除',`「${rule.name}」を削除します。原本、変換済みのファイル、過去の実行履歴は残ります。`,'削除する', async()=>{
    await api('rules/'+rule.id,'DELETE')
    close()
    await state.reload()
    toast('ルールを削除しました')
  },true)
}
actions['rule-menu']=el=>{
  const rule=ruleById(el.dataset.id), data=`data-id="${rule.id}"`
  menu(el,[
    ['ルールを編集','pencil','edit-rule',data],
    rule.enabled&&rule.usable&&['ジョブを作成','briefcase-business','new-job',`data-tool="layerflow.convert" data-rule="${attr(rule.id)}"`],
    ['複製','copy-plus','copy-rule',data],
    scriptById(rule.script_id)&&['ツール詳細','square-terminal','script-detail',`data-id="${attr(rule.script_id)}"`],
    rule.last && ['前回の実行結果','history','show-run',`data-id="${attr(rule.last.run_id)}"`],
    ['削除','trash-2','delete-rule',data,'destructive'],
  ])
}

