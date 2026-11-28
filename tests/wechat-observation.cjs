const { test } = require('node:test')
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const { createRequire } = require('node:module')

const filename = path.resolve(__dirname, '../miniprogram/pages/observe/index.js')
const click = (dataset = {}) => ({ currentTarget: { dataset } })
const classified = label => ({ status: 'classified', faces: [{ label }] })

function openPage(storage = new Map()) {
  const calls = { choices: [], reads: [], requests: [], toasts: [], tabs: [], modals: [] }
  const wx = {
    showModal(options) { calls.modals.push(options) },
    switchTab(options) { calls.tabs.push(options.url) },
    chooseMedia(options) { calls.choices.push(options) },
    getFileSystemManager() { return { readFile(options) { calls.reads.push(options) } } },
    request(options) {
      const task = { options, aborted: false, abort() { this.aborted = true } }
      calls.requests.push(task)
      return task
    },
    showToast(options) { calls.toasts.push(options) },
    getStorageSync(key) { return structuredClone(storage.get(key)) },
    removeStorageSync(key) { storage.delete(key) },
    setStorageSync(key, value) { storage.set(key, structuredClone(value)) },
  }
  const localRequire = createRequire(filename)
  const storeModule = { exports: {} }
  const storeFile = localRequire.resolve('../../store')
  new Function('module', 'wx', readFileSync(storeFile, 'utf8'))(storeModule, wx)
  const store = storeModule.exports
  const load = spec => spec.endsWith('/store') ? store : localRequire(spec)
  const openTab = name => {
    const js = path.resolve(__dirname, '../miniprogram/pages', name, 'index.js')
    let tab
    function register(definition) {
      tab = { ...definition, data: structuredClone(definition.data),
        setData(changes, callback) {
          for (const [key, value] of Object.entries(changes)) {
            const parts = key.split('.')
            const property = parts.pop()
            const parent = parts.reduce((object, part) => object[part], this.data)
            parent[property] = structuredClone(value)
          }
          callback?.()
        } }
    }
    new Function('Page', 'wx', 'require', readFileSync(js, 'utf8'))(register, wx, load)
    tab.onLoad?.({})
    tab.onShow?.()
    return tab
  }
  const page = openTab('observe')
  const choose = (source = 'album') => {
    page.choosePhoto(click({ source }))
    const choice = calls.choices.at(-1)
    assert.deepEqual(choice.sourceType, [source])
    return choice
  }
  const upload = (source = 'album') => {
    choose(source).success({ tempFiles: [{ tempFilePath: '/tmp/cat.jpg', size: 4 }] })
    const reader = calls.reads.at(-1)
    assert.equal(reader.filePath, '/tmp/cat.jpg')
    const bytes = Uint8Array.of(1, 0, 255, 4).buffer
    reader.success({ data: bytes })
    const task = calls.requests.at(-1)
    assert.match(task.options.url, /\/predict$/)
    assert.equal(task.options.method, 'POST')
    assert.deepEqual(task.options.data, bytes)
    return task
  }
  const respond = (task, data, statusCode = 200) => task.options.success({ statusCode, data })
  return { page, calls, choose, upload, respond, storage, store, openTab }
}

for (const [name, response, risk] of [
  ['pain detected', classified('pain'), 'high'],
  ['no pain detected', classified('no_pain'), 'low'],
  ['no face detected', { status: 'no_face_detected', faces: [] }, 'unknown'],
  ['low light', { status: 'poor_quality', faces: [{ issue: 'too_dark' }] }, 'unknown'],
]) {
  test(name, () => {
    const { page, upload, respond } = openPage()
    const task = upload('camera')
    assert.equal(page.data.phase, 'analyzing')
    respond(task, response)
    assert.equal(page.data.phase, 'result')
    assert.equal(page.data.result.status, response.status)
    assert.equal(page.data.result.risk, risk)
    assert.ok(page.data.result.title)
    assert.ok(page.data.result.detail)
  })
}

test('selecting an oversized image or dismissing the picker never uploads a file', () => {
  const { page, calls, choose } = openPage()
  choose().fail({ errMsg: 'chooseMedia:fail cancel' })
  assert.equal(page.data.phase, 'idle')
  assert.ok(!page.data.error)
  choose().success({ tempFiles: [{ tempFilePath: '/tmp/large.jpg', size: 16 * 1024 * 1024 }] })
  assert.equal(page.data.phase, 'idle')
  assert.equal(calls.reads.length, 0)
  assert.equal(calls.requests.length, 0)
  assert.match(page.data.error || calls.toasts.at(-1)?.title, /15/)
})

test('late callbacks from an aborted upload cannot overwrite the new observation', () => {
  const { page, upload, respond } = openPage()
  const old = upload()
  page.cancelAnalysis()
  assert.ok(old.aborted)
  const fresh = upload()
  respond(fresh, classified('no_pain'))
  respond(old, classified('pain'))
  old.options.fail({ errMsg: 'request:fail abort' })
  assert.equal(page.data.result.risk, 'low')
  assert.equal(page.data.phase, 'result')
})

test('a server error, timeout, or malformed response leaves the picker usable', () => {
  for (const fail of [
    task => task.options.success({ statusCode: 500, data: {} }),
    task => task.options.fail({ errMsg: 'request:fail timeout' }),
    task => task.options.success({ statusCode: 200, data: classified('unknown') }),
  ]) {
    const { page, upload, respond } = openPage()
    fail(upload())
    assert.equal(page.data.phase, 'idle')
    assert.ok(page.data.error)
    respond(upload(), classified('pain'))
    assert.equal(page.data.phase, 'result')
  }
})

test('saving a single observation carries user feedback into history', () => {
  const { page, calls, upload, respond, store } = openPage()
  respond(upload(), classified('pain'))
  page.setFeedback(click({ value: '基本符合' }))
  page.setVisit({ detail: { value: '2' } })
  page.saveResult()
  assert.equal(store.listRecords().length, 1)
  assert.equal(store.listRecords()[0].feedback, '基本符合')
  assert.equal(calls.tabs.at(-1), '/pages/history/index')
})

test('multiple faces remain individually identifiable and cannot be saved under one cat', () => {
  const { page, calls, upload, respond, store } = openPage()
  const response = {
    status: 'multiple_faces', image_size: [600, 300],
    faces: [
      { box: [0, 0, 200, 200], label: 'pain' },
      { box: [300, 20, 480, 220], label: 'no_pain' },
    ],
  }
  respond(upload(), response)
  assert.equal(page.data.phase, 'result')
  assert.equal(page.data.result.status, 'multiple_faces')
  assert.equal(page.data.result.faces.length, 2)
  page.saveResult()
  assert.deepEqual(store.listRecords(), [])
})

test('all observe-page WXML event handlers exist on its registered Page', () => {
  const { page } = openPage()
  const markup = readFileSync(filename.replace(/\.js$/, '.wxml'), 'utf8')
  const handlers = Array.from(markup.matchAll(/\b(?:bind|catch):?[a-z]+="([\w]+)"/g), match => match[1])
  assert.ok(handlers.length >= 4)
  for (const name of handlers) assert.equal(typeof page[name], 'function', name)
})

test('cancellation while reading local media prevents a later network upload', () => {
  const { page, calls, choose } = openPage()
  choose().success({ tempFiles: [{ tempFilePath: '/tmp/cat.jpg', size: 4 }] })
  const read = calls.reads.at(-1)
  page.cancelAnalysis()
  read.success({ data: new ArrayBuffer(4) })
  assert.equal(calls.requests.length, 0)
  assert.equal(page.data.phase, 'idle')
})

test('deleting all local data also invalidates a previous unsaved observation', () => {
  const { page, upload, respond, store } = openPage()
  respond(upload(), classified('pain'))
  store.clear()
  page.onShow()
  page.saveResult()
  assert.equal(page.data.phase, 'idle')
  assert.deepEqual(store.listRecords(), [])
})

test('failed device storage can be retried without losing the observation or duplicating it', () => {
  const { page, calls, store, upload, respond } = openPage()
  respond(upload(), classified('no_pain'))
  const save = store.saveRecord
  store.saveRecord = () => { throw new Error('quota exceeded') }
  page.saveResult()
  assert.equal(page.data.phase, 'result')
  assert.match(page.data.error, /保存/)
  assert.deepEqual(calls.tabs, [])
  store.saveRecord = save
  page.saveResult()
  page.saveResult()
  assert.equal(store.listRecords().length, 1)
  assert.equal(calls.tabs.length, 1)
})

test('profile is validated, persisted across launches, and privacy reset requires confirmation', () => {
  const { openTab, store, calls, storage } = openPage()
  const profile = openTab('profile')
  profile.save({ detail: { value: { name: ' ', weight: '4' } } })
  assert.match(calls.toasts.at(-1).title, /名称/)
  profile.save({ detail: { value: { name: ' 花花 ', weight: '31' } } })
  assert.match(calls.toasts.at(-1).title, /体重/)
  profile.birth({ detail: { value: '2020-05-01' } })
  profile.select({ ...click({ field: 'sex' }), detail: { value: '2' } })
  profile.save({ detail: { value: { name: ' 花花 ', weight: '4.5' } } })
  const recovered = openPage(storage).store.getProfile()
  assert.equal(recovered.name, '花花')
  assert.equal(recovered.sex, '女孩子')
  assert.equal(recovered.birth, '2020-05-01')
  profile.clear()
  calls.modals.at(-1).success({ confirm: false })
  assert.equal(store.getProfile().name, '花花')
  profile.clear()
  calls.modals.at(-1).success({ confirm: true })
  assert.notEqual(store.getProfile().id, recovered.id)
  assert.notEqual(store.getProfile().name, '花花')
})

test('history shows persisted observations, groups by period, filters, and deletes only the selected entry', () => {
  const { openTab, calls, store } = openPage()
  const now = Date.now()
  const recent = store.saveRecord({ risk: 'high', createdAt: new Date(now).toISOString() })
  const past = store.saveRecord({ risk: 'low', createdAt: new Date(now - 20 * 86400000).toISOString() })
  const history = openTab('history')
  assert.deepEqual(history.data.counts.map(entry => entry.count), [1, 0, 0])
  history.setRange({ detail: { value: '1' } })
  assert.deepEqual(history.data.counts.map(entry => entry.count), [1, 1, 0])
  history.setFilter({ detail: { value: '2' } })
  assert.deepEqual(history.data.rows.map(entry => entry.id), [past.id])
  history.remove(click({ id: past.id }))
  calls.modals.at(-1).success({ confirm: false })
  assert.equal(store.listRecords().length, 2)
  history.remove(click({ id: past.id }))
  calls.modals.at(-1).success({ confirm: true })
  assert.deepEqual(store.listRecords().map(entry => entry.id), [recent.id])
  assert.deepEqual(history.data.rows, [])
})
