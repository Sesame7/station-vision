const id = (key) => document.getElementById(key)
const { slots, width, height, limit } = frame
const columns = slots.filter((s) => s.row === 0).length
const failed = slots.findIndex((s) => s.row === frame.failures[0].row && s.col === frame.failures[0].col)
const locale = new URLSearchParams(location.search).get('lang') || navigator.language
let chinese = locale.toLowerCase().startsWith('zh')
let index = failed
let mode = 'overlay'

const t = (en, zh) => (chinese ? zh : en)
const px = (value) => (value == null ? '—' : Number(value.toFixed(2)) + ' px')
const place = (s) => t(`Row ${s.row + 1} · Col ${s.col + 1}`, `第 ${s.row + 1} 行 · 第 ${s.col + 1} 列`)
const label = (i) =>
  place(slots[i]) + ' · ' + px(slots[i].height_delta_px) + (i === failed ? ' · NG' : ' · OK')

function choice(parent, i) {
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.onclick = () => select(i)
  parent.append(btn)
  return btn
}

const targets = slots.map((s, i) => {
  const btn = choice(id('slots'), i)
  // Let users click the body of the part below the measured region, too.
  const hitHeight = Math.min(s.h * 2.7, height - s.y)
  Object.assign(btn.style, {
    left: (s.x / width) * 100 + '%',
    top: (s.y / height) * 100 + '%',
    width: (s.w / width) * 100 + '%',
    height: (hitHeight / height) * 100 + '%',
  })
  btn.style.setProperty('--box', `0 0 ${(1 - s.h / hitHeight) * 100}% 0`)
  return btn
})

function mark(button, i) {
  button.title = label(i)
  button.setAttribute('aria-label', button.title)
  button.setAttribute('aria-pressed', String(index === i))
  button.tabIndex = i === index ? 0 : -1
}

function profile(row) {
  const chart = id('chart')
  if (Number(chart.dataset.row) !== row) {
    chart.replaceChildren()
    chart.dataset.row = row
    slots.forEach((s, i) => {
      if (s.row !== row) return
      const point = choice(chart, i)
      point.style.setProperty('--y', ((40 + s.height_delta_px) / 60) * 100 + '%')
      point.classList.toggle('ng', i === failed)
    })
  }
  Array.from(chart.children).forEach((b, c) => mark(b, row * columns + c))
}

function magnify() {
  const area = id('detail')
  const { x, y, w, h } = slots[index]
  const ratio = area.clientWidth / area.clientHeight
  const span = Math.max(235, Math.min(530, 270 * ratio))
  const shift = (center, size, extent) =>
    (-Math.max(0, Math.min(center - size / 2, extent - size)) / extent) * 100
  const style = id('zoom').style
  style.width = (width / span) * 100 + '%'
  style.transform = `translate(${shift(x + w / 2, span, width)}%,${shift(y + h / 2, span / ratio, height)}%)`
}

function select(i) {
  index = i
  const s = slots[index]
  const ng = index === failed
  const delta = s.height_delta_px
  id('location').textContent = place(s)
  id('verdict').textContent = ng ? 'NG' : 'OK'
  document.querySelector('.detail').classList.toggle('reject', ng)
  id('delta').textContent = (delta > 0 ? '+' : '') + px(delta)
  id('width').textContent = px(s.band_width_px)
  id('offset').textContent = px(s.offset_px)
  id('contrast').textContent = s.contrast.toFixed(3)
  const direction = delta < 0 ? t('above', '高于') : t('below', '低于')
  const detail =
    delta === 0
      ? t('At the median.', '恰好位于同行中位数。')
      : t(
          `${px(Math.abs(delta))} ${direction} the median.`,
          `交界线${direction}同行中位数 ${px(Math.abs(delta))}。`,
        )
  const over = px(Math.abs(delta) - limit)
  id('reason').textContent =
    detail +
    t(' ', '') +
    (ng
      ? t(`${over} over the limit. Band checks skipped.`, `超出允许范围 ${over}，已跳过该槽的色带检查。`)
      : t('The height and both band checks passed.', '高度、色带宽度和偏移均在允许范围内。'))
  targets.forEach(mark)
  profile(s.row)
  magnify()
}

function show(name) {
  mode = name
  for (const key of ['source', 'overlay']) id(key).setAttribute('aria-pressed', String(key === mode))
  for (const img of ['preview', 'zoom']) id(img).src = frame.previews?.[mode] ?? mode + '.jpg'
  id('preview').alt =
    t('Three rows of 17 parts', '三行工件，每行 17 个') +
    (mode === 'overlay' ? t(' with detection marks', '，带检测标注') : '')
}

function language() {
  document.documentElement.lang = chinese ? 'zh-CN' : 'en'
  document.title = 'Station Vision · ' + t('Tray review', '托盘复查')
  document.querySelectorAll('[data-zh]').forEach((e) => {
    e.dataset.en ??= e.textContent
    e.textContent = t(e.dataset.en, e.dataset.zh)
  })
  id('language').textContent = t('中文', 'English')
  id('slots').setAttribute('aria-label', t('Tray slots', '托盘槽位'))
  id('chart').setAttribute('aria-label', t('Height by column in this row', '同行各列交界线高度差'))
  id('prev').setAttribute('aria-label', t('Previous slot', '上一槽'))
  id('next').setAttribute('aria-label', t('Next slot', '下一槽'))
  id('reproduce').href =
    'https://github.com/Sesame7/station-vision' + t('#reproduce', '/blob/main/README.zh-CN.md#复现判定')
  show(mode)
  select(index)
}
id('language').onclick = () => {
  chinese = !chinese
  language()
}
id('source').onclick = () => show('source')
id('overlay').onclick = () => show('overlay')
id('reset').onclick = () => select(failed)
id('next').onclick = () => select((index + 1) % slots.length)
id('prev').onclick = () => select((index + slots.length - 1) % slots.length)
document.addEventListener('keydown', (event) => {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const step = { ArrowRight: 1, ArrowLeft: -1, ArrowUp: -columns, ArrowDown: columns }[event.key]
  if (!step) return
  event.preventDefault()
  const group = event.target.parentElement
  select((index + step + slots.length) % slots.length)
  if (group === id('slots') || group === id('chart'))
    group.querySelector('[aria-pressed=true]').focus({ preventScroll: true })
})
new ResizeObserver(magnify).observe(id('detail'))
language()
