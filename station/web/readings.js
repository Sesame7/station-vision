const id = (name) => document.getElementById(name)

function format(value, signed = false) {
  if (value == null) return '—'
  const n = Number(value.toFixed(2))
  return (signed && n > 0 ? '+' : '') + n + ' px'
}

export function failureDetail(f, slot, params, defects) {
  const defect = defects[f.code] || f.code
  if (f.code === 'COLOR_BAND_NOT_FOUND_NG') {
    const value = slot.band_width_px
    if (value === 0) return ['未找到色带', '']
    if (value == null) return ['色带搜索区无效', '请检查检测框和搜索范围']
    const range = params.color_band.width_check_px
    return [
      '色带宽度异常',
      '实测 ' + value + ' px · ' + (value < range.min ? '最窄 ' + range.min : '最宽 ' + range.max) + ' px',
    ]
  }
  if (f.code === 'JUNCTION_LINE_NOT_FOUND_NG') {
    return [defect, slot.contrast == null ? '搜索区高度不足' : '对比度 ' + slot.contrast.toFixed(3)]
  }
  const limit =
    f.code === 'COLOR_BAND_ALIGNMENT_NG'
      ? params.color_band.alignment_check.tolerance_px
      : params.junction_line.height_check.max_deviation_px
  return [defect, f.deviation_px == null ? '' : '偏差 ' + format(f.deviation_px) + ' · 容差 ' + limit + ' px']
}

export function readings(view) {
  const toggle = id('showReadings'),
    list = id('readouts'),
    issues = id('issues')
  const body = list.querySelector('tbody')
  let showing = false
  function show(on) {
    showing = on
    list.hidden = !on
    issues.hidden = on
    toggle.textContent = on ? '返回判定' : '槽位读数'
  }
  toggle.onclick = () => show(!showing)
  function clear() {
    show(false)
    toggle.disabled = true
    body.replaceChildren()
  }
  function populate(result) {
    toggle.disabled = false
    const failures = new Map(result.failures.map((f) => [f.row + '/' + f.col, f]))
    for (const slot of result.slots) {
      const fail = failures.get(slot.row + '/' + slot.col)
      const row = body.insertRow()
      const btn = document.createElement('button')
      btn.textContent = slot.row + 1 + ' / ' + (slot.col + 1)
      btn.setAttribute('aria-label', '定位第 ' + (slot.row + 1) + ' 行 ' + (slot.col + 1) + ' 列')
      row.insertCell().append(btn)
      const vals = [
        slot.contrast?.toFixed(3) ?? '—',
        format(slot.height_delta_px, true),
        format(slot.band_width_px),
        format(slot.offset_px, true),
        fail ? 'NG' : 'OK',
      ]
      vals.forEach((value) => {
        row.insertCell().textContent = value
      })
      if (fail) row.className = 'rejected'
      else if (
        slot.offset_px != null &&
        Math.abs(slot.offset_px) === result.params.color_band.alignment_check.tolerance_px
      ) {
        row.cells[4].title = '等于允许偏移，判定为合格'
      }
      row.onclick = () => {
        body.querySelector('.active')?.classList.remove('active')
        row.classList.add('active')
        view.locate(slot)
      }
    }
  }
  return { clear, populate }
}
