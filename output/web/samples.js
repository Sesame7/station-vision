import { issueName, localTime, resultClass } from './review.js'

const id = (name) => document.getElementById(name)

export function samplePanel() {
  const modal = id('sampling'),
    list = id('sampleList'),
    opener = id('openSamples')
  const save = id('downloadSamples'),
    result = id('sampleResult')
  let busy = false,
    state,
    fingerprint = ''
  const selected = () => Array.from(list.querySelectorAll('input:checked'), (item) => item.value)
  function count() {
    const n = selected().length
    save.textContent = '导出调试包' + (n ? ' · ' + n + ' 张' : '')
    save.disabled = busy || !state || !n
  }
  function rows(items) {
    const key = items.map((item) => item.key).join(',')
    if (fingerprint === key) return
    const choices = new Map(Array.from(list.querySelectorAll('input'), (item) => [item.value, item.checked]))
    fingerprint = key
    list.replaceChildren()
    for (const item of items) {
      const label = document.createElement('label')
      const box = document.createElement('input')
      box.type = 'checkbox'
      box.value = item.key
      box.checked = choices.get(item.key) ?? true
      box.onchange = count
      label.append(box)
      const title = item.result === 'OK' ? '合格' : issueName(item)
      for (const value of [
        '#' + String(item.seq).padStart(5, '0'),
        localTime(Date.parse(item.utc)).time,
        item.result,
        title,
      ]) {
        const cell = document.createElement('span')
        cell.textContent = value
        if (value === item.result) cell.className = resultClass(value)
        label.append(cell)
      }
      list.append(label)
    }
  }
  function render(next) {
    state = next
    opener.hidden = !state
    if (!state) {
      if (modal.open) modal.close()
      rows([])
      return
    }
    const { items, mode, note } = state
    const n = items.length
    const active = mode === 'all' || mode === 'ng'
    opener.classList.toggle('taking', active)
    opener.textContent = active ? '留样中 ' + n + '/6' : mode === 'ready' ? '已留 ' + n + ' 张' : '取样调试'
    if (!modal.open) return
    id('sampleState').textContent =
      { recent: '最近存图', ng: '只留 NG', all: '正在留样', ready: '已结束留样' }[mode] + ' · ' + n + ' / 6'
    id('startSamples').hidden = id('startRejects').hidden = mode !== 'recent'
    id('stopSamples').hidden = !active
    id('releaseSamples').hidden = mode !== 'ready'
    id('sampleNote').textContent =
      note ||
      (mode === 'recent'
        ? n
          ? '列出最近可用的原图。开始新一组留样后，此处将显示新画面。'
          : '暂无已存原图。可临时留样，下一次正常触发时开始采集。'
        : active
          ? '返回工位后继续留样。只接收正常完成检测的画面，满 6 张或达到 112 MiB 自动停止。'
          : '临时原图只在内存中。切换配方或退出工位前请导出。')
    rows(items)
    count()
  }
  async function action(name) {
    if (busy || !state) return
    const keys = selected()
    busy = true
    modal.querySelectorAll('.sample-actions button').forEach((b) => (b.disabled = true))
    count()
    result.textContent = name === 'export' ? '正在打包原图…' : ''
    try {
      const res = await fetch('/samples', {
        method: 'POST',
        headers: { 'X-Station': 'operator', 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: name, keys }),
      })
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || '取样失败，请检查本机连接')
      if (name !== 'export') {
        render(await res.json())
        return
      }
      const link = document.createElement('a')
      const url = URL.createObjectURL(await res.blob())
      link.href = url
      link.download = 'station-' + new Date().toISOString().slice(0, 19).replaceAll(':', '') + 'Z.zip'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 30000)
      result.textContent = '已请求下载 ' + keys.length + ' 张原图。请在浏览器下载列表核对。'
    } catch (e) {
      result.textContent = e.message
    } finally {
      busy = false
      modal.querySelectorAll('.sample-actions button').forEach((b) => (b.disabled = false))
      count()
    }
  }
  opener.onclick = () => {
    result.textContent = ''
    modal.showModal()
    render(state)
  }
  id('closeSamples').onclick = () => modal.close()
  id('startSamples').onclick = () => action('all')
  id('startRejects').onclick = () => action('ng')
  id('stopSamples').onclick = () => action('stop')
  id('releaseSamples').onclick = () => {
    if (!state.items.length || confirm('清空本组临时留样？已下载的调试包和相机存图不受影响。'))
      action('recent')
  }
  save.onclick = () => action('export')
  return render
}
