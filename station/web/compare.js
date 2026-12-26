const id = (name) => document.getElementById(name)

export function download(content, type, name) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

const label = (item) => (item.verdict === 'NG' ? 'NG · ' + item.issues.length + ' 处' : item.verdict)
const same = (a, b) => a.row === b.row && a.col === b.col && a.code === b.code
function differences(old, now, names) {
  if (old.error || now.error) return old.error || now.error
  const describe = (issue) =>
    issue.row + 1 + ' 行 ' + (issue.col + 1) + ' 列 ' + (names[issue.code] || issue.code)
  const dropped = old.issues.filter((a) => !now.issues.some((b) => same(a, b)))
  const added = now.issues.filter((b) => !old.issues.some((a) => same(a, b)))
  return [...dropped.map((f) => '减少 ' + describe(f)), ...added.map((f) => '新增 ' + describe(f))].join('，')
}

function csvValue(value) {
  const text = String(value)
  const safe = /^\s*[=+@-]/.test(text) ? "'" + text : text
  return '"' + safe.replaceAll('"', '""') + '"'
}

export function comparison({ request, sampleBody, selectImage, defects }) {
  const dialog = id('batchCompare'),
    filter = id('changesOnly')
  const tbody = id('comparisonRows')
  let totals,
    task,
    state,
    records = []
  function cancel() {
    task?.abort()
    task = null
  }
  function reset() {
    cancel()
    records = []
    state = null
    tbody.replaceChildren()
  }
  function refresh() {
    const done = records.length
    const completed = done - totals.invalid
    id('originalCount').textContent = totals.oldOk + ' / ' + completed
    id('newCount').textContent = totals.newOk + ' / ' + completed
    id('invalidCount').textContent = totals.invalid
    id('changedCount').textContent = totals.changed
    id('issuesCount').textContent = totals.before + ' → ' + totals.after
    const status = task ? '正在对比' : done === state.names.length ? '已完成' : '已停止'
    id('batchStatus').textContent = status + ' ' + done + ' / ' + state.names.length
    id('stopCompare').hidden = !task
    id('rerunCompare').hidden = !!task
    id('exportReport').disabled = !!task || !done
    id('noChanges').hidden = !!task || records.some((r) => !r.row.hidden)
  }
  function add(index, old, now) {
    const name = state.names[index]
    const saved = state.files[index]
    const actual = saved?.recorded
    let reproduction = ''
    if (actual && old.verdict !== 'ERROR') {
      if (actual !== old.verdict) reproduction = '工位 ' + actual + '，原配方复测 ' + old.verdict
      else if (actual === 'NG' && saved.code && saved.code !== old.code)
        reproduction =
          '工位首项为' +
          (defects[saved.code] || saved.code) +
          '，原配方复测为' +
          (defects[old.code] || old.code)
    }
    const diff = [reproduction, differences(old, now, defects)].filter(Boolean).join('。')
    const invalid = old.verdict === 'ERROR' || now.verdict === 'ERROR'
    if (invalid) totals.invalid++
    else {
      totals.before += old.issues.length
      totals.after += now.issues.length
      if (old.verdict === 'OK') totals.oldOk++
      if (now.verdict === 'OK') totals.newOk++
      if (old.verdict !== now.verdict) totals.changed++
    }
    const row = tbody.insertRow()
    const cell = row.insertCell()
    cell.textContent = name
    cell.title = name
    if (state.withRecord) {
      const source = row.insertCell()
      source.textContent = actual || '—'
      if (reproduction) source.className = 'bad'
    }
    for (const item of [old, now]) {
      const tag = document.createElement('span')
      tag.className = 'tag ' + item.verdict.toLowerCase()
      tag.textContent = label(item)
      row.insertCell().append(tag)
    }
    const change = row.insertCell()
    change.textContent = diff || '无变化'
    change.className = invalid ? 'bad' : diff ? 'changed' : 'unchanged'
    const view = document.createElement('button')
    view.textContent = '查看'
    view.setAttribute('aria-label', '查看 ' + name)
    view.onclick = () => {
      cancel()
      dialog.close()
      selectImage(index)
    }
    row.insertCell().append(view)
    row.hidden = filter.checked && !diff
    records.push({ old, now, name, diff, row, actual })
    refresh()
  }
  async function start() {
    cancel()
    const current = (task = new AbortController())
    totals = { invalid: 0, changed: 0, oldOk: 0, newOk: 0, before: 0, after: 0 }
    tbody.replaceChildren()
    records = []
    refresh()
    for (let i = 0; i < state.names.length; i++) {
      try {
        const body = sampleBody(i)
        body.set('baseline', state.original)
        const pair = await request('compare', body, current.signal)
        if (current.signal.aborted) return
        add(i, pair.baseline, pair.current)
      } catch (e) {
        if (current.signal.aborted) return
        const invalid = { verdict: 'ERROR', error: e.message, issues: [] }
        add(i, invalid, invalid)
      }
    }
    task = null
    refresh()
  }
  id('stopCompare').onclick = () => {
    cancel()
    refresh()
  }
  id('rerunCompare').onclick = start
  id('closeCompare').onclick = () => dialog.close()
  dialog.onclose = cancel
  filter.onchange = () => {
    for (const r of records) r.row.hidden = filter.checked && !r.diff
    refresh()
  }
  id('exportReport').onclick = () => {
    const lines = [
      [
        '样图',
        ...(state.withRecord ? ['工位记录'] : []),
        '原配方判定',
        '当前判定',
        '原异常数',
        '当前异常数',
        '异常变化',
      ],
    ]
    for (const r of records) {
      lines.push([
        r.name,
        ...(state.withRecord ? [r.actual || ''] : []),
        r.old.verdict,
        r.now.verdict,
        r.old.error ? '' : r.old.issues.length,
        r.now.error ? '' : r.now.issues.length,
        r.diff || '无变化',
      ])
    }
    download(
      '\ufeff' + lines.map((line) => line.map(csvValue).join(',')).join('\r\n'),
      'text/csv;charset=utf-8',
      'tray-comparison.csv',
    )
  }
  function open(original, names, filename, files) {
    dialog.showModal()
    if (state) {
      refresh()
      return
    }
    const withRecord = files.some((item) => item.recorded)
    id('recordColumn').hidden = !withRecord
    state = {
      names: files.length ? files.map((f) => f.file.name) : names,
      original: JSON.stringify(original),
      files,
      withRecord,
    }
    filter.checked = false
    id('compareInfo').textContent = filename + ' · ' + names.length + ' 张样图'
    start()
  }
  return { open, reset }
}
