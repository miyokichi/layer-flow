export const $ = (s, root = document) => root.querySelector(s)
export const $$ = (s, root = document) => [...root.querySelectorAll(s)]
export const esc = v => String(v ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]))
export const attr = esc
export const state = {data:null, page:'dashboard', history:[], historyMore:false,
  historyFilter:'', historyOrigin:'',historyGroup:'',files:{layer:'bronze', term:'', folder:'', status:'', order:'recent', page:0, selection:new Set()},
  scriptQuery:'', scriptFilter:'', ruleQuery:'', ruleFilter:''}
export const actions = {}
export const pages = {
  dashboard:['layout-dashboard','ホーム'],
  layerflow:['layers-3','概要'],
  preferences:['settings','設定'],
  files:['folder-closed','ファイル一覧'],
  rules:['workflow','変換ルール'],
  scripts:['boxes','ツール'],
  jobs:['briefcase-business','ジョブ'],
  schedules:['calendar-clock','スケジュール'],
  history:['history','実行履歴'],
  ai:['bot','AI 連携'],
  settings:['folder-cog','フォルダ設定'],
}
export const documentPages=['layerflow','files','rules','settings']
export const inLayerFlow=()=>documentPages.includes(state.page)
export const icon = (name, size = 18, cls = '') =>
  `<svg width="${size}" height="${size}" class="ico ${cls}" aria-hidden="true"><use href="/static/icons.svg#${name}"/></svg>`
export const button = (label, ico, action, cls='', data='') =>
  `<button type="button" class="btn ${cls}" data-action="${action}" ${data}>${ico ? icon(ico, cls.includes('sm') ? 15 : 17) : ''}${esc(label)}</button>`
export const iconBtn = (ico, desc, action, data='', cls='') =>
  `<button type="button" class="icon-btn ${cls}" title="${attr(desc)}" aria-label="${attr(desc)}" data-action="${action}" ${data}>${icon(ico)}</button>`
export const toggle = (on, label, action, data='') =>
  `<button type="button" class="switch" role="switch" aria-checked="${Boolean(on)}" aria-label="${attr(label)}" data-action="${action}" ${data}><span></span></button>`
export const link = (label, action, data='', ico='chevron-right') =>
  `<button type="button" class="link" data-action="${action}" ${data}>${esc(label)}${ico ? icon(ico,16) : ''}</button>`
export const pill = (label, cls='') => `<span class="pill ${cls}">${esc(label)}</span>`
export const scriptById = id => state.data.scripts.find(s=>s.id === id)
export const ruleById = id => state.data.rules.find(r=>r.id === id)
export const title = (heading, buttons='', description='') =>
  `<div class="heading"><div><h1>${esc(heading)}</h1>${description ? `<p>${esc(description)}</p>` : ''}</div><div class="actions">${buttons}</div></div>`
export const empty = (ico, label, sub='', actions='') =>
  `<div class="empty"><span class="empty-icon">${icon(ico,24)}</span><strong>${esc(label)}</strong>${sub ? `<p>${esc(sub)}</p>` : ''}${actions}</div>`
export const notice = (message, kind='', ico='info') =>
  `<div class="notice ${kind}">${icon(ico,17)}<span>${esc(message)}</span></div>`
export const extension = path => path.includes('.') ? path.split('.').at(-1).toLowerCase() : ''
export const basename = path => path.split('/').at(-1)
export const dirname = path => path.split('/').slice(0,-1).join('/')
export const typeNames = {
  pptx:['PowerPoint','P','ppt'], ppt:['PowerPoint','P','ppt'], pptm:['PowerPoint','P','ppt'],
  xls:['Excel','X','xls'], xlsx:['Excel','X','xls'], xlsm:['Excel','X','xls'],
  docx:['Word','W','doc'], doc:['Word','W','doc'], pdf:['PDF','PDF','pdf'],
  csv:['CSV','CSV','xls'], tsv:['TSV','TSV','xls'], txt:['テキスト','TXT','txt'],
  md:['Markdown','MD','md'], py:['Python','PY','py'], json:['JSON','{}','md']
}
export function fileIcon(ext, size=32) {
  const [label,letter,type] = typeNames[ext?.replace(/^\./, '')] || ['ファイル','','generic']
  const single = letter.length === 1
  return `<svg viewBox="0 0 36 38" width="${size}" height="${Math.round(size*38/36)}" aria-hidden="true" class="file-ico ${type}">
    <title>${label}</title>
    <path d="M10 1.5H23L33 11.5V33a3 3 0 0 1-3 3H10a3 3 0 0 1-3-3V5a3.5 3.5 0 0 1 3-3.5" fill="currentColor" opacity=".19"/>
    <path d="M23 1.5V9a2.5 2.5 0 0 0 2.5 2.5H33" fill="currentColor" opacity=".55"/>
    <path d="M12 17h16m-16 5h16m-16 5h10" stroke="currentColor" opacity=".55" stroke-width="1.8" stroke-linecap="round"/>
    ${letter ? `<rect x="1" y="${single?13:17}" width="${single?21:27}" height="${single?21:16}" rx="3.2" fill="currentColor"/>
    <text x="${single?11.5:14.6}" y="${single?28.5:28.3}" text-anchor="middle" fill="#fff" font-family="Arial,sans-serif" font-size="${single?15:9}" font-weight="700">${letter}</text>` : ''}
  </svg>`
}
export function bytes(size) {
  const unit = size >= 1073741824 ? 3 : size >= 1048576 ? 2 : size >= 1024 ? 1 : 0
  return (size / (1024 ** unit)).toLocaleString('ja-JP',{maximumFractionDigits:1}) + ' ' + ['B','KB','MB','GB'][unit]
}
export const time = value => value ? new Date(value).toLocaleTimeString('ja-JP',{hour:'2-digit',minute:'2-digit',hour12:false}) : '—'
export function stamp(value, includeYear=false) {
  if (!value) return '—'
  const d = new Date(value)
  const p = n => String(n).padStart(2,'0')
  return `${includeYear ? d.getFullYear()+'/' : ''}${p(d.getMonth()+1)}/${p(d.getDate())} ${time(value)}`
}
export function ago(value) {
  if (!value) return '未実行'
  const elapsed = Math.max(0, (Date.now() - new Date(value))/1000)
  if (elapsed < 60) return 'たった今'
  if (elapsed < 3600) return Math.floor(elapsed / 60) + ' 分前'
  if (elapsed < 86400) return Math.floor(elapsed / 3600) + ' 時間前'
  if (elapsed < 7 * 86400) return Math.floor(elapsed / 86400) + ' 日前'
  return stamp(value)
}
export const origins = {gui:'手動',watch:'自動',schedule:'定期実行',mcp:'MCP',cli:'CLI',demo:'サンプル'}
export const statuses = {
  success:['成功','green','circle-check'],failed:['失敗','red','circle-x'],running:['実行中','purple','loader-circle'],
  partial:['一部失敗','amber','circle-alert'],skipped:['変更なし','gray','circle-minus'],cancelled:['中止','gray','square'],
  interrupted:['中断','red','circle-alert'],pending:['未変換','amber','clock-3'],done:['変換済み','green','circle-check'],
  excluded:['対象外','gray','circle-minus'],current:['最新','green','circle-check'],orphan:['原本なし','gray','circle-alert'],
  stale:['更新あり','amber','clock-3'],old_script:['要確認','amber','circle-alert'],edited:['編集あり','amber','pencil'],
}
export function status(value) {
  const [label, color, ico] = statuses[value] || [value,'gray','circle']
  return `<span class="status ${color}">${icon(ico,14,value==='running'?'rotating':'')}${esc(label)}</span>`
}
export const option = (value, label, selected=false) =>
  `<option value="${attr(value)}" ${selected?'selected':''}>${esc(label)}</option>`
export const folderOptions = chosen => `<option value="">Bronze 直下</option>` +
  state.data.folders.map(folder=>option(folder,folder,chosen===folder)).join('')
export const getRuleSpec = rule => Object.fromEntries(
  ['name','script_id','folder','recursive','pattern','exclude','extensions','destination','enabled'].map(k=>[k,rule[k]]))
export const summary = run => [run.success && `成功 ${run.success}`, run.skipped && `変更なし ${run.skipped}`,
  run.failed && `失敗 ${run.failed}`].filter(Boolean).join(' ・ ') || `${run.total} 件`

export async function api(url, method='GET', body) {
  const options = {method, headers:{'X-LayerFlow':'1'}}
  if(state.data?.locations?.revision && !url.startsWith('snapshot')){
    options.headers['X-LayerFlow-Revision']=state.data.locations.revision
  }
  if (body instanceof FormData) options.body = body
  else if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }
  let res
  try { res = await fetch('/api/'+url,options) }
  catch { throw new Error('サーバーに接続できません。起動状態をご確認ください。') }
  if (!res.ok) {
    const msg = await res.json().catch(()=>null)
    throw new Error(msg?.detail || `処理できませんでした（${res.status}）`)
  }
  return url.startsWith('download?') ? res.blob() : res.json()
}
export function toast(message, kind='') {
  const item = document.createElement('div')
  item.className = 'toast ' + kind
  item.innerHTML = icon(kind==='error'?'circle-alert':'circle-check',18) + `<span>${esc(message)}</span>`
  $('#toasts').append(item)
  setTimeout(()=>item.remove(),kind ? 6500 : 3400)
}
export function error(exc) {
  const feedback = $('#modal[open] .feedback')
  const message = exc?.message || String(exc)
  if (feedback) {
    feedback.innerHTML = notice(message,'danger','triangle-alert')
    feedback.scrollIntoView({block:'nearest'})
  } else toast(message,'error')
}
export function modal(heading, body, footer='', cls='') {
  const dialog = $('#modal')
  $('#menu').hidden = true
  dialog.className = cls
  dialog.innerHTML = `<header class="modal-head"><h2 id="dialog-title">${esc(heading)}</h2>${iconBtn('x','閉じる','close')}</header>
    <div class="modal-body">${body}<div class="feedback" role="alert"></div></div>${footer ? `<footer class="modal-footer">${footer}</footer>` : ''}`
  if (!dialog.open) dialog.showModal()
  $('.modal-body',dialog).scrollTop = 0
  const focus = $('[autofocus]',dialog)
  if (focus) focus.focus()
  else $('.modal-head .icon-btn',dialog)?.focus({preventScroll:true})
}
export const close = () => $('#modal').close()
export const cancel = (text='キャンセル') => button(text,'','close')
export function confirmBox(heading, message, label, task, destructive=false) {
  modal(heading, `<p class="body-text">${esc(message)}</p>`,
    cancel() + button(label,'','confirm',destructive?'danger-btn':'primary'), 'narrow')
  actions.confirm = task
}
export function menu(el, entries) {
  const panel = $('#menu')
  if (!panel.hidden && panel._trigger === el) {
    panel.hidden = true
    return
  }
  panel._trigger = el
  panel.innerHTML = entries.filter(Boolean).map(([name,ico,action,data,cls])=>
    `<button data-action="${action}" class="${cls||''}" ${data||''}>${icon(ico,16)}${esc(name)}</button>`).join('')
  panel.hidden = false
  const b = el.getBoundingClientRect()
  panel.style.left = Math.max(10,b.right-panel.offsetWidth)+'px'
  panel.style.top = (b.bottom+panel.offsetHeight>innerHeight-10 ? b.top-panel.offsetHeight-5 : b.bottom+5)+'px'
  $('button', panel)?.focus({preventScroll:true})
}
export function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}
export async function clipboard(value) {
  try {
    await navigator.clipboard.writeText(value)
  } catch {
    const el = document.createElement('textarea')
    el.value = value
    ;($('#modal[open]') || document.body).append(el)
    el.select()
    const ok = document.execCommand('copy')
    el.remove()
    if (!ok) throw new Error('コピーできません。文字列を選択してコピーしてください。')
  }
  toast('コピーしました')
}
export const nav = page => {
  close()
  document.body.classList.remove('menu-open')
  if (location.hash === '#'+page) state.navigate()
  else location.hash = page
}
export const fmtBadge = (ext, cls='') => `<span class="format ${cls}">${esc(ext)}</span>`
export const stats = list => list.reduce((total,f)=>total+f.size,0)
export const count = n => n.toLocaleString('ja-JP')
export const spin = `<div class="loading"><span class="spin"></span>読み込み中…</div>`

