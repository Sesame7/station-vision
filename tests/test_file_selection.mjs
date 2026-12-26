// Optional UI data tests. Run with node --test tests/test_file_selection.mjs.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { openFiles } from '../station/web/import.js'

const picked = (name) => ({ name })
const inDay = (name) => ({ name: name.split('/').at(-1), webkitRelativePath: '2026-12-26/' + name })

test('a day folder matches duplicate trigger numbers by time and skips archived overlays', async () => {
  const files = [
    '06-02-02.234Z_00001.bmp',
    '04-02-02.002Z_00001.bmp',
    'archive/batch1/preview.png',
    'main_station.yaml',
    'tray.yaml',
    'records.csv',
  ].map(inDay)
  const requests = []
  const data = await openFiles(files, async (type, file) => {
    requests.push([type, file.name])
    if (type === 'recipe') return { stem: {} }
    return { '04-02-02.002Z_00001': 'OK', '06-02-02.234Z_00001': 'NG' }
  })
  assert.deepEqual(requests, [
    ['recipe', 'tray.yaml'],
    ['records', 'records.csv'],
  ])
  assert.deepEqual(
    data.files.map((entry) => entry.recorded),
    ['OK', 'NG'],
  )
  assert.equal(data.folder, true)
})

test('two recipes require a choice, and browsing never uploads all the pictures', async () => {
  const data = await openFiles(['a.yml', 'b.yaml', '10.BMP', '2.png'].map(inDay), assert.fail)
  assert.equal(data.recipe, undefined)
  assert.equal(data.multipleRecipes, true)
  assert.deepEqual(
    data.files.map((entry) => entry.label),
    ['2.png', '10.BMP'],
  )
})

test('a bad or unrelated log leaves the originals available without invented verdicts', async () => {
  for (const read of [
    async () => {
      throw new Error('invalid csv')
    },
    async () => ({ other: 'OK' }),
  ]) {
    const data = await openFiles(['records.csv', 'one.jpg', 'constructor.jpg'].map(picked), read)
    assert.ok(data.warning)
    assert.deepEqual(
      data.files.map((entry) => entry.recorded),
      [null, null],
    )
  }
})

test('a native bundle pairs each image with its own record and refuses misordered files', async () => {
  const image = picked('01_00002.png')
  const row = { image: image.name, id: '2', result: 'NG', result_code: 'STEM_NOT_FOUND_NG' }
  const recipe = { slot_layout: {} }
  const upload = async (kind) => {
    assert.equal(kind, 'bundle')
    return {
      get: () => JSON.stringify({ recipe, rows: [row] }),
      getAll: () => [image],
    }
  }
  const files = [picked('day.zip')]
  const data = await openFiles(files, upload)
  assert.deepEqual(data.recipe, recipe)
  assert.deepEqual(data.files[0], { file: image, label: '#00002', recorded: 'NG', code: row.result_code })
  row.image = '02_00003.png'
  await assert.rejects(openFiles(files, upload), /判定表/)
})
