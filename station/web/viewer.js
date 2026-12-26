const id = (name) => document.getElementById(name)
const svg = id('canvas')
const photo = id('photo')
const regions = id('regions')
const handles = id('anchors')
const ns = svg.namespaceURI

function shape(parent, type, attrs) {
  const element = document.createElementNS(ns, type)
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, String(value))
  parent.append(element)
  return element
}

export function viewer(getRecipe, dragged) {
  let data, active, pointer, previousSize, originalUrl
  let keepSource = false
  let scale = 1,
    x = 0,
    y = 0,
    stale = true
  const clamp = (val, low, high) => Math.min(high, Math.max(low, val))
  const coords = (event) =>
    new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse())

  function view() {
    if (!data) return
    const w = data.width / scale,
      h = data.height / scale
    x = scale < 1 ? (data.width - w) / 2 : clamp(x, 0, data.width - w)
    y = scale < 1 ? (data.height - h) / 2 : clamp(y, 0, data.height - h)
    svg.setAttribute('viewBox', [x - w * 0.04, y - h * 0.04, w * 1.08, h * 1.08].join(' '))
    draw()
  }

  function draw() {
    regions.replaceChildren()
    handles.replaceChildren()
    if (!data) return
    const ratio = (svg.getScreenCTM()?.a || 1) * window.devicePixelRatio
    id('scale').textContent = Math.round(100 * ratio) + '%'
    photo.classList.toggle('pixelated', ratio >= 2)
    if (!data.overlay) return
    const recipe = getRecipe()
    const { left_anchors: left, right_anchors: right } = recipe.slot_layout
    for (const roi of data.slots) {
      const hot = active && active.row === roi.row && active.col === roi.col
      if (!stale && (hot || id('grid').checked || recipe.debug_overlay.slot_layout)) {
        shape(regions, 'rect', { x: roi.x, y: roi.y, width: roi.w, height: roi.h, class: hot ? 'hot' : '' })
      }
    }
    if (!id('handles').checked) return
    const radius = 7 / (svg.getScreenCTM()?.a || 1)
    for (const [side, list] of [
      ['left', left],
      ['right', right],
    ]) {
      list.forEach((a, row) => {
        shape(handles, 'circle', {
          cx: a.x,
          cy: a.y,
          r: radius,
          'data-row': row,
          'data-side': side,
          'vector-effect': 'non-scaling-stroke',
        })
        const r = radius * 0.58
        shape(handles, 'path', {
          d: 'M' + (a.x - r) + ' ' + a.y + 'h' + 2 * r + 'M' + a.x + ' ' + (a.y - r) + 'v' + 2 * r,
          'vector-effect': 'non-scaling-stroke',
        })
      })
    }
  }
  function show(overlay) {
    id('source').setAttribute('aria-pressed', !overlay)
    id('overlay').setAttribute('aria-pressed', overlay)
    if (data) photo.setAttribute('href', overlay ? data.overlay : originalUrl || data.source)
  }
  // Show the selected file at native resolution. The station preview is a JPEG.
  function openOriginal(file) {
    if (originalUrl) URL.revokeObjectURL(originalUrl)
    originalUrl = file && /\.(png|jpe?g|bmp)$/i.test(file.name) ? URL.createObjectURL(file) : null
  }
  async function previewFile(file) {
    openOriginal(file)
    if (!originalUrl) return false
    const img = new Image()
    img.src = originalUrl
    try {
      await img.decode()
    } catch {
      openOriginal(null)
      return false
    }
    display({ width: img.naturalWidth, height: img.naturalHeight, source: originalUrl })
    return true
  }
  photo.onerror = () => {
    if (originalUrl && data?.overlay && photo.getAttribute('href') === originalUrl) {
      openOriginal(null)
      show(false)
    }
  }
  function zoom(factor, center) {
    if (!data) return
    const cx = center?.x ?? x + data.width / scale / 2
    const cy = center?.y ?? y + data.height / scale / 2
    const next = clamp(scale * factor, Math.min(1, scale), 64)
    x = cx - ((cx - x) * scale) / next
    y = cy - ((cy - y) * scale) / next
    scale = next
    view()
  }
  function fit() {
    scale = 1
    x = 0
    y = 0
    view()
  }
  function invalidate(clear = false, keepView = false) {
    if (clear) keepSource = keepView && !stale && id('source').getAttribute('aria-pressed') === 'true'
    stale = true
    active = null
    id('overlay').disabled = true
    if (clear) {
      previousSize = keepView && data ? [data.width, data.height] : null
      data = null
      openOriginal(null)
      photo.removeAttribute('href')
      id('size').textContent = '—'
      id('empty').hidden = false
      if (!keepView) fit()
    }
    show(false)
    draw()
  }
  function display(result, file) {
    if (result.overlay) openOriginal(file)
    const previous = data ? [data.width, data.height] : previousSize
    if (!previous || result.width !== previous[0] || result.height !== previous[1]) fit()
    previousSize = null
    data = result
    stale = !result.overlay
    active = null
    id('empty').hidden = true
    id('size').textContent = data.width + ' × ' + data.height + ' px'
    id('overlay').disabled = stale
    photo.setAttribute('width', data.width)
    photo.setAttribute('height', data.height)
    show(!stale && !keepSource)
    keepSource = false
    view()
  }
  function locate(failure) {
    active = failure
    const slot = data.slots.find((s) => s.row === failure.row && s.col === failure.col)
    if (!slot) return
    scale = clamp(Math.min((0.55 * data.width) / slot.w, (0.84 * data.height) / slot.h), 1, 8)
    x = slot.x + slot.w / 2 - data.width / scale / 2
    y = slot.y + slot.h / 2 - data.height / scale / 2
    view()
  }

  id('source').onclick = () => show(false)
  id('overlay').onclick = () => show(true)
  id('grid').onchange = id('handles').onchange = draw
  id('minus').onclick = () => zoom(1 / 1.35)
  id('plus').onclick = () => zoom(1.35)
  id('scale').onclick = () => {
    if (!data) return
    const ratio = (svg.getScreenCTM()?.a || 1) * window.devicePixelRatio
    const before = scale
    scale = clamp(scale / ratio, 0.01, 64)
    x += ((1 / before - 1 / scale) * data.width) / 2
    y += ((1 / before - 1 / scale) * data.height) / 2
    view()
  }
  id('fitView').onclick = fit
  svg.ondblclick = fit
  svg.addEventListener(
    'wheel',
    (e) => {
      if (!data) return
      e.preventDefault()
      zoom(e.deltaY < 0 ? 1.2 : 1 / 1.2, coords(e))
    },
    { passive: false },
  )
  svg.onpointerdown = (e) => {
    if (!data || e.button !== 0 || !e.isPrimary) return
    const { row, side } = e.target.dataset
    const anchor = side && getRecipe().slot_layout[side + '_anchors'][row]
    pointer = { row: Number(row), side, start: coords(e), origin: anchor && { ...anchor } }
    svg.setPointerCapture(e.pointerId)
  }
  svg.onpointermove = (e) => {
    if (!pointer || !data || !e.isPrimary) return
    const pt = coords(e)
    const { row, side, start, origin } = pointer
    if (!side) {
      x += start.x - pt.x
      y += start.y - pt.y
      view()
      return
    }
    const l = getRecipe().slot_layout
    const lx = l.left_anchors[row],
      rx = l.right_anchors[row]
    const maxX = data.width - l.slot_roi.width_px
    const maxY = data.height - l.slot_roi.height_px
    if (!lx || !rx || maxX < 0 || maxY < 0 || document.querySelector('#fields input:invalid')) return
    const gap = l.slots_per_row[row] - 1
    const left = side === 'left'
    const min = left ? 0 : lx.x + gap
    const max = left ? Math.min(rx.x - gap, maxX) : maxX
    if (min > max) return
    const newX = clamp(Math.round(origin.x + pt.x - start.x), min, max)
    const newY = clamp(Math.round(origin.y + pt.y - start.y), 0, maxY)
    const anchor = left ? lx : rx
    if (anchor.x === newX && anchor.y === newY) return
    anchor.x = newX
    lx.y = rx.y = newY
    dragged()
  }
  svg.onpointerup = (e) => {
    if (pointer?.side) svg.onpointermove(e)
    pointer = null
  }
  svg.onlostpointercapture = svg.onpointercancel = () => {
    pointer = null
  }
  new ResizeObserver(draw).observe(svg)
  return { display, locate, invalidate, fit, previewFile }
}
