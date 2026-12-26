// Browser-selected files stay on this machine. The service has no directory API.
const image = /\.(png|jpe?g|bmp|tiff?)$/i
const sortNames = new Intl.Collator(undefined, { numeric: true })
const recipe = /\.ya?ml$/i

async function openBundle(file, request) {
  const content = await request('bundle', file)
  const { recipe, rows } = JSON.parse(content.get('meta'))
  const files = content.getAll('image').map((photo, i) => {
    const entry = rows[i]
    if (entry.image !== photo.name) throw new Error('原图与判定表未对应，请重新导出调试包。')
    return {
      file: photo,
      recorded: entry.result,
      label: '#' + entry.id.padStart(5, '0'),
      code: entry.result_code,
    }
  })
  return { recipe, name: file.name, files }
}

export async function openFiles(list, request) {
  // A date directory may also contain subdirectories of overlays. Ignore them.
  const files = list.filter(
    (file) => !file.webkitRelativePath || file.webkitRelativePath.split('/').length === 2,
  )
  const bundles = files.filter((f) => /\.zip$/i.test(f.name))
  if (files.length === 1 && bundles.length === 1) return openBundle(bundles[0], request)
  const recipes = files.filter((f) => recipe.test(f.name) && !f.name.startsWith('main_'))
  const pictures = files.filter((f) => image.test(f.name)).sort((a, b) => sortNames.compare(a.name, b.name))
  const csv = files.find((f) => f.name.toLowerCase() === 'records.csv')
  if (!pictures.length && recipes.length !== 1)
    throw new Error('请选择一个调试包，或直接包含原图的日期目录。')
  const result = { folder: !!pictures[0]?.webkitRelativePath, multipleRecipes: recipes.length > 1 }
  if (recipes.length === 1) {
    result.recipe = await request('recipe', recipes[0])
    result.name = recipes[0].name
  }
  if (pictures.length) {
    let verdicts = {}
    if (csv) {
      try {
        verdicts = await request('records', csv)
      } catch (error) {
        result.warning = '未载入判定表。' + error.message
      }
    }
    result.files = pictures.map((file) => {
      const key = file.name.replace(image, '')
      const recorded = Object.hasOwn(verdicts, key) ? verdicts[key] : null
      return { file, label: file.name, recorded }
    })
    if (csv && !result.warning && !result.files.some((entry) => entry.recorded))
      result.warning = '没有匹配到工位记录，请核对日期目录和原图文件名。'
  }
  return result
}

export function fileInputs(accept) {
  for (const [name, input] of Object.entries({
    openBundle: 'bundleFile',
    load: 'images',
    openFolder: 'folder',
    import: 'recipeFile',
  })) {
    const target = document.getElementById(input)
    document.getElementById(name).onclick = () => target.click()
    target.onchange = () => {
      const files = Array.from(target.files)
      target.value = ''
      if (files.length) accept(files)
    }
  }
  window.addEventListener('dragover', (e) => {
    if (e.dataTransfer.types.includes('Files')) {
      e.preventDefault()
      e.dataTransfer.dropEffect = 'copy'
    }
  })
  window.addEventListener('drop', (e) => {
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    const files = Array.from(e.dataTransfer.files)
    if (files.length) accept(files)
  })
}
