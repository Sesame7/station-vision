const fields = document.querySelector('#fields')
const tabs = document.querySelector('#tabs')
const sections = ['布局', '定位杆', '交界线', '色带', '叠加']
let current = 0

function node(tag, text, css, parent = fields) {
  const el = document.createElement(tag)
  if (text) el.textContent = text
  if (css) el.className = css
  parent.append(el)
  return el
}

export function editor(params, changed) {
  function render(index = current) {
    current = index
    fields.replaceChildren()
    fields.scrollTop = 0
    tabs.replaceChildren()
    sections.forEach((name, i) => {
      const tab = node('button', name, '', tabs)
      tab.setAttribute('aria-pressed', i === current)
      tab.onclick = () => {
        if (valid()) render(i)
      }
    })
    const l = params.slot_layout
    const stem = params.stem
    const j = params.junction_line
    const band = params.color_band
    const debug = params.debug_overlay
    function num(parent, obj, key, label, min = 0, max = null, step = 1) {
      const input = node('input', '', '', parent)
      input.type = 'number'
      input.value = obj[key]
      input.min = min
      input.step = step
      if (max !== null) input.max = max
      input.required = true
      input.title = label
      input.setAttribute('aria-label', label)
      input.oninput = () => {
        if (input.validity.valid) obj[key] = input.valueAsNumber
        changed()
      }
      return input
    }
    const title = (text) => node('h3', text)
    const hint = (text) => node('p', text)
    function field(label, obj, keys, min = 0, max = null, step = 1) {
      const line = node('div', '', 'field')
      node('span', label, '', line)
      for (const [key, name] of Object.entries(keys)) {
        num(line, obj, key, name || label, min, max, step)
      }
    }
    function triplet(label, values) {
      const line = node('div', '', 'field')
      node('span', label, '', line)
      values.forEach((v, i) => num(line, values, i, label + ' ' + 'HSV'[i], 0, i === 0 ? 179 : 255))
    }
    if (index === 0) {
      title('单个检测框 · px')
      field('宽度 / 高度', l.slot_roi, { width_px: '检测框宽度', height_px: '检测框高度' }, 1)
      title('各行锚点 · px')
      const head = node('div', '', 'row-head')
      for (const col of ['行', '槽数', '左 X', '右 X', '顶部 Y']) node('span', col, '', head)
      l.slots_per_row.forEach((count, r) => {
        const line = node('div', '', 'row-entry')
        const prefix = '第 ' + (r + 1) + ' 行'
        node('strong', String(r + 1), '', line)
        num(line, l.slots_per_row, r, prefix + '槽数', 1)
        num(line, l.left_anchors[r], 'x', prefix + '左 X')
        num(line, l.right_anchors[r], 'x', prefix + '右 X')
        const input = num(line, l.left_anchors[r], 'y', prefix + '顶部 Y')
        input.addEventListener('input', () => {
          if (input.validity.valid) l.right_anchors[r].y = l.left_anchors[r].y
        })
      })
      const actions = node('div', '', 'row-actions')
      node('button', '+ 添加行', '', actions).onclick = () => {
        if (!valid()) return
        l.slots_per_row.push(l.slots_per_row.at(-1))
        for (const side of [l.left_anchors, l.right_anchors]) {
          const last = side.at(-1)
          side.push({ x: last.x, y: last.y + l.slot_roi.height_px })
        }
        j.white_by_row.push({ ...j.white_by_row.at(-1) })
        changed()
        render()
      }
      const remove = node('button', '移除末行', '', actions)
      remove.disabled = l.slots_per_row.length === 1
      remove.onclick = () => {
        if (!valid()) return
        for (const a of [l.slots_per_row, l.left_anchors, l.right_anchors, j.white_by_row]) a.pop()
        changed()
        render()
      }
      hint('蓝点是该行首尾检测框的左上角。拖动蓝点可调整整行位置，中间各槽按等间距排列。')
    }
    if (index === 1) {
      title('定位杆颜色 · H / S / V')
      triplet('下限', stem.hsv.lower)
      triplet('上限', stem.hsv.upper)
      title('有效区域')
      field('最小面积 · px²', stem, { min_area_px: '' }, 1)
      field('底部截断分位 · %', stem, { bottom_exclude_percentile: '' }, 0, 100, 'any')
      hint('选取最大连通区域，按竖直方向累计像素确定截断位置，保留上方区域计算中心。')
    }
    if (index === 2) {
      title('搜索范围 · px')
      field('向上 / 向下', j.search_band.y_from_anchor_px, { up: '向上', down: '向下' })
      field('外半径 / 内排除', j.search_band.x_radius_from_stem_center_px, {
        outer: '外半径',
        inner_exclude: '内排除',
      })
      title('各行白色阈值 · S 上限 / V 下限')
      j.white_by_row.forEach((w, i) =>
        field(
          '第 ' + (i + 1) + ' 行',
          w,
          { s_max: '第 ' + (i + 1) + ' 行 S 上限', v_min: '第 ' + (i + 1) + ' 行 V 下限' },
          0,
          255,
        ),
      )
      title('交界线判定')
      field('最低对比度 · 0 至 1', j.split, { min_contrast: '最低对比度' }, 0, 1, 'any')
      field('平滑窗口 · 行', j.split, { smooth_window_rows: '' })
      field('上 / 下最少行数', j.split.min_split_rows, { above: '上方最少行数', below: '下方最少行数' }, 1)
      field('允许高度偏差 · px', j.height_check, { max_deviation_px: '' })
      hint(
        '对比度为线下与线上白色占比之差。0 只排除没有正向变化的位置。高度偏差以同行有效交界线的中位数为基准。',
      )
    }
    if (index === 3) {
      const response = band.color_response
      title('色带搜索 · px')
      field('线下起点 / 终点', band.search_window.y_below_junction_line_px, {
        from: '线下起点',
        to: '线下终点',
      })
      field('水平半径', band.search_window, { x_radius_from_stem_center_px: '' }, 1)
      title('颜色响应')
      field('色相下限 / 上限', response.hue_range, { low: '色相下限', high: '色相上限' }, 0, 179)
      field('饱和度阈值', response.saturation, { threshold: '' }, 0, 255)
      field('平滑窗口 · 列', response.saturation, { smooth_window_cols: '' })
      title('宽度与对齐 · px')
      field('最窄 / 最宽', band.width_check_px, { min: '最窄', max: '最宽' })
      field('边缘补偿', band.alignment_check, { reference_x_shift_px: '' }, -100000, null, 'any')
      field('允许偏移', band.alignment_check, { tolerance_px: '' }, 0, null, 'any')
      hint('最宽设为 0 时不限上界。边缘补偿从左到右线性变化，中心位置的补偿为 0。')
    }
    if (index === 4) {
      title('诊断图层')
      for (const [key, label] of Object.entries({
        slot_layout: '槽位布局',
        stem_mask: '定位杆掩膜',
        junction_line: '交界线搜索带',
        color_band: '色带搜索框',
      })) {
        const line = node('label', '', 'field')
        node('span', label, '', line)
        const input = node('input', '', '', line)
        input.type = 'checkbox'
        input.checked = debug[key]
        input.onchange = () => {
          debug[key] = input.checked
          changed()
        }
      }
      field('标记线宽 · px', params.result_overlay, { stroke_width_px: '' }, 1, 256)
      hint('诊断选项随配方一起导出。运行端关闭预览时仍按原图分辨率判断。')
    }
  }
  function valid() {
    const bad = fields.querySelector('input:invalid')
    if (bad) bad.reportValidity()
    return !bad
  }
  render()
  return { valid, render }
}
