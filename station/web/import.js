// Browser-selected files stay on this machine. The service has no directory API.
const image = /\.(png|jpe?g|bmp|tiff?)$/i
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
  const pictures = files
    .filter((f) => image.test(f.name))
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }))
  const csv = files.find((f) => f.name.toLowerCase() === 'records.csv')
  if (!pictures.length && recipes.length !== 1)
    throw new Error('请选择一个调试包，或直接包含原图的日期目录。')
  if (recipes.length > 1)
    throw new Error('目录里有多份配方。请单独导入所需配方，再用「打开图片」多选对应原图。')
  const result = {}
  if (recipes.length === 1) {
    result.recipe = await request('recipe', recipes[0])
    result.name = recipes[0].name
  }
  if (pictures.length) {
    const verdicts = csv ? await request('records', csv) : {}
    result.files = pictures.map((file) => ({
      file,
      label: file.name,
      recorded: Object.hasOwn(verdicts, file.name.replace(image, ''))
        ? verdicts[file.name.replace(image, '')]
        : null,
    }))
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
