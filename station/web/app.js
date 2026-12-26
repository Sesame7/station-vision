import { fileInputs, openFiles } from './import.js'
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
let files = [],
  rejects = [],
  fileWarning = '',
  usingExample = true,
  awaitingRecipe = false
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
    files,
  )
}

function notify(text, error = false) {
  id('importError').hidden = !error
  id('importError').textContent = error ? text : ''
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
function invalidate(clear = false, keepView = false) {
  result = null
  id('recorded').hidden = true
  table.clear()
  view.invalidate(clear, keepView)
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
function showRecord(verdict) {
  const actual = files[selected.selectedIndex]?.recorded
  const badge = id('recorded')
  badge.hidden = !actual
  if (!actual) return
  badge.textContent = '工位 ' + actual
  badge.classList.toggle('different', !!verdict && actual !== verdict)
  badge.title = '原始判定表，未作人工复核'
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
  showRecord(result.ok ? 'OK' : 'NG')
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
  view.display(result, files[selected.selectedIndex]?.file)
  table.populate(result)
  id('export').disabled = false
  notify(fileWarning || '当前配方已完成试检。导出只生成 YAML 副本。', !!fileWarning)
}
async function request(url, body, signal) {
  const options = body ? { method: 'POST', body, headers: { 'X-Station': 'tuner' } } : {}
  const response = await fetch('/api/' + url, { ...options, signal })
  if (response.status === 413)
    throw new Error('超出文件上限。调试包 128 MiB，图片 48 MiB，判定表 8 MiB，配方 128 KiB。')
  if (response.ok && url === 'bundle') return response.formData()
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
async function locked(action, label = '正在检测…') {
  if (busy) return
  busy = true
  selected.disabled = true
  id('waiting').textContent = label
  id('waiting').hidden = false
  for (const element of document.querySelectorAll('main, .actions')) element.inert = true
  try {
    await action()
  } catch (e) {
    notify(e.message, true)
    if (!result && !awaitingRecipe) verdict('未完成', '请检查配方和样图')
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
  if (files.length) body.set('image', files[index].file)
  else body.set('sample', selected.options[index].value)
  return body
}
async function inspect() {
  id('empty').textContent = '打开与配方匹配的样图'
  id('empty').hidden = true
  const body = sampleBody(selected.selectedIndex)
  result = await request('inspect', body)
  if (JSON.stringify(result.params) !== JSON.stringify(params)) {
    params = structuredClone(result.params)
    form = editor(params, changed)
  }
  display(result)
}
async function previewSelected() {
  const { file } = files[selected.selectedIndex]
  const shown = await view.previewFile(file)
  verdict('待导入', '请导入配方')
  showRecord()
  const info = document.createElement('p')
  info.textContent =
    (fileWarning ||
      '已选 ' +
        files.length +
        ' 张原图' +
        (rejects.length ? '，工位记录 ' + rejects.length + ' 张 NG' : '') +
        '。') + ' 当前仅浏览，尚未复测。'
  id('issues').append(info)
  if (!shown) id('empty').textContent = '该图无法直接预览，请导入配方后试检'
  notify('点击「导入配方」选择拍摄时使用的 YAML。')
}
function run() {
  if (busy || !form || !form.valid()) return
  if (!selected.value || awaitingRecipe) return notify('请导入与这组原图匹配的配方。', true)
  invalidate()
  return locked(inspect)
}
function loadRecipe(recipe, name, keepView = false) {
  compare.reset()
  id('draftMark').hidden = true
  original = structuredClone(recipe)
  params = structuredClone(recipe)
  modified = false
  filename = name
  id('filename').textContent = name
  form = editor(params, changed)
  invalidate(true, keepView)
}
function canDiscard() {
  return !modified || confirm('放弃尚未导出的调整？')
}
function updateNav() {
  selected.title = selected.selectedOptions[0]?.text || ''
  document.body.classList.toggle('awaiting', awaitingRecipe)
  id('recipePrompt').hidden = !awaitingRecipe
  id('reuseRecipe').hidden = usingExample
  id('reuseRecipe').textContent = id('draftMark').hidden ? '沿用 ' + filename : '沿用已调整的参数'
  id('reuseRecipe').title = filename || ''
  id('compare').disabled = !selected.value || awaitingRecipe
  id('run').disabled = !selected.value || awaitingRecipe
  id('import').classList.toggle('required', awaitingRecipe)
  id('prev').disabled = selected.selectedIndex <= 0
  id('next').disabled = selected.selectedIndex >= selected.length - 1
  id('nextNg').hidden = !rejects.length || rejects.length === files.length
  id('nextNg').disabled = rejects.length === 1 && rejects[0] === selected.selectedIndex
  id('nextNg').title = '跳到下一张工位 NG · 共 ' + rejects.length + ' 张 · N'
}
function changeImage() {
  invalidate(true, true)
  updateNav()
  if (awaitingRecipe) return locked(previewSelected, '正在读图…')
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
    rejects = []
    fileWarning = ''
    usingExample = true
    awaitingRecipe = false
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
id('chooseRecipe').onclick = () => id('recipeFile').click()
id('reuseRecipe').onclick = () => {
  awaitingRecipe = false
  changeImage()
}
id('run').onclick = run
id('prev').onclick = () => move(-1)
id('next').onclick = () => move(1)
id('nextNg').onclick = () => {
  if (busy || !rejects.length) return
  selected.selectedIndex = rejects.find((n) => n > selected.selectedIndex) ?? rejects[0]
  changeImage()
}
selected.onchange = () => {
  if (busy) return
  changeImage()
}
function setFiles(entries, warning) {
  files = entries
  fileWarning = warning || ''
  rejects = []
  compare.reset()
  const options = document.createDocumentFragment()
  files.forEach(({ label, recorded }, i) => {
    if (recorded === 'NG') rejects.push(i)
    const item = new Option(
      i + 1 + '/' + files.length + ' · ' + (recorded ? recorded + ' · ' : '') + label,
      String(i),
    )
    item.title = label
    options.append(item)
  })
  selected.replaceChildren(options)
  selected.selectedIndex = rejects[0] ?? 0
}

fileInputs((input) => {
  if (busy || id('batchCompare').open) return
  locked(async () => {
    const incoming = await openFiles(input, request)
    if (incoming.recipe) {
      if (!canDiscard()) return
      usingExample = false
      awaitingRecipe = false
      loadRecipe(incoming.recipe, incoming.name, !incoming.files && files.length > 0)
      if (!incoming.files && !files.length) selected.replaceChildren(new Option('请打开样图', ''))
    }
    if (incoming.files) {
      if (!incoming.recipe) {
        awaitingRecipe =
          usingExample || awaitingRecipe || incoming.multipleRecipes || (incoming.folder && files.length > 0)
        invalidate(true)
      }
      setFiles(incoming.files, incoming.warning)
    }
    updateNav()
    if (!files.length) {
      id('empty').textContent = '打开与配方匹配的样图'
      return notify('已读取配方。请打开与它匹配的样图。')
    }
    if (awaitingRecipe) return previewSelected()
    if (form.valid()) await inspect()
  }, '正在打开…')
})

function toggleFocus() {
  const wide = document.body.classList.toggle('wide')
  id('expand').textContent = wide ? '返回调参' : '看大图'
  id('expand').title = wide ? '返回调参 · Esc' : '看大图 · F'
  id('expand').setAttribute('aria-pressed', wide)
}
id('expand').onclick = toggleFocus
id('export').onclick = () => {
  if (!result || busy) return
  const ext = /\.(?:ya?ml|zip)$/i
  const base = ext.test(filename) ? filename.replace(ext, '') : 'tray'
  download(result.yaml, 'application/yaml', base + '-draft.yaml')
  modified = false
  notify('已请求下载副本。请在独立目录回放验证，避免改变在用配方的槽位。')
}
window.addEventListener('keydown', (event) => {
  if (busy || id('batchCompare').open || !form) return
  if (event.key === 'Escape' && document.body.classList.contains('wide')) return toggleFocus()
  if (event.ctrlKey && ['Enter', 'r', 'o'].includes(event.key)) {
    event.preventDefault()
    if (event.key === 'o') id('load').click()
    else run()
  } else if (!['INPUT', 'SELECT'].includes(event.target.tagName)) {
    if (event.ctrlKey || event.metaKey || event.altKey) return
    if (event.key.toLowerCase() === 'f') toggleFocus()
    if (event.key.toLowerCase() === 'n' && !id('nextNg').hidden) id('nextNg').click()
    if (event.key === '1') id('scale').click()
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
