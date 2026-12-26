import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRenderer, createSSRApp, reactive, nextTick } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createServer } from 'vite'

const tick = () => new Promise(resolve => setImmediate(resolve))
const response = (version, entries = []) => ({ data: { success: true, data: { version, entries } } })
const earlier = { id: 'e1', kind: 'location', topic: '住处', value: '南岸', character: '江秋',
  chapter_id: 'one', chapter_number: 1, reveal_chapter: 1, source_revision: 'r1',
  status: 'confirmed', revision: 1, quote: '在南岸' }
const pending = { ...earlier, id: 'e2', chapter_id: 'two', chapter_number: 2, reveal_chapter: 2,
  value: '北岸', source_revision: 'r2', quote: '搬去北岸', status: 'pending', revision: 2,
  conflict: 'different', conflict_id: 'e1' }

test('the client template compiles and both languages expose the same continuity labels', async t => {
  const vite = await createServer({ optimizeDeps: { noDiscovery: true }, appType: 'custom',
    server: { middlewareMode: true, hmr: false, ws: false, open: false } })
  t.after(() => vite.close())
  const client = await vite.transformRequest('/src/components/ContinuityPanel.vue')
  assert.match(client.code, /render/)
  const keys = obj => Object.entries(obj).flatMap(([key, value]) => typeof value === 'string'
    ? [key] : keys(value).map(child => `${key}.${child}`)).sort()
  const [zh, en] = await Promise.all(['zh', 'en'].map(async locale => {
    const raw = await readFile(new URL(`../../locales/${locale}.json`, import.meta.url), 'utf8')
    return keys(JSON.parse(raw).continuity)
  }))
  assert.deepEqual(zh, en)
})

// Use the app's actual Axios interceptors, Vue lifecycle, translations and compiled template.
async function mountPanel(t, adapter) {
  const vite = await createServer({ optimizeDeps: { noDiscovery: true }, appType: 'custom',
    server: { middlewareMode: true, hmr: false, ws: false, open: false } })
  t.after(() => vite.close())
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', {configurable: true, value: { getItem: () => 'zh' }})
  t.after(() => previous ? Object.defineProperty(globalThis, 'localStorage', previous) : delete globalThis.localStorage)
  const { default: component } = await vite.ssrLoadModule('/src/components/ContinuityPanel.vue')
  const { default: i18n } = await vite.ssrLoadModule('/src/i18n/index.js')
  const { default: client } = await vite.ssrLoadModule('/src/api/index.js')
  client.defaults.adapter = adapter
  const props = reactive({ projectId: 'book', chapterId: 'two', revision: 'r2' })
  const events = []
  const noop = () => {}
  const renderer = createRenderer({ insert: noop, remove: noop, createElement: () => ({}),
    createText: () => ({}), createComment: () => ({}), patchProp: noop, parentNode: () => null,
    nextSibling: () => null, setElementText: noop, setText: noop })
  let panel, exposed
  const app = renderer.createApp({setup() {
    panel = component.setup(props, { expose: value => { exposed = value }, emit: (...args) => events.push(args) })
    return () => null
  }})
  app.provide(Symbol.for('v-scx'), {}).use(i18n).mount({})
  t.after(() => app.unmount())
  await tick()
  const render = () => renderToString(createSSRApp({...component, setup: () => panel}, props).use(i18n))
  return { panel, props, render, events, i18n, exposed }
}

test('the review navigation guard sees unfinished forms until cancellation or successful save', async t => {
  const { panel, exposed } = await mountPanel(t, async config => response(config.method === 'get' ? 0 : 1))
  assert.equal(exposed.editingFact.value, false)
  panel.begin()
  assert.equal(exposed.editingFact.value, true)
  panel.cancel()
  assert.equal(exposed.editingFact.value, false)
  panel.begin()
  Object.assign(panel.form.value, {character:'江秋', topic:'住处', value:'北岸', quote:'搬去北岸'})
  await panel.submit()
  assert.equal(exposed.editingFact.value, false)
})

test('locking the manuscript also blocks an already open form and review decisions', async t => {
  const methods = []
  const { panel, props } = await mountPanel(t, async config => {
    methods.push(config.method)
    return response(2, [earlier, pending])
  })
  panel.begin(pending)
  props.disabled = true
  await panel.submit()
  await panel.review(pending, 'accept')
  await panel.revoke(earlier)
  assert.deepEqual(methods, ['get'])
  assert.equal(panel.form.value.quote, pending.quote)
})

test('review shows both sources, emits exact jumps and submits one versioned decision', async t => {
  const writes = []
  const { panel, render, events, i18n } = await mountPanel(t, async config => {
    if (config.method === 'get') return response(2, [earlier, pending])
    writes.push([config.url, JSON.parse(config.data)])
    return response(3, [earlier, {...pending, status: 'ignored'}])
  })
  const zh = await render()
  assert.match(zh, /在南岸/)
  assert.match(zh, /搬去北岸/)
  assert.match(zh, /忽略/)
  i18n.global.locale.value = 'en'
  assert.match(await render(), /Accept/)
  panel.jump(earlier)
  panel.jump(pending)
  assert.deepEqual(events, [['jump', {chapterId:'one', quote:'在南岸'}], ['jump', {chapterId:'two', quote:'搬去北岸'}]])
  assert.equal(writes.length, 0)
  await Promise.all([panel.review(pending, 'ignore'), panel.review(pending, 'ignore')])
  assert.deepEqual(writes, [['/api/novel/project/book/continuity/e2/review', {version:2, decision:'ignore'}]])
  assert.doesNotMatch(await render(), /Accept/)
})

test('editing, advancing a clue and revoking are distinct explicit writes', async t => {
  const writes = []
  const { panel, render } = await mountPanel(t, async config => {
    if (config.method === 'get') return response(2, [earlier, pending])
    writes.push([config.method, config.url, JSON.parse(config.data)])
    return response(2 + writes.length, [earlier, pending])
  })
  panel.begin(pending)
  panel.form.value.value = '东岸'
  await panel.submit()
  assert.equal(writes[0][0], 'put')
  assert.equal(writes[0][1], '/api/novel/project/book/continuity/e2')
  assert.equal(writes[0][2].value, '东岸')
  assert.equal(writes[0][2].status, undefined)
  panel.begin({...earlier, kind: 'foreshadowing', stage: 'planted'}, true)
  assert.equal(panel.form.value.quote, '')
  assert.match(await render(), /回收/)
  Object.assign(panel.form.value, {stage:'developed', quote:'失针', value:'追寻失针'})
  await panel.submit()
  assert.deepEqual(writes[1], ['post', '/api/novel/project/book/continuity', {
    version:3, chapter_id:'two', source_revision:'r2', kind:'foreshadowing', stage:'developed',
    character:'江秋', topic:'住处', value:'追寻失针', quote:'失针', reveal_chapter:null,
  }])
  await panel.revoke(earlier)
  assert.deepEqual(writes[2], ['delete', '/api/novel/project/book/continuity/e1', {version:4}])
})

test('revision changes preserve form text, block stale submission and discard late cross-book reads', async t => {
  let resolveOld
  const waitOld = new Promise(resolve => {resolveOld = resolve})
  let reads = 0
  const { panel, props, render } = await mountPanel(t, async config => {
    assert.equal(config.method, 'get')
    if (++reads === 2) return waitOld
    return config.url.includes('/book/') ? response(1, [earlier]) : response(0)
  })
  panel.begin()
  panel.form.value.quote = '尚未提交的引文'
  props.revision = 'newer'
  await nextTick()
  await panel.submit()
  assert.equal(panel.form.value.quote, '尚未提交的引文')
  Object.assign(props, {projectId:'new', chapterId:'three', revision:'other'})
  await tick()
  resolveOld(response(2, [earlier, pending]))
  await tick()
  assert.equal(panel.form.value, null)
  assert.doesNotMatch(await render(), /江秋|尚未提交的引文/)
  assert.equal(reads, 3)
})

test('a failed save retains input and never silently rebases another editor’s changes', async t => {
  let writes = 0
  const { panel, render } = await mountPanel(t, async config => {
    if (config.method === 'get') return writes
      ? response(3, [{ ...pending, value:'另一位作者修改', revision:3 }]) : response(2, [pending])
    writes++
    throw Object.assign(new Error('conflict'), {response: {status:409, data:{error:'版本已变'}}})
  })
  t.mock.method(console, 'error', () => {})
  panel.begin(pending)
  panel.form.value.value = '作者输入'
  await panel.submit()
  assert.match(await render(), /版本已变/)
  await panel.load()
  assert.equal(panel.canRecheck.value, false)
  panel.recheck()
  await panel.submit()
  assert.equal(panel.form.value.value, '作者输入')
  assert.equal(writes, 1)
})

const suggestion = { chapter_id:'two', source_revision:'r2', character:'江秋', kind:'knowledge',
  topic:'住处', value:'北岸', quote:'搬去北岸' }
const clue = { ...suggestion, kind:'foreshadowing', topic:'失针', stage:'planted', value:'钟缺针', quote:'钟上少了一根针' }
const extracted = (...suggestions) => ({ data: { success:true, data:{suggestions} } })

test('only an explicit click extracts, and reviewing or ignoring a candidate never writes it', async t => {
  const posts = []
  const {panel, render, exposed, events, i18n} = await mountPanel(t, async config => {
    if (config.method === 'get') return response(2)
    posts.push([config.url, JSON.parse(config.data)])
    return config.url.endsWith('/suggest') ? extracted(suggestion, clue) : response(3)
  })
  await panel.load()
  assert.equal(posts.length, 0)
  assert.match(await render(), /费用/)
  await Promise.all([panel.suggest(), panel.suggest()])
  assert.deepEqual(posts, [['/api/novel/project/book/continuity/suggest', {chapter_id:'two', source_revision:'r2'}]])
  assert.deepEqual(events, [['metered']])
  const html = await render()
  assert.match(html, /搬去北岸/)
  assert.match(html, /钟上少了一根针/)
  assert.match(html, /候选/)
  i18n.global.locale.value = 'en'
  assert.match(await render(), /charge|cost/i)
  panel.dismiss(panel.suggestions.value[0])
  assert.doesNotMatch(await render(), /搬去北岸/)
  panel.adopt(panel.suggestions.value[0])
  assert.equal(exposed.editingFact.value, true)
  assert.equal(panel.form.value.stage, 'planted')
  panel.cancel()
  assert.equal(panel.suggestions.value.length, 1)
  panel.adopt(panel.suggestions.value[0])
  assert.equal(posts.length, 1)
  panel.form.value.value = '作者核对过的线索'
  await Promise.all([panel.submit(), panel.submit()])
  assert.deepEqual(posts.slice(1), [['/api/novel/project/book/continuity',
    {...clue, version:2, value:'作者核对过的线索', reveal_chapter:null}]])
  assert.equal(panel.suggestions.value.length, 0)
  assert.equal(exposed.editingFact.value, false)
})

test('late extraction, locked and dirty sources and invalid candidates cannot populate a form', async t => {
  let release, calls = 0
  const delayed = new Promise(resolve => { release = resolve })
  const {panel, props} = await mountPanel(t, async config => {
    if (config.method === 'get') return response(3)
    if (++calls === 1) return delayed
    return extracted(null, {...clue, version:99}, {...clue, chapter_id:'foreign'},
      {...clue, quote:' '}, {...clue, kind:'invalid'}, {...clue, stage:'wrong'}, suggestion)
  })
  props.unsaved = true
  await panel.suggest()
  props.unsaved = false
  props.disabled = true
  await panel.suggest()
  props.disabled = false
  assert.equal(calls, 0)
  const old = panel.suggest()
  await tick()
  props.revision = 'new'
  await tick()
  release(extracted(clue))
  await old
  assert.deepEqual(panel.suggestions.value, [])
  props.revision = 'r2'
  await tick()
  await panel.suggest()
  assert.deepEqual(panel.suggestions.value, [suggestion])
  panel.adopt(panel.suggestions.value[0])
  props.unsaved = true
  await panel.submit()
  assert.equal(calls, 2)
})

test('an ambiguous extraction failure never retries and does not break manual edits', async t => {
  t.mock.method(console, 'error', () => {})
  let calls = 0
  const {panel, events} = await mountPanel(t, async config => {
    if (config.method === 'get') return response(1)
    calls++
    throw new Error('timeout')
  })
  await Promise.all([panel.suggest(), panel.suggest()])
  assert.equal(calls, 1)
  assert.deepEqual(events, [['metered']])
  assert.ok(panel.error.value)
  panel.begin()
  assert.equal(panel.form.value.version, 1)
})
