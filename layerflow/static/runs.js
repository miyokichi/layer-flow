import {$,$$,actions,api,attr,button,cancel,empty,esc,extension,fileIcon,icon,link,modal,
  notice,origins,pill,stamp,state,status,summary,toast} from './ui.js'

export async function preview(selection={}) {
  const plan=await api('preview','POST',selection)
  const force=Boolean(selection.force), script=selection.script_id
  const valid = plan.total && state.data.history[0]?.status!=='running'
  const available = plan.items.length===plan.total && plan.items.length>1
  const sorted=[...plan.items].sort((a,b)=>Number(a.unchanged)-Number(b.unchanged))
  const shownFiles=new Set()
  modal('実行内容の確認',`<div class="plan-title"><h3>${esc(plan.label)}</h3>${pill(`対象 ${plan.total} 件`,'purple')}</div>
    ${script?notice('単独実行ではフォルダ条件を使わず、対応する拡張子の原本を対象にします。','warn'):''}
    ${plan.warnings.map(w=>notice(w,'warn','triangle-alert')).join('')}
    ${plan.total?`<p class="body-text">原本を残して Silver に出力します。実行時に内容を照合し、変更がないものはスキップします。</p>
    <div class="plan-summary"><span>新規・更新 <b>${plan.pending}</b> 件</span><span>変換済み <b>${plan.unchanged}</b> 件</span></div>
    <div class="plan-list">${sorted.map(item=>{
      const already = shownFiles.has(item.source)
      shownFiles.add(item.source)
      return `<label class="plan-row">
      ${available && !already && (script || selection.rule_id) ? `<input type="checkbox" checked value="${attr(item.source)}">`:''}
      ${fileIcon(extension(item.source),26)}<span class="plan-name">${esc(item.source)}<small>${icon('corner-down-right',12)}silver/${esc(item.target)}/</small></span>
      ${item.unchanged?pill('変換済み','gray'):pill('変換対象','purple')}</label>`
    }).join('')}</div>
    ${plan.total>plan.items.length?`<p class="hint">先頭の ${plan.items.length} 件を表示中です。すべての対象を実行します。</p>`:''}
    <label class="check"><input id="force" type="checkbox" ${force?'checked':''}>変更のないファイルも再変換する</label>` :
     empty('search-x','変換対象がありません','原本を追加するか、ルールの条件をご確認ください。')}
    ${!valid&&plan.total ? notice('別の処理が実行中です。','warn'):''}`,
    cancel()+button('実行する','play','confirm-run','primary',valid?'':'disabled'),'wide')
  const controls=$$('.plan-list input')
  function updateSelection() {
    const chosen=controls.length ? controls.filter(el=>el.checked).length : plan.total
    const pending=controls.length ?
      controls.filter((el,i)=>el.checked&&!sorted[i].unchanged).length : plan.pending
    $('.plan-title .pill').textContent=`対象 ${chosen} 件`
    $('.plan-summary').innerHTML=$('#force').checked ?
      `<span>再変換を含む <b>${chosen}</b> 件</span>` :
      `<span>新規・更新 <b>${pending}</b> 件</span><span>変換済み <b>${chosen-pending}</b> 件</span>`
    $('[data-action="confirm-run"]').disabled=!chosen||!valid
  }
  for(const input of [...controls,$('#force')]) input?.addEventListener('change',updateSelection)
  actions['confirm-run']=async()=>{
    const files=$$('.plan-list input')
    const selected=files.filter(el=>el.checked).map(el=>el.value)
    if(files.length&&!selected.length) throw new Error('原本を 1 件以上選んでください。')
    const body={...selection,force:$('#force').checked,plan_token:plan.plan_token}
    if(files.length && selected.length!==files.length) {
      const check=await api('preview','POST',selection)
      if(check.plan_token!==plan.plan_token) throw new Error('原本やルールが変更されました。対象を確認し直してください。')
      body.files=selected
      const narrowed=await api('preview','POST',body)
      body.plan_token=narrowed.plan_token
    }
    const result=await api('runs','POST',body)
    state.files.selection.clear()
    await showRun(result.id,0,true)
    await state.reload()
  }
}

function runItems(run) {
  return run.items.map((i,index)=>`<div class="result">
    <div class="plan-row">${fileIcon(extension(i.source),26)}
      <div class="plan-name"><span>${esc(i.source)}</span><small>${esc(i.rule_name)} ・ ${esc(i.script_id)}</small></div>
      ${status(i.status)}</div>
    ${i.message&&i.status!=='skipped'?notice(i.message,i.status==='failed'?'danger':'','circle-alert'):''}
    ${i.status==='failed'&&!run.request?.draft?link('この原本で再試行','retry-source',`data-index="${index}"`,'rotate-cw'):''}
    ${i.files.map(f=>link(f,'open-silver',`data-path="${attr(f)}"`,'arrow-up-right')).join('')}
  </div>`).join('') || (run.status==='running'?`<p class="subtle">処理を準備しています…</p>`:run.total===0?'<p class="subtle">対象ファイルはありません。</p>':'')
}
export async function showRun(id,offset=0,submitted=false,failures=false,previousJob=null) {
  const current=await api(`runs/${id}?limit=50&offset=${offset}&failures_only=${failures}`)
  if(previousJob && (!previousJob.isConnected||!$('#modal').open)) return
  const done=current.status!=='running'
  const processed=current.success+current.failed+current.skipped
  const more=current.item_count > offset+50
  const title=done?'実行結果':current.tool_id?'実行中':'変換を実行中'
  const tool=current.tool_id&&state.data.tools.find(t=>t.id===current.tool_id&&t.registered)
  const details=(label,v)=>`<div class="code-box output-json"><div><span>${label}</span>${button('コピー','copy','copy-code','sm')}</div><pre>${esc(typeof v==='string'?v:JSON.stringify(v,null,2))}</pre></div>`
  const retry=tool?button('もう一度実行','rotate-cw','invoke-tool','',`data-tool="${attr(tool.id)}" data-arguments="${attr(JSON.stringify(current.arguments))}"`):''
  const modalBody=`<div class="job" data-job="${attr(id)}" data-offset="${offset}">
    <div class="plan-title"><h3>${esc(current.label)}</h3>${status(current.status)}</div>
    <p class="subtle">${stamp(current.started,true)}　・　${esc(origins[current.origin])}</p>
    <div class="job-progress"><div><span>${esc(summary(current))}</span><strong>${processed} / ${current.total} 件</strong></div>
      <progress value="${processed}" max="${current.total||1}"></progress></div>
    ${current.message?notice(current.message,'danger'):''}
    ${current.tool_id?`<p class="subtle">${esc(current.tool_id)}${current.schedule_id?' ・ スケジュールによる実行':''}</p>
      ${current.status==='success'&&current.request&&Object.keys(current.request).length===0?details('実行結果',current.result):''}
      <details class="tool-params"><summary>実行時の引数</summary>${details('引数',current.arguments)}</details>`:''}
    ${!done?notice(current.stop?'処理を中止しています。':'この画面を閉じても処理は続きます。'):''}
    ${done&&current.failed&&current.failed<processed?
      button(failures?'すべて表示':'失敗のみ表示','list-filter','filter-result','sm'):''}
    <div class="result-list">${runItems(current)}</div>
    ${more||offset?`<div class="pager">${button('前へ','chevron-left','run-prev','sm',offset?'':'disabled')}
     ${offset+1}〜${offset+current.items.length} 件 ${button('次へ','chevron-right','run-next','sm',more?'':'disabled')}</div>`:''}</div>`
  const footer=done ? (current.tool_id?retry:current.origin==='watch'?'':button('もう一度実行','rotate-cw','rerun')) + button('閉じる','','close','primary') :
    button('中止する','square','stop-job','danger-btn',current.stop?'disabled':'') + cancel('閉じる')
  modal(title,modalBody,footer,'wide')
  actions['stop-job']=async()=>{
    await api('runs/'+id+'/cancel','POST',{})
    toast('中止を受け付けました')
    await showRun(id,offset)
  }
  actions['retry-source']=el=>{
    const item=current.items[Number(el.dataset.index)]
    const selection=item.rule_id?{rule_id:item.rule_id}:{script_id:item.script_id}
    return preview({...selection,files:[item.source]})
  }
  actions['filter-result']=()=>showRun(id,0,false,!failures)
  actions['run-next']=()=>showRun(id,offset+50,false,failures)
  actions['run-prev']=()=>showRun(id,Math.max(0,offset-50),false,failures)
  actions.rerun=()=>preview({...current.request,force:false})
  const job=$('.job')
  if (!done) {
    const update=async()=>{
      if(!job.isConnected||!$('#modal').open) return
      const latest=await api(`runs/${id}?limit=50&offset=${offset}&failures_only=${failures}`)
      if(!job.isConnected||!$('#modal').open) return
      const pos=$('.modal-body').scrollTop
      if(latest.status!=='running'||latest.item_count!==current.item_count||latest.stop!==current.stop||
         latest.success+latest.failed+latest.skipped!==processed) {
        await showRun(id,offset,false,failures,job)
        $('.modal-body').scrollTop=pos
      } else setTimeout(()=>update().catch(e=>toast(e.message,'error')),700)
    }
    setTimeout(()=>update().catch(e=>toast(e.message,'error')),600)
  } else if(submitted || state.data.history[0]?.status==='running') {
    await state.reload()
  }
}
actions.run=()=>preview()
actions['run-rule']=el=>preview({rule_id:el.dataset.id})
actions['run-script']=el=>preview({script_id:el.dataset.id})
actions['show-run']=el=>showRun(el.dataset.id)

