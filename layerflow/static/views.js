import {state, esc, attr, icon, button, iconBtn, link, pill, toggle, title, notice, empty, status, summary,
  count, bytes, stats, ago, stamp, origins, scriptById, fileIcon, fmtBadge, option} from './ui.js'
import {locationsPanel} from './locations.js'
import {presetLibrary} from './folder-presets.js'
import {toolIcon,pinButton} from './workspace.js'

export const folderSettings=()=>button('フォルダ設定','folder-cog','go','','data-page="settings"')
export const mainActions = () => (state.data.locations.bronze_read_only||Object.keys(state.data.location_errors).length?
  folderSettings():button('ファイルを追加','upload','upload')) +
  button('一括実行','play','run','primary',state.data.history[0]?.status==='running'||Object.keys(state.data.location_errors).length?'disabled':'')

const relativeTime=value=>`<time datetime="${attr(value)}" title="${attr(stamp(value,true))}">${ago(value)}</time>`
function layer(key) {
  const d=state.data, bronze=key==='bronze', list=d[key]
  const offline=d.location_errors[key]
  const pending = d.bronze.filter(f=>f.status==='pending').length
  const summary = bronze ? pending ? `<span class="dot orange"></span>未変換 ${pending} 件` : '未変換なし'
    : list.length ? `最終変換　${relativeTime(list[0].updated)}` : '未実行'
  return `<button type="button" class="layer ${key}" ${offline?'data-action="go" data-page="settings"':`data-action="layer" data-layer="${key}"`}>
    <img src="/static/${key}.svg" alt="" class="illustration">
    <span class="layer-name">${bronze?'Bronze':'Silver'}<span class="layer-label">${bronze?'原本':'変換済み'}</span></span>
    <span class="layer-total"><strong>${offline?'—':count(list.length)}</strong> ${offline?'未接続':'ファイル'}</span>
    <span class="layer-info">${offline?'フォルダ設定を確認':`${bytes(stats(list))}<i></i><span>${summary}</span>`}</span>
    <span class="card-arrow">${icon('arrow-up-right',18)}</span>
  </button>`
}
function banner() {
  const d=state.data, run=d.history[0]
  const warnings = [...new Set([...(d.warnings||[]), ...d.plugin_errors, d.watcher?.error].filter(Boolean))]
  const invalid = d.platform_only?[]:d.rules.filter(r=>!r.usable)
  if (invalid.length) warnings.push(`スクリプトの再登録が必要なルールが ${invalid.length} 件あります。`)
  return (run?.status === 'running' ? `<button data-action="show-run" data-id="${attr(run.id)}" class="running-bar">
    ${icon('loader-circle',16,'rotating')}${esc(run.label)} を実行中 <span>${run.success+run.failed+run.skipped} / ${run.total} 件</span>
    ${icon('chevron-right',16)}</button>` : '') + (warnings.length ?
    `<div class="alerts">${warnings.slice(0,3).map(w=>notice(w,'warn','triangle-alert')).join('')}</div>` : '')
}

export function layerflowView() {
  const d = state.data
  return title('資料管理',mainActions(),'共有フォルダの原本を、ルールに沿って使いやすい形式に変換します。') + banner() +
   `<div class="flow">${layer('bronze')}<div class="flow-arrow">${icon('arrow-right',19)}</div>${layer('silver')}</div>
    ${!d.bronze.length&&!d.locations.bronze_read_only&&!d.location_errors.bronze ? `<div class="get-started" data-action="upload">
      <div class="badge-icon">${icon('folder-up',23)}</div><div><h3>原本を追加して始めましょう</h3>
      <p>ここに資料をドロップできます。${link('既存の共有フォルダを使う','go','data-page="settings"')}</p></div>
      ${button('追加する','plus','upload','sm')}</div>` : ''}
    ${!d.bronze.length&&d.locations.bronze_read_only&&!d.location_errors.bronze?notice('Bronze は読み取り専用です。原本を共有フォルダに置いてから、再読み込みしてください。','','lock'):''}
    <section class="card">
      <div class="card-head"><h2>変換ルール <span class="count">${d.rules.length}</span></h2>
        <div class="actions">${button('ルールを追加','plus','new-rule','sm')}
          ${link('すべて見る','go','data-page="rules"')}</div></div>
      ${rulesTable(d.rules.slice(0,5))}
    </section>
    <div class="lf-extras">
      <a class="card" href="#settings">${icon('folder-cog',22)}<span><b>フォルダ設定</b><small>保存先と自動変換の設定</small></span>${icon('chevron-right',16)}</a>
      <button class="card" data-action="search">${icon('file-search',22)}<span><b>資料を検索</b><small>原本名と Silver の本文を検索</small></span>${icon('chevron-right',16)}</button>
      <button class="card" data-action="layer-tools">${icon('boxes',22)}<span><b>LayerFlow のツール</b><small>変換・棚卸し・検索をジョブ化</small></span>${icon('chevron-right',16)}</button>
    </div>`
}
function formatRule(script, rule) {
  if (!script) return pill('未登録','red')
  const exts = rule.extensions.length ? rule.extensions : script.extensions
  const input = exts[0]?.slice(1).toUpperCase() || '—'
  const output = script.output === 'Markdown' ? 'MD' : script.output
  return `<div class="formats" title="${attr(exts.join(', ')+' → '+script.output)}">${fmtBadge(input + (exts.length>1?' +'+(exts.length-1):''))}
    ${icon('arrow-right',14)}${fmtBadge(output,'target')}</div>`
}
function lastExecution(item) {
  if (!item) return '<span class="subtle">未実行</span>'
  const good = ['success','skipped'].includes(item.status)
  const live = item.status==='running'
  return `<button class="last ${live?'purple':good?'ok':'bad'}" data-action="show-run" data-id="${attr(item.run_id)}"
    title="${attr(item.message || stamp(item.finished,true))}">${icon(live?'loader-circle':good?'circle-check':'circle-alert',16,live?'rotating':'')}
    ${live?'実行中':good?relativeTime(item.finished):'要確認'}</button>`
}
export function rulesTable(rules, full=false) {
  if (!rules.length) return empty('workflow','該当するルールはありません','条件を変えるか、新しいルールを追加してください。')
  return `<div class="table-wrap"><table class="rules-table ${full?'full':''}"><thead><tr>
    <th>ルール名</th><th class="col-folder">対象フォルダ</th><th>変換形式</th>
    ${full?'<th class="col-matches">対象</th>':''}<th class="col-last">最終実行</th><th class="toggle-col">有効</th><th class="right">操作</th>
    </tr></thead><tbody>${rules.map(rule=>{
      const script = scriptById(rule.script_id), data = `data-id="${attr(rule.id)}"`
      const ext = rule.extensions[0] || script?.extensions[0]
      const disabled = !rule.enabled || !rule.usable
      return `<tr class="${rule.enabled?'':'inactive'}">
        <td><button type="button" class="row-title" data-action="edit-rule" ${data}>${fileIcon(ext,32)}
          <span><strong>${esc(rule.name)}</strong>${full ? `<small>${esc(script?.name || rule.script_id)}</small>` : ''}</span>
          ${!rule.usable?icon('triangle-alert',16,'alert-ink'):''}</button></td>
        <td class="col-folder"><div class="folder-line" title="${attr('bronze/'+rule.folder)}">${icon('folder',16)}<span>${esc(rule.folder || 'すべてのフォルダ')}</span></div>
          ${full && (rule.pattern!=='*' || rule.exclude) ? `<small class="subtle">${esc(rule.pattern||'*')} ${rule.exclude?'（除外 '+esc(rule.exclude)+'）':''}</small>` : ''}</td>
        <td>${formatRule(script,rule)}</td>
        ${full?`<td class="col-matches">${rule.matches} 件</td>`:''}
        <td class="col-last">${lastExecution(rule.last)}</td>
        <td class="toggle-col">${toggle(rule.enabled && rule.usable,rule.name+' を有効にする','toggle-rule',data+(!rule.usable?' disabled':''))}</td>
        <td><div class="row-actions">${button('実行','play','run-rule','sm play',data+(disabled?' disabled title="ルールを有効にしてから実行してください"':''))}
          ${iconBtn('ellipsis','その他の操作','rule-menu',data)}</div></td>
      </tr>`
    }).join('')}</tbody></table></div>`
}

export function historyTable(runs, compact=false) {
  if (!runs.length) return empty('history','実行履歴はまだありません','ツールや変換ルールを実行すると、結果がここに表示されます。')
  return `<div class="table-wrap"><table class="history-table">
    <thead><tr><th>処理名</th><th>ステータス</th><th class="col-origin">実行方法</th><th>処理件数</th>
    ${compact?'':'<th class="col-time">所要時間</th>'}<th class="col-date">実行日時</th><th></th></tr></thead>
    <tbody>${runs.map(run=>{
      const elapsed = run.finished ? ((new Date(run.finished)-new Date(run.started))/1000).toFixed(1)+' 秒':'—'
      return `<tr class="clickable" data-action="show-run" data-id="${attr(run.id)}">
        <td><button type="button" class="row-title">${toolIcon(state.data.tools.find(t=>t.id===run.tool_id) || {kind:run.kind},true)}
          <strong>${esc(run.label)}</strong></button></td>
        <td>${status(run.status)}</td><td class="col-origin">${esc(origins[run.origin]||run.origin)}</td>
        <td title="${attr(summary(run))}">${run.success+run.skipped+run.failed} 件</td>
        ${compact?'':`<td class="col-time">${elapsed}</td>`}
        <td class="col-date" title="${stamp(run.started,true)}">${stamp(run.started)}</td>
        <td>${icon('chevron-right',16,'muted-icon')}</td>
      </tr>`
    }).join('')}</tbody></table></div>`
}

export function filterInput(id, hint, value) {
  return `<label class="input-search">${icon('search',17)}<input id="${id}" type="search" aria-label="${attr(hint)}" placeholder="${attr(hint)}" value="${attr(value)}"></label>`
}
export function filteredRules() {
  const rules = state.data.rules.filter(r=>{
    const matches = [r.name,r.folder,r.script_id,r.destination,scriptById(r.script_id)?.name].join(' ').toLowerCase().includes(state.ruleQuery.toLowerCase())
    return matches && (!state.ruleFilter || (state.ruleFilter==='enabled' ? r.enabled&&r.usable : !r.enabled||!r.usable))
  })
  return rulesTable(rules,true)
}
export function rulesView() {
  return title('変換ルール', button('一括実行','play','run') + button('ルールを追加','plus','new-rule','primary'),
    '原本のフォルダやファイル名に応じて、実行するスクリプトを指定します。') +
    banner() + `<section class="card"><div class="card-tools">${filterInput('rule-query','ルール名やフォルダで検索',state.ruleQuery)}
      <select id="rule-filter" aria-label="ルールの状態">${option('','すべての状態')}${option('enabled','有効',state.ruleFilter==='enabled')}${option('disabled','無効',state.ruleFilter==='disabled')}</select>
    </div><div id="rules-list">${filteredRules()}</div></section>`
}
export function historyList() {
  if(!state.history.length&&(state.historyFilter||state.historyOrigin||state.historyGroup))
    return empty('list-filter','該当する実行はありません','絞り込み条件を変えてお試しください。')
  return historyTable(state.history) + (state.historyMore ? `<div class="load-more">${button('さらに読み込む','chevron-down','history-more','sm')}</div>` : '')
}
function activity(){
  const days=state.data.activity.days
  const total=days.reduce((sum,day)=>sum+day.total,0)
  const failed=days.reduce((sum,day)=>sum+day.failed,0)
  const max=Math.max(...days.map(day=>day.total),1)
  const series=days.map(d=>{
    const label=d.date.slice(5).replace('-','/')
    const description=`${label}　${d.total} 件 ・ 成功 / 変更なし ${d.success} 件 ・ エラー ${d.failed} 件`
    const bar=(n,cls)=>`<i class="${cls}" style="height:${n/max*100}%"></i>`
    return `<span class="activity-day" title="${attr(description)}" aria-label="${attr(description)}">
      <b>${d.total||''}</b>
      <span>${bar(d.total-d.success-d.failed,'other')}${bar(d.failed,'bad')}${bar(d.success,'ok')}</span><small>${label}</small></span>`
  }).join('')
  return `<section class="card activity-panel"><div><h2>過去 14 日間</h2>
    <p><strong>${count(total)}</strong> 件の実行</p>
    <small>エラー ${count(failed)} 件 ・ 日本時間</small></div>
    <div class="activity-plot" role="img" aria-label="過去 14 日間の日別実行件数">${series}</div></section>`
}
export function historyView() {
  return title('実行履歴',button('再読み込み','refresh-cw','reload'),'ツールの実行結果、使用した引数、エラーの詳細を確認できます。') +
    activity()+`<section class="card"><div class="card-tools log-tools"><h2>実行ログ</h2><div class="actions">
      <select id="history-group" aria-label="ツールの種類">${[['','すべての種類'],['function','Python 関数'],['layerflow','LayerFlow']].map(([k,v])=>option(k,v,state.historyGroup===k)).join('')}</select>
      <select id="history-origin" aria-label="実行方法">${[['','すべての実行方法'],...Object.entries(origins)].map(([k,v])=>option(k,v,state.historyOrigin===k)).join('')}</select>
      <select id="history-filter" aria-label="ステータス">
      ${[['','すべての状態'],['success','成功'],['partial','一部失敗'],['failed','失敗'],['skipped','変更なし'],['cancelled','中止'],['interrupted','中断'],['running','実行中']]
        .map(([k,v])=>option(k,v,k===state.historyFilter)).join('')}</select></div></div>
      <div id="history-list">${historyList()}</div></section>`
}
export function filteredScripts() {
  const filter=state.scriptFilter
  const weight=t=>!t.builtin?-1:t.kind==='function'?0:t.kind==='layerflow'?1:2
  const tools=state.data.tools.filter(t=>[t.name,t.id,t.category,t.extensions?.join(','),t.description].join(' ').toLowerCase().includes(state.scriptQuery.toLowerCase()) &&
    (!filter || (filter==='custom'?!t.builtin:filter==='ai'?t.allow_ai:filter==='layerflow'?t.kind!=='function':filter===t.kind))).sort((a,b)=>weight(a)-weight(b))
  if (!tools.length) return empty('boxes','該当するツールはありません','検索条件を変えるか、Python 関数を登録してください。')
  return tools.map(t=>{
    const data=`data-id="${attr(t.id)}"`, tool=`data-tool="${attr(t.id)}"`
    const converter=t.kind==='converter', params=Object.keys(t.input_schema.properties)
    return `<article class="script">
      <div class="script-top">${toolIcon(t)}
        <div class="script-name"><h3>${esc(t.name)}</h3><code>${esc(t.id)}</code></div>
        ${t.registered?pinButton(t):pill('未登録','amber')}</div>
      <p>${esc(t.description||'説明がありません。')}</p>
      <div class="tool-support">${pill(!t.builtin?(t.registered?'登録済み':'カスタム'):t.kind==='function'?t.category:'LayerFlow',!t.builtin?'green':'gray')}${converter?`<span>${esc(t.extensions.slice(0,2).join(' / '))}${t.extensions.length>2?' ほか':''} ${icon('arrow-right',13)} ${esc(t.output)}</span>`:`<span>${icon('braces',14)} 引数 ${params.length}</span>`}
        ${t.allow_ai?`<span>${icon('bot',15)} AI</span>`:''}${t.schedulable?`<span>${icon('calendar-clock',14)} 定期実行</span>`:''}</div>
      <div class="script-foot">${link('詳細','script-detail',data)}
        <div class="actions">${t.registered ? (converter?button('ルール作成','plus','new-rule','sm',`data-script="${attr(t.id)}"`):button('ジョブ作成','plus','new-job','sm',tool))+
          button('実行','play','invoke-tool','sm play',tool) : button('登録する','plus','approve-script','primary sm',data)}</div>
      </div></article>`
  }).join('')
}
export function scriptsView() {
  const filters=[['','すべての種類'],['function','Python 関数'],['layerflow','LayerFlow'],['converter','ファイル変換'],['custom','カスタム'],['ai','AI 連携対応']]
  return title('ツール',button('再読み込み','refresh-cw','reload') + button('ツールを登録','plus','register','primary'),
    'ツールを選んで実行するか、よく使う入力をジョブとして保存できます。') + banner() +
    `<div class="card-tools bare">${filterInput('script-query','名前・ID・カテゴリで検索',state.scriptQuery)}
    <select id="script-filter" aria-label="種類">${filters.map(([v,k])=>option(v,k,state.scriptFilter===v)).join('')}</select></div>
    <div class="scripts-grid" id="scripts-list">${filteredScripts()}</div>`
}
export function settingsView() {
  const d=state.data
  return title('フォルダ設定',button('フォルダを登録','plus','new-preset','primary add-preset'),
    '入力と出力を個別に登録したり、セットにしてまとめて切り替えたりできます。')+
    `<div class="folder-settings">
      ${locationsPanel()}
      ${presetLibrary()}
      <section class="card setting watch-settings"><h2>${icon('radio',20)}フォルダ監視</h2>
        <div class="setting-line"><div><h3>自動変換</h3><p>起動中に追加・更新された原本を検出し、有効なルールを実行します。</p></div>
          ${toggle(d.settings.watch,'自動変換','watch')}</div>
        <div class="setting-line"><div><h3>スキャン間隔</h3><p>2 回続けてファイルのサイズと更新日時が同じ場合に実行します。</p></div>
          <div class="actions"><input type="number" id="interval" aria-label="スキャン間隔" min="3" max="3600" value="${d.settings.interval}"> 秒 ${button('保存','','interval','sm')}</div></div>
        <p class="subtle">前回の自動スキャン　${d.watcher.last_scan ? stamp(d.watcher.last_scan,true):'未実行'}</p>
        ${d.watcher.error?notice(d.watcher.error,'warn'):''}
      </section>
      </div>`
}
export function aiView() {
  const d = state.data
  return title('AI 連携','','MCP 対応の AI に公開するツールと操作を選び、接続設定をコピーします。') +
    `<div class="settings-wrap"><section class="card setting">
      <h2>${icon('plug',20)}MCP サーバーの接続設定</h2>
      ${d.cloud?notice('プレビューの資料はクラウド上にあります。手元の PC から使う場合は、ダウンロードしたアプリの「AI 連携」でその PC 用の設定をコピーしてください。','warn'):''}
        <p>このワークスペースを使う PC 上で、下の設定を AI クライアントの MCP 設定に追加し、クライアントを再起動してください。フォルダを変更すると、次のリクエストから新しい場所を参照します。</p>
      <div class="setting-line"><div><h3>ツールとジョブの参照を許可</h3>
        <p>AI 対応の Python ツールと、その引数・ジョブ・予定・実行結果を共有します。</p></div>
        ${toggle(true,'ツールとジョブの参照を許可','ai-tools')}</div>
      <div class="setting-line"><div><h3>LayerFlow の資料を共有</h3>
        <p>原本の一覧、変換ルール、Silver の本文、変換履歴も AI に公開します。共有範囲は接続中のワークスペースです。</p></div>
        ${toggle(false,'LayerFlow の資料を共有','ai-docs')}</div>
      <div class="setting-line"><div><h3>実行を許可</h3>
        <p>参照を許可したツールやジョブを実行できます。資料の共有が有効なら変換ルールも実行できます。</p></div>
        ${toggle(false,'実行を許可','ai-permission')}</div>
      <div class="setting-line"><div><h3>ジョブとスケジュールの管理を許可</h3>
        <p>参照と実行も有効になります。作成・変更・一時停止・削除が可能です。定期実行にはアプリかスケジューラーの起動が必要です。</p></div>
        ${toggle(false,'ジョブとスケジュールの管理を許可','ai-schedule')}</div>
      <div class="code-box"><div><span>mcp-config.json</span>${button('コピー','copy','copy-code','sm')}</div><pre id="config-code"></pre></div>
      <p>スイッチはコピーする設定に反映されます。既存の接続を変更するにはクライアントの設定を更新してください。登録済みの予定は「スケジュール」で管理します。</p>
      ${notice('外部 AI に送る資料の範囲は、社内の情報管理ルールと接続先のデータ利用条件を確認して決めてください。','','shield-check')}
    </section>
    <section class="card setting"><h2>${icon('bot',20)}AI に依頼できること</h2>
      <div class="prompt-list">${['利用できるツールを調べて、入力に必要な項目を教えて。','日付の計算ツールで今日から土日を除いて 5 日後の期日を教えて。','平日の日本時間 9 時に期日計算のジョブを実行する予定を登録して。次回の日時も確認して。']
       .map(s=>`<button type="button" data-action="copy-path" data-path="${attr(s)}">${esc(s)}${icon('copy',16)}</button>`).join('')}</div>
      <h3>利用できるツール</h3><div class="tag-list" id="ai-capabilities">${['list_runs','get_run'].map(s=>fmtBadge(s)).join('')}
        <span id="ai-doc-list" hidden>${['list_scripts','list_rules','list_files','search_silver','read_silver','preview_conversion'].map(s=>fmtBadge(s)).join(' ')}</span>
        <span id="allow-tool" hidden>${fmtBadge('run_conversion','target')}</span>
        <span id="ai-tools-list" hidden>${['list_tools','preview_tool','list_jobs','list_schedules','preview_schedule'].map(s=>fmtBadge(s)).join(' ')}</span>
        <span id="ai-tools-run" hidden>${['run_tool','run_job'].map(s=>fmtBadge(s,'target')).join(' ')}</span>
        <span id="ai-schedules-list" hidden>${['create_job','update_job','delete_job','create_schedule','update_schedule','pause_schedule','resume_schedule','delete_schedule'].map(s=>fmtBadge(s,'target')).join(' ')}</span></div>
    </section></div>`
}

