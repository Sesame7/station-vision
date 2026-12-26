const byId = (id) => document.getElementById(id)
const labels = {
  STEM_NOT_FOUND_NG: '未找到定位杆',
  JUNCTION_LINE_NOT_FOUND_NG: '未找到交界线',
  JUNCTION_LINE_HEIGHT_NG: '交界线高度异常',
  COLOR_BAND_NOT_FOUND_NG: '色带缺失或宽度异常',
  COLOR_BAND_ALIGNMENT_NG: '色带偏移',
  TIMEOUT: '检测超时',
  CAMERA_ERROR: '相机异常',
  QUEUE_OVERFLOW: '检测队列已满',
  ERROR: '检测错误，请检查图像和配方',
}

export function issueName(issue) {
  if (issue.code === 'COLOR_BAND_NOT_FOUND_NG' && issue.band_width_px != null) {
    return issue.band_width_px ? '色带宽度异常' : '未找到色带'
  }
  return labels[issue.code] || issue.code
}
export const padded = (r) => String(r.trigger_seq).padStart(5, '0')
export const position = (slot) => '第 ' + (slot.row + 1) + ' 行 ' + (slot.col + 1) + ' 列'
export const resultClass = (result) => (result === 'OK' ? 'ok' : result === 'NG' ? 'ng' : 'err')
export function reason(record) {
  if (record.result === 'OK') return '本次检测合格'
  return issueName(record.tray?.issues[0] || { code: record.result_code || record.result })
}

export function localTime(ms) {
  if (!Number.isFinite(ms)) return { date: '', time: '—' }
  const time = new Date(ms)
  const pad = (n, k = 2) => String(n).padStart(k, '0')
  return {
    date: [time.getFullYear(), pad(time.getMonth() + 1), pad(time.getDate())].join('-'),
    time:
      [time.getHours(), time.getMinutes(), time.getSeconds()].map((n) => pad(n)).join(':') +
      '.' +
      pad(time.getMilliseconds(), 3),
  }
}

function pictureViewer() {
  const svg = byId('reviewCanvas'),
    img = byId('reviewImage'),
    box = byId('focusBox')
  const note = byId('reviewEmpty')
  const tools = svg.parentElement.querySelector('.magnify')
  let width, height, zoom, cx, cy, pointer, objectUrl, controller
  const clamp = (n, min, max) => Math.max(min, Math.min(n, max))
  function draw() {
    const w = width / zoom,
      h = height / zoom
    cx = clamp(cx, w / 2, width - w / 2)
    cy = clamp(cy, h / 2, height - h / 2)
    svg.setAttribute('viewBox', [cx - w / 2, cy - h / 2, w, h].join(' '))
    byId('actual').textContent = zoom === 1 ? '适应窗口' : Math.round(zoom * 100) + '% · 复位'
    byId('smaller').disabled = zoom <= 1
    byId('larger').disabled = zoom >= 10
  }
  function reset() {
    zoom = 1
    cx = width / 2
    cy = height / 2
    box.setAttribute('visibility', 'hidden')
    draw()
  }
  function focus(roi) {
    if (!width || !roi) return
    const [x, y, w, h] = roi
    zoom = clamp(Math.min(0.55 / w, 0.84 / h), 1, 10)
    cx = (x + w / 2) * width
    cy = (y + h / 2) * height
    for (const [key, value] of Object.entries({
      x: x * width,
      y: y * height,
      width: w * width,
      height: h * height,
      visibility: 'visible',
    })) {
      box.setAttribute(key, value)
    }
    draw()
  }
  function resize(factor) {
    if (!width) return
    zoom = clamp(zoom * factor, 1, 10)
    draw()
  }
  byId('larger').onclick = () => resize(1.45)
  byId('smaller').onclick = () => resize(1 / 1.45)
  byId('actual').onclick = svg.ondblclick = reset
  svg.onwheel = (e) => {
    e.preventDefault()
    resize(e.deltaY < 0 ? 1.15 : 1 / 1.15)
  }
  svg.onpointerdown = (e) => {
    if (!e.isPrimary) return
    pointer = { x: e.clientX, y: e.clientY }
    svg.setPointerCapture(e.pointerId)
  }
  svg.onpointermove = (e) => {
    if (!pointer || !e.isPrimary) return
    const unit = svg.getScreenCTM().a
    cx -= (e.clientX - pointer.x) / unit
    cy -= (e.clientY - pointer.y) / unit
    pointer = { x: e.clientX, y: e.clientY }
    draw()
  }
  svg.onlostpointercapture = svg.onpointercancel = () => {
    pointer = null
  }
  function clear() {
    controller?.abort()
    img.removeAttribute('href')
    if (objectUrl) URL.revokeObjectURL(objectUrl)
    objectUrl = null
    width = height = 0
    svg.setAttribute('hidden', '')
    tools.hidden = true
    note.hidden = false
    pointer = null
  }
  async function load(key, buttons) {
    clear()
    if (!key) {
      note.textContent = '这条记录没有可复看的图像'
      return
    }
    controller = new AbortController()
    const signal = controller.signal
    note.textContent = '正在读取预览…'
    try {
      const response = await fetch('/preview/history/' + key, { signal, cache: 'no-store' })
      if (!response.ok) throw new Error('expired')
      const blob = await response.blob()
      if (signal.aborted) return
      objectUrl = URL.createObjectURL(blob)
      const image = new Image()
      image.src = objectUrl
      await image.decode()
      if (signal.aborted) return
      width = image.naturalWidth
      height = image.naturalHeight
      img.setAttribute('width', width)
      img.setAttribute('height', height)
      img.setAttribute('href', objectUrl)
      reset()
      svg.removeAttribute('hidden')
      for (const button of buttons) button.disabled = false
      note.hidden = true
      tools.hidden = false
    } catch {
      if (!signal.aborted) note.textContent = '预览已过期或无法读取，检测记录仍可查看'
    }
  }
  return { focus, load, clear }
}

export function historyPanel() {
  const modal = byId('review'),
    body = byId('records').tBodies[0]
  const filter = byId('onlyFaults'),
    open = byId('openReview')
  const viewer = pictureViewer()
  let records = [],
    previousKey = '',
    onlyFaults = false
  function selected(rec) {
    const issues = rec.tray?.issues || []
    const { date, time } = localTime(rec.triggered_at_ms)
    byId('reviewTitle').textContent = '记录复看 · #' + padded(rec)
    const verdict = byId('reviewVerdict')
    verdict.textContent = rec.result
    verdict.className = resultClass(rec.result)
    byId('reviewCount').textContent = issues.length ? issues.length + ' 处异常' : reason(rec)
    byId('reviewTime').textContent = date + '  ' + time + '  ·  ' + rec.duration_ms.toFixed(1) + ' ms'
    const list = byId('reviewIssues')
    list.replaceChildren()
    for (const issue of issues) {
      const btn = document.createElement('button')
      btn.disabled = true
      const heading = document.createElement('strong')
      heading.textContent = position(issue)
      const desc = document.createElement('span')
      const detail =
        issue.deviation_px != null
          ? ' · 偏差 ' + Number(issue.deviation_px.toFixed(2)) + ' px'
          : issue.band_width_px
            ? ' · 宽 ' + issue.band_width_px + ' px'
            : ''
      desc.textContent = issueName(issue) + detail
      btn.append(heading, desc)
      btn.onclick = () => {
        for (const item of list.children) item.classList.toggle('active', item === btn)
        viewer.focus(issue.roi)
      }
      list.append(btn)
    }
    modal.showModal()
    viewer.load(rec.preview_id, list.children)
  }
  byId('closeReview').onclick = () => modal.close()
  modal.onclose = viewer.clear
  open.onclick = () => {
    if (records[0]) selected(records[0])
  }
  function render() {
    body.replaceChildren()
    const rows = onlyFaults ? records.filter((r) => r.result !== 'OK') : records
    byId('historyEmpty').hidden = rows.length > 0
    byId('historyEmpty').textContent = onlyFaults ? '最近记录中没有 NG 或异常' : '等待首次检测'
    for (const rec of rows) {
      const row = body.insertRow()
      const button = document.createElement('button')
      button.className = 'review-link'
      button.textContent = padded(rec)
      button.setAttribute('aria-label', '复看 ' + padded(rec))
      row.insertCell().append(button)
      const { date, time } = localTime(rec.triggered_at_ms)
      const title = reason(rec)
      const flag = row.insertCell()
      flag.textContent = rec.result
      flag.className = resultClass(rec.result)
      const first = row.insertCell()
      first.textContent = rec.slot
        ? rec.slot.row + 1 + ' 行 ' + (rec.slot.col + 1) + ' 列'
        : rec.result === 'OK'
          ? '—'
          : title
      first.title = title
      const stamp = row.insertCell()
      stamp.textContent = time
      stamp.title = date
      row.insertCell().textContent = rec.duration_ms.toFixed(1)
      row.onclick = () => selected(rec)
    }
  }
  filter.onclick = () => {
    onlyFaults = !onlyFaults
    filter.setAttribute('aria-pressed', String(onlyFaults))
    render()
  }
  return function update(data, online) {
    const next = data[0]
    const key = data
      .map((r) => [r.trigger_seq, r.triggered_at_ms, r.preview_id, r.result].join('/'))
      .join(',')
    byId('liveHint').textContent = !online
      ? '工位连接中断'
      : next
        ? '实时 · #' + padded(next) + ' ' + next.result
        : '等待下一次触发'
    open.disabled = !next
    if (key === previousKey && records.length) return
    records = data
    previousKey = key
    render()
  }
}
