import { historyPanel, localTime, padded, position, reason, resultClass } from './review.js'
import { samplePanel } from './samples.js'
const updateHistory = historyPanel()
const updateSamples = samplePanel()
const REFRESH_MS = 1000
const HEARTBEAT_STALE_POLLS = 3

const STATUS_TIMEOUT_MS = 1200
const TRIGGER_TIMEOUT_MS = 1500
const RECIPE_SWITCH_TIMEOUT_MS = 12000
const BATCH_SWITCH_TIMEOUT_MS = 3000

const els = {
  reason: document.getElementById('reason'),
  mode: document.getElementById('mode'),
  latest: document.getElementById('latest'),
  img: document.getElementById('img'),
  clockTime: document.getElementById('clockTime'),
  statusTime: document.getElementById('statusTime'),
  onlineBox: document.getElementById('onlineBox'),
  onlineText: document.getElementById('onlineText'),
  triggerBtn: document.getElementById('triggerBtn'),
  triggerMessage: document.getElementById('triggerMessage'),
  batchPanel: document.getElementById('batchPanel'),
  batchCurrent: document.getElementById('batchCurrent'),
  batchInput: document.getElementById('batchInput'),
  batchSetBtn: document.getElementById('batchSetBtn'),
  batchMsg: document.getElementById('batchMsg'),
  recipeWrap: document.querySelector('.recipe-wrap'),
  recipeToggle: document.getElementById('recipeToggle'),
  recipeMenu: document.getElementById('recipeMenu'),
  statTotal: document.getElementById('statTotal'),
  statOk: document.getElementById('statOk'),
  statNg: document.getElementById('statNg'),
  statErr: document.getElementById('statErr'),
  statPass: document.getElementById('statPass'),
}

let refreshInFlight = false

let recipeSwitchInFlight = false
let recipeMenuOpen = false
let batchSwitchInFlight = false

async function fetchWithTimeout(url, options, timeoutMs) {
  const ctrl = new AbortController()
  const timer = setTimeout(function () {
    ctrl.abort()
  }, timeoutMs)
  try {
    return await fetch(url, { ...(options || {}), signal: ctrl.signal })
  } finally {
    clearTimeout(timer)
  }
}

async function readJsonSafe(response) {
  try {
    return await response.json()
  } catch (_e) {
    return {}
  }
}

async function postJson(path, payload, timeoutMs) {
  const response = await fetchWithTimeout(
    path,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    timeoutMs,
  )
  const data = await readJsonSafe(response)
  return { response: response, data: data }
}

async function doTrigger() {
  if (els.triggerBtn.disabled) return
  els.triggerBtn.disabled = true
  els.triggerMessage.hidden = true
  try {
    const response = await fetchWithTimeout('/trigger', { method: 'POST' }, TRIGGER_TIMEOUT_MS)
    if (!response.ok) {
      throw new Error(`trigger_http_${response.status}`)
    }
    const data = await readJsonSafe(response)
    if (data.accepted !== true) {
      els.triggerMessage.textContent = '本次触发未受理，请检查工位状态。'
      els.triggerMessage.hidden = false
    }
  } catch (e) {
    els.triggerMessage.textContent = '未收到触发确认，请先核对最近检测记录。'
    els.triggerMessage.hidden = false
    console.error(e)
  } finally {
    els.triggerBtn.disabled = false
  }
}

async function switchRecipe(slot) {
  const slotVal = Number(slot)
  if (!Number.isInteger(slotVal) || slotVal <= 0 || recipeSwitchInFlight) return
  recipeSwitchInFlight = true
  let switched = false
  els.triggerMessage.hidden = true
  closeRecipeMenu()
  els.recipeToggle.disabled = true
  try {
    const result = await postJson('/recipe/select', { slot: slotVal }, RECIPE_SWITCH_TIMEOUT_MS)
    if (!result.response.ok || !result.data.ok) {
      const msg = result.data.message || `recipe_http_${result.response.status}`
      throw new Error(msg)
    }
    switched = true
  } catch (e) {
    els.triggerMessage.textContent = '切换未确认，请核对当前配方。'
    els.triggerMessage.hidden = false
    console.error(e)
  } finally {
    if (switched) {
      lastImgId = null
    }
    recipeSwitchInFlight = false
    await refresh()
  }
}

function closeRecipeMenu() {
  recipeMenuOpen = false
  els.recipeMenu.hidden = true
  els.recipeToggle.setAttribute('aria-expanded', 'false')
}

function openRecipeMenu() {
  if (els.recipeToggle.disabled) return
  recipeMenuOpen = true
  els.recipeMenu.hidden = false
  els.recipeToggle.setAttribute('aria-expanded', 'true')
}

function toggleRecipeMenu() {
  if (recipeMenuOpen) {
    closeRecipeMenu()
  } else {
    openRecipeMenu()
  }
}

function renderBatch(batchState) {
  if (!batchState || typeof batchState !== 'object') {
    els.batchPanel.hidden = true
    els.batchMsg.hidden = true
    els.batchSetBtn.disabled = true
    return
  }
  els.batchPanel.hidden = false
  const current = String(batchState.current || '')
  els.batchCurrent.innerText = !current || current === '=@NO-BATCH_+' ? '未设批次' : current
  updateBatchSetButton()
}

function updateBatchSetButton() {
  const hasInput = String(els.batchInput.value || '').trim().length > 0
  els.batchSetBtn.disabled = batchSwitchInFlight || !hasInput
}

function showBatchMessage(message, isError) {
  const text = String(message || '').trim()
  if (!text) {
    els.batchMsg.hidden = true
    els.batchMsg.innerText = ''
    els.batchMsg.className = 'batch-msg'
    return
  }
  els.batchMsg.hidden = false
  els.batchMsg.className = isError ? 'batch-msg err' : 'batch-msg success'
  els.batchMsg.innerText = text
}

async function setBatch() {
  const name = String(els.batchInput.value || '').trim()
  if (!name || batchSwitchInFlight) {
    return
  }
  batchSwitchInFlight = true
  els.batchSetBtn.disabled = true
  showBatchMessage('', false)
  try {
    const result = await postJson('/batch/select', { name: name }, BATCH_SWITCH_TIMEOUT_MS)
    if (!result.response.ok || !result.data.ok) {
      const msg = result.data.message || `batch_http_${result.response.status}`
      throw new Error(msg)
    }
    els.batchInput.value = ''
    showBatchMessage('当前批次已更新', false)
  } catch (e) {
    console.error(e)
    showBatchMessage('请检查批次名称和工位连接', true)
  } finally {
    batchSwitchInFlight = false
    await refresh()
  }
}

function normalizeRecipeSlots(rawSlots) {
  return (Array.isArray(rawSlots) ? rawSlots : [])
    .map(function (item) {
      return {
        slot: Number((item || {}).slot || 0),
        name: String((item || {}).name || ''),
        valid: Boolean((item || {}).valid),
        error: String((item || {}).error || ''),
      }
    })
    .filter(function (item) {
      return Number.isInteger(item.slot) && item.slot > 0 && Boolean(item.name)
    })
}

function buildRecipeItem(item, currentSlot, switching) {
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.className = 'recipe-item'
  if (item.slot === currentSlot) {
    btn.classList.add('current')
  }
  if (!item.valid) {
    btn.classList.add('invalid')
  }
  btn.disabled = switching || !item.valid
  if (item.error) {
    btn.title = item.error
  }

  const nameEl = document.createElement('span')
  nameEl.innerText = item.name
  btn.appendChild(nameEl)

  if (item.slot === currentSlot) {
    const badge = document.createElement('span')
    badge.className = 'badge'
    badge.innerText = '当前'
    btn.appendChild(badge)
  } else if (!item.valid) {
    const badge = document.createElement('span')
    badge.className = 'badge'
    badge.innerText = '无效'
    btn.appendChild(badge)
  }

  btn.addEventListener('click', function (ev) {
    ev.stopPropagation()
    closeRecipeMenu()
    void switchRecipe(item.slot)
  })
  return btn
}

function renderRecipes(recipeState) {
  const state = recipeState || {}
  const slots = normalizeRecipeSlots(state.slots)
  const currentSlot = Number(state.current_slot || 0)
  const switching = Boolean(state.switching) || recipeSwitchInFlight
  const totalSlots = Number(state.total_slots || 0)
  const menu = els.recipeMenu
  const toggle = els.recipeToggle

  menu.innerHTML = ''
  if (!slots.length || totalSlots <= 0) {
    toggle.innerText = '无可用配方'
    toggle.disabled = true
    closeRecipeMenu()
    return
  }

  slots.forEach(function (item) {
    menu.appendChild(buildRecipeItem(item, currentSlot, switching))
  })

  const current = slots.find(function (item) {
    return item.slot === currentSlot
  })
  if (current) {
    toggle.innerText = current.name === 'replay.yaml' && totalSlots === 1 ? '演示托盘' : current.name
  } else {
    toggle.innerText = '--'
  }
  toggle.disabled = switching || totalSlots === 1
  if (switching) {
    closeRecipeMenu()
  }
}
let lastImgId = null
let lastHeartbeatSeq = null
let hasHeartbeatProgress = false
let staleHeartbeatPolls = HEARTBEAT_STALE_POLLS
const baseStats = { total: 0, ok: 0, ng: 0, error: 0, pass_rate: 0 }
function renderStats(stats) {
  const s = stats || baseStats
  els.statTotal.innerText = s.total
  els.statOk.innerText = s.ok
  els.statNg.innerText = s.ng
  els.statErr.innerText = s.error || 0
  els.statPass.innerText = (s.pass_rate * 100).toFixed(1) + '%'
}

function renderOnline(state) {
  if (state === 'ok') {
    els.onlineBox.className = 'online ok'
    els.onlineText.innerText = '工位在线'
    return
  }
  if (state === 'pending') {
    els.onlineBox.className = 'online'
    els.onlineText.innerText = '正在连接'
    return
  }
  els.onlineBox.className = 'online ng'
  els.onlineText.innerText = '工位离线'
}

function staleOnlineState() {
  return hasHeartbeatProgress && staleHeartbeatPolls < HEARTBEAT_STALE_POLLS ? 'ok' : 'ng'
}

function updateHeartbeatOnline(heartbeatSeq) {
  const hasSeq = typeof heartbeatSeq === 'number' && Number.isFinite(heartbeatSeq)
  if (!hasSeq) {
    staleHeartbeatPolls += 1
    renderOnline(staleOnlineState())
    return
  }
  if (lastHeartbeatSeq === null) {
    lastHeartbeatSeq = heartbeatSeq
    staleHeartbeatPolls = 0
    renderOnline('pending')
    return
  }
  if (heartbeatSeq > lastHeartbeatSeq) {
    lastHeartbeatSeq = heartbeatSeq
    hasHeartbeatProgress = true
    staleHeartbeatPolls = 0
    renderOnline('ok')
    return
  }
  if (heartbeatSeq < lastHeartbeatSeq) {
    lastHeartbeatSeq = heartbeatSeq
    hasHeartbeatProgress = false
    staleHeartbeatPolls = 0
    renderOnline('pending')
    return
  }
  staleHeartbeatPolls += 1
  renderOnline(staleOnlineState())
}
function tickClock() {
  els.clockTime.innerText = new Date().toLocaleTimeString([], { hour12: false })
}

function renderCurrent(record) {
  const issueCount = document.getElementById('issueCount')
  const placeholder = document.getElementById('placeholder')
  if (!record) {
    lastImgId = null
    els.img.removeAttribute('src')
    els.img.hidden = true
    els.latest.textContent = '等待触发'
    els.latest.className = ''
    els.reason.textContent = '暂无检测记录'
    placeholder.hidden = false
    placeholder.textContent = '暂无预览'
    issueCount.textContent = ''
    return
  }
  const cls = resultClass(record.result)
  const count = record.tray?.issues?.length
  issueCount.textContent = count
    ? '共 ' + count + ' 处异常'
    : record.tray?.slots
      ? record.tray.slots + ' 槽通过'
      : ''
  els.latest.textContent = record.result
  els.latest.className = cls
  els.reason.textContent = (record.slot ? position(record.slot) + ' · ' : '') + reason(record)
  els.statusTime.className = 'status-time ' + cls
  els.statusTime.textContent = '#' + padded(record) + ' · ' + localTime(record.triggered_at_ms).time
  const key = record.preview_id || [record.trigger_seq, record.triggered_at_ms].join('-')
  if (key === lastImgId) return
  lastImgId = key
  els.img.hidden = true
  placeholder.hidden = false
  placeholder.textContent = '读取预览…'
  els.img.onload = () => {
    if (lastImgId !== key) return
    placeholder.hidden = true
    els.img.hidden = false
  }
  els.img.onerror = () => {
    if (lastImgId === key) placeholder.textContent = '本次检测没有可用预览'
  }
  els.img.src = record.preview_id
    ? '/preview/history/' + key
    : '/preview/latest?seq=' + record.trigger_seq + '&ts=' + Date.now()
}

function applyStatusPayload(payload) {
  els.mode.textContent = payload.simulated ? '模拟相机' : '现场相机'
  els.triggerBtn.innerText = payload.simulated ? '触发下一张' : '手动触发'
  els.statusTime.innerText = '等待触发'
  els.statusTime.className = 'status-time'

  const records = Array.isArray(payload.records) ? payload.records : []
  renderStats(payload.stats)
  renderCurrent(records[0])
  updateHeartbeatOnline(payload.heartbeat_seq)
  updateHistory(records, !els.onlineBox.classList.contains('ng'))
  renderRecipes(payload.recipe)
  renderBatch(payload.archive_enabled ? payload.batch : null)
  updateSamples(payload.samples)
}

async function refresh() {
  if (refreshInFlight) return
  refreshInFlight = true
  try {
    const r = await fetchWithTimeout('/status', { cache: 'no-store' }, STATUS_TIMEOUT_MS)
    if (!r.ok) {
      throw new Error(`status_http_${r.status}`)
    }
    applyStatusPayload(await r.json())
  } catch (e) {
    console.error(e)
    els.statusTime.innerText = '状态读取失败'
    els.latest.className = 'err'
    els.latest.textContent = '连接异常'
    els.reason.textContent = '等待工位恢复'
    els.img.hidden = true
    document.getElementById('placeholder').hidden = false
    document.getElementById('placeholder').textContent = '等待工位恢复'
    document.getElementById('issueCount').textContent = ''
    updateHistory([], false)
    lastImgId = null
    els.statusTime.className = 'status-time'
    staleHeartbeatPolls += 1
    renderOnline(staleOnlineState())
    renderRecipes(null)
    renderBatch(null)
    updateSamples(null)
  } finally {
    refreshInFlight = false
  }
}
els.triggerBtn.addEventListener('click', function () {
  void doTrigger()
})
els.recipeToggle.addEventListener('click', function (ev) {
  ev.stopPropagation()
  toggleRecipeMenu()
})
els.batchInput.addEventListener('input', function () {
  showBatchMessage('', false)
  updateBatchSetButton()
})
els.batchInput.addEventListener('keydown', function (ev) {
  if (ev.key === 'Enter') {
    ev.preventDefault()
    void setBatch()
  }
})
els.batchSetBtn.addEventListener('click', function () {
  void setBatch()
})
document.addEventListener('click', function (ev) {
  if (!els.recipeWrap.contains(ev.target)) {
    closeRecipeMenu()
  }
})
document.addEventListener('keydown', function (ev) {
  if (ev.key === 'Escape') {
    closeRecipeMenu()
  }
})
window.addEventListener('blur', closeRecipeMenu)
setInterval(tickClock, REFRESH_MS)
setInterval(refresh, REFRESH_MS)
window.addEventListener('focus', function () {
  void refresh()
})
tickClock()
void refresh()
