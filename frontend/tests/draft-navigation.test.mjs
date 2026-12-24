import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { createRenderer, h } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'

// Mount the actual router guards without a browser. The renderer only hosts the
// component lifecycle, not its template. Delay a real Axios adapter invocation.
test('leaving a review waits for edits typed during the first save', async t => {
  const vite = await createServer({ optimizeDeps: { noDiscovery: true },
    server: { middlewareMode: true, hmr: false, ws: false, open: false }, appType: 'custom' })
  t.after(() => vite.close())
  const cleanup = []
  t.after(() => cleanup.reverse().forEach(fn => fn()))
  for (const [name, value] of Object.entries({
    localStorage: { getItem: () => 'zh' }, window: Object.assign(new EventTarget(), {performance}),
  })) {
    const prior = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { configurable: true, value })
    cleanup.push(() => prior ? Object.defineProperty(globalThis, name, prior) : delete globalThis[name])
  }
  const { default: review } = await vite.ssrLoadModule('/src/views/NovelReviewView.vue')
  const { default: i18n } = await vite.ssrLoadModule('/src/i18n/index.js')
  const { default: client } = await vite.ssrLoadModule('/src/api/index.js')
  const writes = []
  let release, started
  const firstWrite = new Promise(resolve => { started = resolve })
  const ack = new Promise(resolve => { release = resolve })
  client.defaults.adapter = async config => {
    if (config.method === 'put') {
      writes.push(JSON.parse(config.data))
      if (writes.length === 1) { started(); await ack }
      return { data: { success: true, data: { saved_at: `stamp-${writes.length}` } } }
    }
    const data = config.url.endsWith('/draft') ? null : {updated_at:'original', draft_text:'before'}
    return { data: {success: true, data} }
  }
  const noop = () => {}
  const renderer = createRenderer({ insert: noop, remove: noop, createElement: () => ({}),
    createText: () => ({}), createComment: () => ({}), patchProp: noop, parentNode: () => null,
    nextSibling: () => null, setElementText: noop, setText: noop })
  let editor
  const page = { setup() { editor = review.setup({}, { expose: noop }); return () => null } }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    {path: '/:projectId/:chapterId', component: page}, {path: '/', component: {render: () => null}},
  ] })
  await router.push('/book/one')
  const app = renderer.createApp({render: () => h(RouterView)})
  app.provide(Symbol.for('v-scx'), {}).use(i18n).use(router).mount({})
  cleanup.push(() => app.unmount())
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(editor.loading.value, false)
  editor.editableDraftText.value = 'first'
  editor.onEdit()
  const leaving = router.push('/')
  await firstWrite
  editor.editableDraftText.value = 'final sentence'
  editor.onEdit()
  release()
  await leaving
  assert.equal(router.currentRoute.value.path, '/')
  assert.deepEqual(writes.map(w => [w.draft_text, w.saved_at]), [['first', null], ['final sentence', 'stamp-1']])
})
