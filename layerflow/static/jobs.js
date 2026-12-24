import {$,$$,actions,api,attr,button,cancel,close,confirmBox,empty,esc,icon,iconBtn,
  link,modal,nav,notice,option,origins,pill,stamp,state,status,title,toast,toggle} from './ui.js'
import {showRun} from './runs.js'
import {toolIcon} from './workspace.js'

const weekdays=['月','火','水','木','金','土','日']
const frequencies={interval:'一定間隔',daily:'毎日',weekly:'毎週',monthly:'毎月'}
const toolById=id=>state.data.tools.find(t=>t.id===id && t.registered)
const jobById=id=>state.data.jobs.find(j=>j.id===id)
const scheduleById=id=>state.data.schedules.find(s=>s.id===id)
const canSchedule=job=>job && !job.problem && toolById(job.tool_id)?.schedulable
const missingRules=tool=>tool.id==='layerflow.convert'&&!tool.input_schema.properties.rule_id.enum.length
const ref=(type,record,suffix='')=>`${type}/${encodeURIComponent(record.id)}${suffix}`+
  (record.etag?'?etag='+encodeURIComponent(record.etag):'')
const zone=tz=>tz==='Asia/Tokyo'?'JST':'UTC'
function dateAt(iso,timezone) {
  if(!iso)return '—'
  const date=new Date(iso)
  const year=date.getUTCFullYear()===new Date().getUTCFullYear()?undefined:'numeric'
  return date.toLocaleString('ja-JP',{timeZone:timezone,year,month:'2-digit',day:'2-digit',
    weekday:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
}
function cadence(s) {
  if(s.frequency==='interval')return `${s.interval_minutes} 分ごと`
  const days=s.frequency==='weekly'?s.weekdays.map(day=>weekdays[day]).join('・')+'曜':
    s.frequency==='monthly'?s.day+'日':''
  return `${frequencies[s.frequency]}${days} ${s.time}`
}

function identity(job,tool) {
  const layerflow=tool&&tool.kind!=='function'
  const name=tool?.name||job.tool_id
  return `<div class="jobs-identity">
    ${toolIcon(tool||{kind:'function'},true)}
    <div><h3>${esc(job.name)}</h3><small>${layerflow?'LayerFlow / ':''}${esc(name)}</small></div></div>`
}

function lastExecution(run,schedule) {
  const id=run?.id||schedule?.last_run_id
  const iso=run?.started||schedule?.last_run
  const date=schedule?dateAt(iso,schedule.timezone):stamp(iso)
  const badge=run?.status?status(run.status):id?'履歴を見る':''
  const title=run?`${origins[run.origin]||run.origin} ・ ${date} の実行結果`:'実行結果を表示'
  const label=`${badge}${iso?`<small>${date}${schedule?' '+zone(schedule.timezone):''}${id?icon('arrow-up-right',13):''}</small>`:''}`
  return `<div class="jobs-cell"><span class="jobs-key">直近の実行</span>
    ${id?`<button type="button" class="jobs-last" title="${attr(title)}" data-action="show-run" data-id="${attr(id)}">${label}</button>`:
      label||'<span class="jobs-muted" title="直近の実行履歴に記録がありません">—</span>'}</div>`
}

function nextExecution(next,count,job) {
  let content
  if(next) {
    const time=next.enabled?dateAt(next.next_run,next.timezone)+' '+zone(next.timezone):'停止中'
    const timing=cadence(next)+(next.enabled?'':' '+zone(next.timezone))
    content=`<strong>${time}</strong><small>${esc(timing)}${count>1?` ・ ほか ${count-1} 件`:''}</small>`
  } else content=`<span class="jobs-muted">${canSchedule(job)?'未設定':'手動のみ'}</span>`
  if(job&&next)content=`<button type="button" title="スケジュールを表示" data-action="job-schedules" data-id="${attr(job.id)}">${content}</button>`
  return `<div class="jobs-cell jobs-next"><span class="jobs-key">次回の実行</span>${content}</div>`
}

function jobRow(job,recent) {
  const tool=toolById(job.tool_id), id=`data-id="${attr(job.id)}"`
  const schedules=state.data.schedules.filter(s=>s.job_id===job.id).sort(byNext)
  const info=job.problem||(!tool&&'ツールの登録を確認してください。')
  const previous=schedules.filter(s=>s.last_run_id&&s.last_run).sort((a,b)=>b.last_run.localeCompare(a.last_run))[0]
  let run=recent.find(r=>r.job_id===job.id)
  if(previous&&(!run||previous.last_run>run.started))run=recent.find(r=>r.id===previous.last_run_id)
  return `<article class="jobs-row" data-category="${attr(category(tool))}">
    ${identity(job,tool)}${lastExecution(run,run?null:previous)}${nextExecution(schedules[0],schedules.length,job)}
    <div class="jobs-controls">
      ${button('実行','play','run-job','sm play',id+(info||run?.status==='running'?' disabled':''))}
      ${canSchedule(job)?iconBtn('calendar-clock','スケジュールを追加','new-schedule',`data-job="${attr(job.id)}"`):''}
      ${iconBtn('pencil','ジョブを編集','edit-job',id)}
      ${iconBtn('trash-2','ジョブを削除','delete-job',id)}
    </div>${info?notice(info,'warn','circle-alert'):''}</article>`
}

function scheduleRow(s,recent) {
  const id=`data-id="${attr(s.id)}"`
  const job=jobById(s.job_id)||{name:s.job_id,problem:'ジョブが見つかりません。一覧を更新してください。'}
  const run=recent.find(r=>r.id===s.last_run_id)
  const issue=s.last_error||job.problem
  const attention=issue||['failed','interrupted','partial'].includes(run?.status)
  return `<article class="jobs-row schedule-row" data-enabled="${s.enabled}" data-attention="${Boolean(attention)}">
    ${identity(job,toolById(job.tool_id))}${lastExecution(run,s)}${nextExecution(s,1)}
    <div class="jobs-controls">
      <div class="schedule-state">${toggle(s.enabled,`${job.name} の定期実行`,'toggle-schedule',id)}
        ${s.enabled?'有効':'停止中'}</div>
      ${iconBtn('pencil','スケジュールを編集','edit-schedule',id)}
      ${iconBtn('trash-2','スケジュールを削除','delete-schedule',id)}
    </div>${issue?notice(issue,'danger','circle-alert'):''}</article>`
}

const byNext=(a,b)=>(a.next_run||'9999').localeCompare(b.next_run||'9999')
const category=tool=>tool?.kind==='function'?tool.category||'その他':tool?'LayerFlow':'未登録'
const scheduleStates={all:'すべて',enabled:'有効',paused:'停止中',attention:'要確認'}
let scheduleSearch=''
actions['job-schedules']=el=>{
  scheduleSearch=jobById(el.dataset.id).name
  nav('schedules')
}

function collection(scheduling,records,blank) {
  const {activity,history}=state.data
  const recent=activity?.recent||history||[]
  const page=scheduling?'schedules':'jobs'
  const previous=$(`#jobs-query[data-page="${page}"]`)
  const query=(scheduling&&scheduleSearch)||previous?.value||''
  if(scheduling)scheduleSearch=''
  if(!records.length)return `<section class="card jobs-panel">${blank}</section>`
  const categories=scheduling?[]:[...new Set(records.map(job=>category(toolById(job.tool_id))))]
  const group=previous?$('#jobs-filter')?.value:''
  const filter=scheduling?Object.entries(scheduleStates):[['','すべてのカテゴリ'],...categories.map(c=>[c,c])]
  const row=scheduling?scheduleRow:jobRow
  return `<section class="card jobs-panel"><div class="jobs-tools">
    <h2>${scheduling?'実行予定':'保存済みジョブ'}<span class="count" id="jobs-count">${records.length}</span></h2>
    <div><label class="input-search">${icon('search',16)}<input type="search" id="jobs-query" data-page="${page}"
      placeholder="ジョブ名・ツール名で検索" value="${attr(query)}" aria-label="ジョブ名・ツール名で検索"></label>
    <select id="jobs-filter" aria-label="${scheduling?'スケジュールの状態':'ツールのカテゴリ'}">
      ${filter.map(([key,label])=>option(key,label,key===group)).join('')}</select></div>
    </div><div class="jobs-head" aria-hidden="true"><span>ジョブ / ツール</span><span>直近の実行</span>
      <span>次回の実行</span><span>${scheduling?'状態・操作':'操作'}</span></div>
    <div id="jobs-rows">${records.map(item=>row(item,recent)).join('')}</div>
    <div id="jobs-missing" hidden>${empty('search-x','該当する項目がありません','検索条件を変更してください。',link('条件をクリア','clear-jobs','','rotate-ccw'))}</div></section>`
}

function filterJobs() {
  const input=$('#jobs-query')
  if(!input)return
  const term=input.value.trim().toLowerCase(), group=$('#jobs-filter').value
  const rows=$$('#jobs-rows article')
  let count=0
  for(const row of rows) {
    const {category,enabled,attention}=row.dataset
    const matches=category?(!group||category===group):
      group==='all'||group===(enabled==='true'?'enabled':'paused')||(group==='attention'&&attention==='true')
    row.hidden=!matches||!$('.jobs-identity',row).textContent.toLowerCase().includes(term)
    if(!row.hidden)count++
  }
  $('#jobs-count').textContent=count
  $('#jobs-missing').hidden=!!count
}
document.addEventListener('input',e=>{
  if(e.target.id==='jobs-query'||e.target.id==='jobs-filter')filterJobs()
})
actions['clear-jobs']=()=>{
  if(!$('#jobs-query'))return
  $('#jobs-query').value=''
  $('#jobs-filter').selectedIndex=0
  filterJobs()
}

export function jobsView() {
  const available=state.data.tools.some(t=>t.registered)
  const add=button('ジョブを作成','plus','new-job','primary',available?'':'disabled')
  queueMicrotask(filterJobs)
  return title('ジョブ',add,'ツールと入力内容を保存して、同じ条件で繰り返し実行できます。')+
    collection(false,state.data.jobs,empty('briefcase-business','ジョブはまだありません',
      available?'ツールを選び、よく使う入力内容に名前を付けて保存しましょう。':'先にツールを登録してください。',
      button('ツールを見る','boxes','go','','data-page="scripts"')))
}

export function schedulesView() {
  const {schedules,scheduler,jobs}=state.data
  const ready=jobs.some(canSchedule)
  const add=button('スケジュールを追加','plus','new-schedule','primary',ready?'':'disabled')
  const message=scheduler.error||(!scheduler.running?'スケジューラーが停止しています。定期実行にはサーバーの起動が必要です。':'')
  queueMicrotask(filterJobs)
  return title('スケジュール',add,'サーバーの起動中に、指定した間隔や時刻でジョブを自動実行します。')+
    (message?notice(message,'warn','circle-alert'):'')+
    collection(true,[...schedules].sort(byNext),empty('calendar-clock','スケジュールはまだありません',
      ready?'「スケジュールを追加」からジョブと実行時刻を選びます。':'まず、定期実行できるツールをジョブとして保存してください。',
      ready?link('ジョブを見る','go','data-page="jobs"'):button('ジョブを作成','plus','new-job')))
}

const delimiters={',':'カンマ（,）','\t':'タブ',';':'セミコロン（;）','|':'パイプ（|）'}
function parameter(tool,name) {
  const field=tool.input_schema.properties[name]||{}
  const spec=field.anyOf?.find(s=>s.type!=='null')||field
  const title=field.title||spec.title, description=field.description||spec.description
  const label=title||(tool.builtin&&description)||name
  return {...field,...spec,label,description:description!==label?description:'',
    required:tool.input_schema.required?.includes(name),nullable:field.anyOf?.some(s=>s.type==='null')}
}
function inputField(tool,name,i,args) {
  const spec=parameter(tool,name)
  const value=Object.hasOwn(args,name)?args[name]:spec.default
  const id='arg-'+i, isNull=spec.nullable && value===null
  const attributes=`id="${id}" name="${attr(name)}" data-arg ${isNull?'disabled':''}`
  const required=spec.required?'required':''
  const nullable=spec.nullable?`<label class="check"><input type="checkbox" data-null="${id}" ${isNull?'checked':''}>値なし</label>`:''
  let input
  if(spec.enum) {
    const items=spec.enum.map((v,k)=>option(v,spec.enumNames?.[k]||
      (name==='delimiter'&&Object.hasOwn(delimiters,v)?delimiters[v]:String(v)),value===v))
    const select=value!==undefined && !spec.enum.includes(value) || !items.length
    input=`<select ${attributes} ${required}>${select?option('',items.length?'選択してください':'候補がありません',true):''}${items.join('')}</select>`
  } else if(spec.type==='boolean') {
    input=`<input type="checkbox" ${attributes} ${value?'checked':''}>`
  } else if(spec.type==='number'||spec.type==='integer') {
    input=`<input type="number" ${attributes} step="${spec.type==='number'?'any':'1'}" ${required}
      ${spec.minimum!=null?`min="${attr(spec.minimum)}"`:''} ${spec.maximum!=null?`max="${attr(spec.maximum)}"`:''} value="${attr(value)}">`
  } else if(spec.type==='array'||spec.type==='object') {
    input=`<textarea ${attributes} ${required} class="json-input" rows="3" spellcheck="false"
      placeholder="${spec.type==='array'?'JSON 配列 [ ]':'JSON オブジェクト { }'}">${value!=null?esc(JSON.stringify(value,null,2)):''}</textarea>`
  } else if(['text','csv_text'].includes(name)||String(value).includes('\n')||spec.format==='textarea') {
    input=`<textarea ${attributes} ${required} rows="5">
${esc(value)}</textarea>`
  } else {
    const folder=tool.kind!=='function' && name==='folder'
    const placeholder=folder?'Bronze 直下':tool.kind==='converter'&&name==='destination'?tool.id:''
    input=`<input type="text" ${attributes} ${required} ${folder?'list="job-folders"':''} value="${attr(value)}" placeholder="${placeholder}">`
    if(folder)input+=`<datalist id="job-folders">${(state.data.folders||[]).map(f=>option(f,f)).join('')}</datalist>`
  }
  const label=esc(spec.label)+(required?' <span class="job-required">必須</span>':'')
  const checkbox=spec.type==='boolean'&&!spec.enum
  return `<div class="field"><div class="job-caption">${checkbox?
    `<label class="check">${input}${label}</label>`:`<label for="${id}">${label}</label>`}${nullable}</div>
    ${checkbox?'':input}
    ${spec.description?`<span class="hint">${esc(spec.description)}</span>`:''}</div>`
}
function argumentsForm(tool,args) {
  if(!tool)return notice('登録済みのツールを選んでください。','warn')
  if(missingRules(tool))
    return notice('変換ルールがありません。先にルールを作成し、有効にしてください。','warn')+
      link('変換ルールを開く','go','data-page="rules"')
  const names=Object.keys(tool.input_schema.properties||{})
  const retention=tool.kind==='function'?`<p class="hint">引数と結果は端末の実行履歴に残ります。${tool.allow_ai?'AI 連携でツールの参照を許可すると、AI からも確認できます。':''}</p>`:''
  const example=tool.example&&Object.keys(tool.example).length?`<div class="job-example">
    ${link('入力例を使う','tool-example','','lightbulb')}
    <div id="confirm-example" hidden role="alert">入力済みの値を例に置き換えますか？
      <div>${button('キャンセル','','cancel-example','sm')}${button('置き換える','','apply-example','sm primary')}</div>
    </div></div>`:''
  return `<p>${esc(tool.description)}</p>${retention}${example}${names.map((name,i)=>inputField(tool,name,i,args)).join('')||
    '<span class="hint">入力項目はありません。</span>'}`
}

actions['tool-example']=el=>{
  const tool=toolById($('#job-tool').value)
  const changed=$$('#tool-arguments [data-arg]').some(field=>{
    if(!Object.hasOwn(tool.example,field.name))return false
    const spec=parameter(tool,field.name)
    const raw=v=>v==null?'':typeof v==='object'?JSON.stringify(v,null,2):String(v)
    const now=field.disabled?'':field.type==='checkbox'?String(field.checked):field.value
    const original=spec.type==='boolean'&&!spec.enum?spec.default??false:spec.default??spec.enum?.[0]
    return field.validity.badInput||now!==raw(original)&&now!==raw(tool.example[field.name])
  })
  if(!changed)return actions['apply-example']()
  el.hidden=true
  $('#confirm-example').hidden=false
}
actions['cancel-example']=()=>{
  $('#confirm-example').hidden=true
  $('#tool-arguments [data-action="tool-example"]').hidden=false
}
actions['apply-example']=()=>{
  const tool=toolById($('#job-tool').value)
  for(const [i,field] of $$('#tool-arguments [data-arg]').entries()) {
    if(Object.hasOwn(tool.example,field.name))field.closest('.field').outerHTML=inputField(tool,field.name,i,tool.example)
  }
  actions['cancel-example']()
  $('#tool-arguments [data-arg]:enabled')?.focus()
}
function readInput(tool) {
  const args=Object.create(null)
  for(const el of $$('#tool-arguments [data-arg]')) {
    const spec=parameter(tool,el.name)
    if(el.disabled)args[el.name]=null
    else if(spec.enum) {
      const value=spec.enum.find(v=>String(v)===el.value)
      if(value===undefined)throw new Error(`${spec.label}を選択してください。`)
      args[el.name]=value
    } else if(el.type==='checkbox')args[el.name]=el.checked
    else if(el.type==='number') {
      if(el.value!=='')args[el.name]=el.valueAsNumber
    } else if(spec.type==='array'||spec.type==='object') {
      if(!el.value.trim()&&!spec.required)continue
      try {args[el.name]=JSON.parse(el.value)}
      catch {throw new Error(`${spec.label} に正しい JSON を入力してください。`)}
    } else args[el.name]=el.value
  }
  return {tool_id:tool.id,arguments:args}
}

function editor(save,toolId,args={},job) {
  const scheduling=save&&!job&&state.page==='schedules'
  const tools=state.data.tools.filter(t=>t.registered&&(!scheduling||t.schedulable))
  if(!tools.length)throw new Error('先にツールを登録してください。')
  const groups=[
    ['登録したツール',tools.filter(t=>t.kind==='function'&&!t.builtin)],
    ['標準ツール',tools.filter(t=>t.kind==='function'&&t.builtin)],
    ['LayerFlow',tools.filter(t=>t.kind!=='function')]
  ]
  const selected=toolId?tools.find(t=>t.id===toolId):groups.flatMap(([,items])=>items).find(t=>!missingRules(t))
  const choices=groups.filter(([,items])=>items.length).map(([label,items])=>
    `<optgroup label="${label}">${items.map(t=>option(t.id,t.name,selected===t)).join('')}</optgroup>`).join('')
  const count=job?state.data.schedules.filter(s=>s.job_id===job.id).length:0
  const controls=save?button('保存する','save','save-job','primary'):button('実行内容を確認','arrow-right','preview-tool','primary')
  modal(save?(job?'ジョブを編集':'ジョブを作成'):'ツールを実行',`<form id="job-form">
    ${save?`<label class="field">ジョブ名<input name="name" id="job-name" required autofocus maxlength="80"
      value="${attr(job?.name)}" placeholder="例　週次の売上集計"></label>`:''}
    <label class="field">ツール<select name="tool_id" id="job-tool">
      ${selected?'':option('','選択してください')}${choices}</select></label>
    <div id="tool-arguments">${argumentsForm(selected,args)}</div>
    ${job?.problem?notice(job.problem,'warn'):''}
    ${count?notice(`このジョブには ${count} 件のスケジュールがあります。ツールや入力内容を変更すると定期実行が停止します。内容を確認後、再開してください。`,'warn'):''}
    </form>`,cancel()+controls,'job-editor')
  const form=$('#job-form'), select=$('#job-tool')
  const proceed=$('#modal .modal-footer .primary')
  function updateButton() {
    const tool=toolById(select.value)
    proceed.disabled=!tool||missingRules(tool)
  }
  updateButton()
  // A Python function may have parameters named "reportValidity" or "addEventListener".
  EventTarget.prototype.addEventListener.call(form,'submit',e=>e.preventDefault())
  select.addEventListener('change',()=>{
    $('#tool-arguments').innerHTML=argumentsForm(toolById(select.value),select.value===selected?.id?args:{})
    updateButton()
  })
  $('#tool-arguments').addEventListener('change',e=>{
    if(e.target.dataset.null)$('#'+e.target.dataset.null).disabled=e.target.checked
  })
  function input() {
    const tool=toolById(select.value)
    if(!tool)throw new Error('ツールを選択してください。')
    return readInput(tool)
  }
  actions['preview-tool']=async()=>{
    if(HTMLFormElement.prototype.reportValidity.call(form))await previewTool(input(),form)
  }
  actions['save-job']=async()=>{
    if(!HTMLFormElement.prototype.reportValidity.call(form))return
    const data={name:$('#job-name').value.trim(),...input()}
    const saved=await api(job?ref('jobs',job):'jobs',job?'PUT':'POST',data)
    close()
    toast('ジョブを保存しました')
    if(state.page==='schedules'&&!job) {
      await state.reload()
      if(canSchedule(jobById(saved.id)))scheduleEditor(saved.id)
    } else if(state.page==='jobs'){
      actions['clear-jobs']()
      await state.reload()
    }
    else nav('jobs')
  }
}

function fromButton(el,save) {
  const args=JSON.parse(el.dataset.arguments||'{}')
  if(el.dataset.rule)args.rule_id=el.dataset.rule
  editor(save,el.dataset.tool,args)
}
actions['invoke-tool']=el=>fromButton(el,false)
actions['new-job']=el=>fromButton(el,true)
actions['edit-job']=el=>{
  const job=jobById(el.dataset.id)
  editor(true,job.tool_id,job.arguments,job)
}
actions['delete-job']=el=>{
  const job=jobById(el.dataset.id)
  const count=state.data.schedules.filter(s=>s.job_id===job.id).length
  if(count)return modal('ジョブを削除できません',notice(`「${job.name}」に ${count} 件のスケジュールがあります。先に削除してください。`,'warn'),
    cancel('閉じる')+button('スケジュールを見る','','go','primary','data-page="schedules"'))
  confirmBox('ジョブを削除',`「${job.name}」を削除しますか？`,'削除する',async()=>{
    await api(ref('jobs',job),'DELETE')
    close()
    await state.reload()
    toast('ジョブを削除しました')
  },true)
}

function inputSummary(tool,args) {
  const rows=Object.entries(args).map(([name,v])=>{
    const spec=parameter(tool,name)
    const value=spec.enumNames?.[spec.enum?.indexOf(v)]??(v===null?'値なし':
      typeof v==='boolean'?(v?'はい':'いいえ'):typeof v==='object'?JSON.stringify(v,null,2):v)
    return `<dt>${esc(spec.label)}</dt><dd>${esc(value===''?'（空欄）':value==='\t'?'タブ':value)}</dd>`
  })
  return rows.length?`<dl class="meta job-inputs">${rows.join('')}</dl>`:''
}
function planDetails(plan,force) {
  if(!plan)return ''
  const warnings=plan.warnings.map(w=>notice(w,'warn','triangle-alert')).join('')
  if(!plan.total)return warnings+notice('変換対象がありません。原本と条件を確認してください。','warn')
  return warnings+`<h3>Silver に出力するファイル</h3><div class="plan-summary">
    <span>対象 <b>${plan.total}</b> 件</span><span>新規・更新 <b>${plan.pending}</b> 件</span>
    <span>${force?'再変換':'変更なし'} <b>${plan.unchanged}</b> 件</span></div>
    <div class="plan-list">${plan.items.map(item=>`<div class="plan-row">
      <div class="plan-name">${esc(item.source)}<small>silver/${esc(item.target)}/</small></div>
      ${item.unchanged&&!force?pill('変更なし','gray'):pill('変換対象','purple')}</div>`).join('')}</div>
    ${plan.total>plan.items.length?`<p class="hint">先頭の ${plan.items.length} 件を表示中です。すべての対象を実行します。</p>`:''}`
}

async function previewTool(data,source,job) {
  const tool=toolById(data.tool_id)
  const result=await api('tools/preview','POST',data)
  if(!source.isConnected||(!job&&!$('#modal').open))return
  const {plan,revision,arguments:args}=result
  const busy=(state.data.activity?.recent||state.data.history||[])[0]?.status==='running'
  modal('実行内容の確認',`<h3>${esc(job?.name||tool.name)}</h3>${job?`<p>${esc(tool.name)}</p>`:''}
    ${inputSummary(tool,args)}${planDetails(plan,args.force)}
    ${busy?notice('別の処理が実行中です。完了後にもう一度お試しください。','warn'):''}`,
    (job?cancel():button('戻る','arrow-left','back-tool')+button('ジョブとして保存','save','save-as-job'))+
    button('実行する','play','confirm-tool','primary',busy||plan?.total===0?'disabled':''),plan?'wide job-editor':'job-editor')
  actions['back-tool']=()=>editor(false,tool.id,args)
  actions['save-as-job']=()=>editor(true,tool.id,args)
  actions['confirm-tool']=async el=>{
    const proof=plan?{plan_token:plan.plan_token}:{}
    const run=job?await api(ref('jobs',job,'/run'),'POST',proof):
      await api('tools/run','POST',{tool_id:tool.id,arguments:args,revision,...proof})
    el.disabled=true
    if(el.isConnected && $('#modal').open)await showRun(run.id,0,true)
    await state.reload()
  }
}

actions['run-job']=el=>{
  const job=jobById(el.dataset.id)
  return previewTool({tool_id:job.tool_id,arguments:job.arguments},el,job)
}

function scheduleEditor(jobId,current) {
  const valid=state.data.jobs.filter(canSchedule)
  const spec=current||{frequency:'daily',time:'09:00',timezone:'Asia/Tokyo',weekdays:[0],day:1,interval_minutes:60,enabled:true}
  const job=jobId?valid.find(j=>j.id===jobId):valid[0]
  if(!valid.length)throw new Error('定期実行できるジョブがありません。ジョブを確認してください。')
  modal(current?'スケジュールを編集':'スケジュールを追加',`<form id="schedule-form">
    <label class="field">ジョブ<select name="job_id" required>
      ${job?'':option('','選択してください')}${valid.map(j=>option(j.id,j.name,job===j)).join('')}</select></label>
    <details id="schedule-inputs"></details>
    <div class="pair">
      <label class="field">頻度<select name="frequency">
        ${Object.entries(frequencies).map(([key,label])=>option(key,label,key===spec.frequency)).join('')}</select></label>
      <label class="field">タイムゾーン<select name="timezone">
        ${option('Asia/Tokyo','日本時間（JST）',spec.timezone==='Asia/Tokyo')}${option('UTC','UTC',spec.timezone==='UTC')}</select></label>
    </div>
    <div class="field" data-freq="weekly" role="group" aria-label="曜日">曜日
      <div class="schedule-days">${weekdays.map((day,i)=>`<label class="ext-option">
        <input type="checkbox" name="weekdays" value="${i}" ${spec.weekdays.includes(i)?'checked':''}>${day}</label>`).join('')}</div></div>
    <label class="field" data-freq="monthly">日付<select name="day">
      ${Array.from({length:31},(_,i)=>option(i+1,(i+1)+'日',i+1===spec.day)).join('')}</select>
      <span class="hint">指定した日がない月は実行しません。</span></label>
    <label class="field" data-freq="daily weekly monthly">実行時刻<input type="time" name="time" value="${attr(spec.time)}" required></label>
    <label class="field" data-freq="interval">実行間隔（分）<input type="number" name="interval_minutes"
      min="1" max="525600" value="${attr(spec.interval_minutes)}" required></label>
    <div class="live-preview" id="schedule-preview" role="status"></div>
    <label class="check"><input type="checkbox" name="enabled" ${spec.enabled?'checked':''}>定期実行を有効にする</label>
  </form>`,cancel()+button('保存する','save','save-schedule','primary'))
  const form=$('#schedule-form'), preview=$('#schedule-preview'), save=$('[data-action="save-schedule"]')
  form.addEventListener('submit',e=>e.preventDefault())
  function showJob() {
    const selected=jobById(form.elements.job_id.value)
    const tool=selected&&toolById(selected.tool_id)
    $('#schedule-inputs').innerHTML=tool?`<summary>${esc(tool.name)} の入力内容</summary>`+
      (inputSummary(tool,selected.arguments)||'<p>入力項目はありません。</p>'):''
  }
  form.elements.job_id.addEventListener('change',showJob)
  showJob()
  function readSchedule() {
    const f=new FormData(form)
    return {job_id:f.get('job_id'),frequency:f.get('frequency'),time:f.get('time')??'09:00',
      timezone:f.get('timezone'),day:Number(f.get('day')??1),interval_minutes:Number(f.get('interval_minutes')??60),
      weekdays:f.get('frequency')==='weekly'?f.getAll('weekdays').map(Number):[0],enabled:f.has('enabled')}
  }
  let timer,version=0
  function updatePreview() {
    const ticket=++version
    clearTimeout(timer)
    save.disabled=true
    const frequency=form.elements.frequency.value
    for(const group of $$('[data-freq]',form)) {
      group.hidden=!group.dataset.freq.split(' ').includes(frequency)
      for(const field of $$('input,select',group))field.disabled=group.hidden
    }
    const data=readSchedule()
    if(!form.checkValidity()||!data.weekdays.length) {
      preview.textContent=data.weekdays.length?'ジョブと実行条件を確認してください。':'曜日を 1 つ以上選んでください。'
      return
    }
    preview.textContent='実行予定を確認中…'
    timer=setTimeout(async()=>{
      if(!form.isConnected)return
      try {
        const {next_runs:runs,job_etag}=await api('schedules/preview','POST',data)
        if(ticket!==version)return
        if(job_etag!==jobById(data.job_id).etag)throw new Error('ジョブが変更されました。一覧を更新してください。')
        // An unchanged interval keeps the previous next_run instead of restarting from now.
        const preserve=current?.next_run && current.job_id===data.job_id && data.enabled &&
          current.frequency==='interval' && data.frequency==='interval' && current.interval_minutes===data.interval_minutes
        const dates=preserve?runs.map((_,i)=>Date.parse(current.next_run)+i*60000*data.interval_minutes):runs
        preview.innerHTML=`<strong>${icon('calendar-days',16)}${data.enabled?'実行予定':'有効にした場合の実行予定'}（${zone(data.timezone)}）</strong>
          <div class="schedule-dates">${dates.map(iso=>`<span>${dateAt(iso,data.timezone)}</span>`).join('')}</div>`
        save.disabled=false
      } catch(e) {
        if(ticket===version)preview.innerHTML=notice(e.message,'danger')
      }
    },150)
  }
  form.addEventListener('input',updatePreview)
  updatePreview()
  actions['save-schedule']=async()=>{
    if(!form.reportValidity())return
    const data=readSchedule()
    const path=current?ref('schedules',current):'schedules'
    const etag=encodeURIComponent(jobById(data.job_id).etag)
    await api(path+(path.includes('?')?'&':'?')+'job_etag='+etag,current?'PUT':'POST',data)
    close()
    toast('スケジュールを保存しました')
    if(state.page==='schedules'){
      actions['clear-jobs']()
      await state.reload()
    }
    else nav('schedules')
  }
}

actions['new-schedule']=el=>scheduleEditor(el.dataset.job)
actions['edit-schedule']=el=>{
  const s=scheduleById(el.dataset.id)
  scheduleEditor(s.job_id,s)
}
actions['toggle-schedule']=async el=>{
  const s=scheduleById(el.dataset.id)
  await api(ref('schedules',s,'/enabled'),'POST',{enabled:!s.enabled})
  await state.reload()
  toast(s.enabled?'定期実行を停止しました':'定期実行を再開しました')
}
actions['delete-schedule']=el=>{
  const s=scheduleById(el.dataset.id)
  confirmBox('スケジュールを削除',`「${jobById(s.job_id)?.name||s.job_id}」のスケジュールを削除しますか？\n${cadence(s)}（${zone(s.timezone)}）\nジョブは残ります。`,
    '削除する',async()=>{
      await api(ref('schedules',s),'DELETE')
      close()
      await state.reload()
      toast('スケジュールを削除しました')
    },true)
}
