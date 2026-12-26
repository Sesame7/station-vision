import { comparison, download } from './compare.js'
import { readings, failureDetail } from './readings.js'
import { editor } from './editor.js'
import { viewer } from './viewer.js'

const id = (name) => document.getElementById(name)
const samples = {
  ok: '正常',
  missing: '缺件',
  height: '高度异常',
  'no-band': '色带缺失',
  offset: '色带偏移',
  mixed: '多处异常',
}
const defects = {
  STEM_NOT_FOUND_NG: '未找到定位杆',
  JUNCTION_LINE_NOT_FOUND_NG: '未找到交界线',
  JUNCTION_LINE_HEIGHT_NG: '交界线高度异常',
  COLOR_BAND_NOT_FOUND_NG: '色带缺失或宽度异常',
  COLOR_BAND_ALIGNMENT_NG: '色带偏移',
}
let demo,
  original,
  params,
  form,
  result,
  filename,
  busy = false,
  modified = false
let files = []
const view = viewer(
  () => params,
  () => {
    changed()
    form.render(0)
  },
)
const selected = id('sample')
const table = readings(view)
const compare = comparison({
  request,
  sampleBody,
  defects,
  selectImage(index) {
    selected.selectedIndex = index
    changeImage()
  },
})
id('compare').onclick = () => {
  if (busy || !form?.valid() || !selected.value) return
  compare.open(
    original,
    Array.from(selected.options, (opt) => opt.text),
    filename,
  )
}

function notify(text, error = false) {
  id('notice').textContent = text
  id('notice').classList.toggle('error', error)
}
function verdict(status, title, timing = '') {
  id('verdict').className = 'tag ' + status.toLowerCase()
  id('verdict').textContent = status
  id('summary').textContent = title
  id('timing').textContent = timing
  id('issues').replaceChildren()
}
function invalidate(clear = false) {
  result = null
  table.clear()
  view.invalidate(clear)
  verdict('待检测', '运行检测后查看判定和异常位置')
  id('export').disabled = true
}
function changed() {
  modified = true
  id('draftMark').hidden = false
  compare.reset()
  invalidate()
  notify('配方已修改。重新检测后可以导出。')
}
function display(result) {
  const errors = result.failures
  verdict(
    result.ok ? 'OK' : 'NG',
    errors.length
      ? errors.length + ' 处异常 · 共 ' + result.slots.length + ' 槽'
      : result.slots.length + ' 个槽位全部合格',
    '检测 ' + result.ms + ' ms',
  )
  if (result.ok) {
    const message = document.createElement('p')
    message.textContent = '所有槽位均通过定位杆、交界线高度和色带检查。'
    id('issues').append(message)
  }
  for (const f of errors) {
    const button = document.createElement('button')
    button.className = 'issue'
    button.title = f.code + ' r=' + f.row + ' c=' + f.col
    const slot = result.slots.find((s) => s.row === f.row && s.col === f.col)
    const [defect, detail] = failureDetail(f, slot, params, defects)
    const items = [
      ['span', '第 ' + (f.row + 1) + ' 行  ' + (f.col + 1) + ' 列'],
      ['strong', defect],
      ['small', detail],
      ['span', '定位  ›'],
    ]
    items.forEach(([tag, text]) => {
      const el = document.createElement(tag)
      el.textContent = text
      button.append(el)
    })
    button.onclick = () => {
      for (const entry of id('issues').children) entry.classList.toggle('active', entry === button)
      view.locate(f)
    }
    id('issues').append(button)
  }
  view.display(result)
  table.populate(result)
  id('export').disabled = false
  notify('当前配方已完成试检。导出只生成 YAML 副本。')
}
async function request(url, body, signal) {
  const options = body ? { method: 'POST', body, headers: { 'X-Station': 'tuner' } } : {}
  const response = await fetch('/api/' + url, { ...options, signal })
  if (response.status === 413) throw new Error('文件过大。图片上限 48 MB，配方上限 128 KB。')
  const json = await response.json()
  if (!response.ok) {
    const error = json.error || '请求失败'
    const mismatch = error.match(/ROI outside (.+) image in row (\d+)/)
    if (mismatch)
      throw new Error('第 ' + mismatch[2] + ' 行检测框超出 ' + mismatch[1] + ' 图片，请检查锚点和尺寸。')
    throw new Error(error)
  }
  return json
}
async function locked(action) {
  if (busy) return
  busy = true
  selected.disabled = true
  id('waiting').hidden = false
  id('empty').hidden = true
  for (const element of document.querySelectorAll('main, .actions')) element.inert = true
  try {
    await action()
  } catch (e) {
    notify(e.message, true)
    if (!result) verdict('未完成', '请检查配方和样图')
  } finally {
    busy = false
    selected.disabled = !selected.value
    id('waiting').hidden = true
    for (const element of document.querySelectorAll('main, .actions')) element.inert = false
  }
}
function sampleBody(index) {
  const body = new FormData()
  body.set('recipe', JSON.stringify(params))
  if (files.length) body.set('image', files[index])
  else body.set('sample', selected.options[index].value)
  return body
}
async function inspect() {
  id('empty').hidden = true
  const body = sampleBody(selected.selectedIndex)
  result = await request('inspect', body)
  if (JSON.stringify(result.params) !== JSON.stringify(params)) {
    params = structuredClone(result.params)
    form = editor(params, changed)
  }
  display(result)
}
function run() {
  if (busy || !form || !form.valid()) return
  if (!selected.value) return notify('请先打开与配方匹配的样图。')
  invalidate()
  return locked(inspect)
}
function loadRecipe(recipe, name) {
  compare.reset()
  id('draftMark').hidden = true
  original = structuredClone(recipe)
  params = structuredClone(recipe)
  modified = false
  filename = name
  id('filename').textContent = name
  form = editor(params, changed)
  invalidate(true)
}
function canDiscard() {
  return !modified || confirm('放弃尚未导出的调整？')
}
function updateNav() {
  id('compare').disabled = !selected.value
  id('prev').disabled = selected.selectedIndex <= 0
  id('next').disabled = selected.selectedIndex >= selected.length - 1
}
function changeImage() {
  invalidate(true)
  updateNav()
  run()
}
function move(dir) {
  if (busy || selected.selectedIndex + dir < 0 || selected.selectedIndex + dir >= selected.length) return
  selected.selectedIndex += dir
  changeImage()
}
async function restoreDemo() {
  if (!canDiscard()) return
  await locked(async () => {
    demo = await request('demo')
    files = []
    selected.replaceChildren(...demo.cases.map((key) => new Option('模拟样图 · ' + samples[key], key)))
    selected.value = 'mixed'
    updateNav()
    loadRecipe(demo.recipe, '模拟托盘 · 2 行 × 7 槽')
    await inspect()
  })
}
id('demo').onclick = restoreDemo
id('resetRecipe').onclick = () => {
  if (!original || !canDiscard()) return
  loadRecipe(original, filename)
  run()
}
id('run').onclick = run
id('prev').onclick = () => move(-1)
id('next').onclick = () => move(1)
selected.onchange = () => {
  if (busy) return
  changeImage()
}
id('load').onclick = () => id('images').click()
id('images').onchange = (e) => {
  if (!e.target.files.length) return
  compare.reset()
  files = Array.from(e.target.files).sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { numeric: true }),
  )
  e.target.value = ''
  selected.replaceChildren(...files.map((f, i) => new Option(f.name, String(i))))
  changeImage()
}
id('import').onclick = () => id('recipeFile').click()
id('recipeFile').onchange = (e) => {
  const file = e.target.files[0]
  e.target.value = ''
  if (!file || !canDiscard()) return
  locked(async () => {
    const candidate = await request('recipe', file)
    loadRecipe(candidate, file.name)
    if (files.length) await inspect()
    else {
      selected.replaceChildren(new Option('请打开样图', ''))
      updateNav()
      notify('已读取配方。请打开与它匹配的样图。')
    }
  })
}
id('export').onclick = () => {
  if (!result || busy) return
  const base = /\.ya?ml$/i.test(filename) ? filename.replace(/\.ya?ml$/i, '') : 'tray'
  download(result.yaml, 'application/yaml', base + '-draft.yaml')
  modified = false
  notify('已请求下载副本。请在独立目录回放验证，避免改变在用配方的槽位。')
}
window.addEventListener('keydown', (event) => {
  if (busy || id('batchCompare').open || !form) return
  if (event.ctrlKey && ['Enter', 'r', 'o'].includes(event.key)) {
    event.preventDefault()
    if (event.key === 'o') id('load').click()
    else run()
  } else if (!['INPUT', 'SELECT'].includes(event.target.tagName)) {
    if (event.key === 'ArrowLeft') move(-1)
    if (event.key === 'ArrowRight') move(1)
  }
})
window.addEventListener('beforeunload', (e) => {
  if (modified) {
    e.preventDefault()
    e.returnValue = ''
  }
})
restoreDemo()
