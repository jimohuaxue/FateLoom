import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { createRenderer, createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'

// Mount the actual router guards without a browser. The renderer only hosts the
// component lifecycle, not its template. Delay a real Axios adapter invocation.
async function mountEditor(t, adapter) {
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
  client.defaults.adapter = adapter
  const noop = () => {}
  const renderer = createRenderer({ insert: noop, remove: noop, createElement: () => ({}),
    createText: () => ({}), createComment: () => ({}), patchProp: noop, parentNode: () => null,
    nextSibling: () => null, setElementText: noop, setText: noop })
  let editor
  const page = { setup() { editor = review.setup({}, { expose: noop }); return () => null } }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    {path: '/:projectId/:chapterId', name:'NovelReview', component: page}, {path: '/', component: {render: () => null}},
  ] })
  await router.push('/book/one')
  const app = renderer.createApp({render: () => h(RouterView)})
  app.provide(Symbol.for('v-scx'), {}).use(i18n).use(router).mount({})
  cleanup.push(() => app.unmount())
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(editor.loading.value, false)
  const render = () => renderToString(createSSRApp({...review, setup: () => editor}).use(i18n))
  return { editor, router, render }
}

test('leaving a review waits for edits typed during the first save', async t => {
  const writes = []
  let release, started
  const firstWrite = new Promise(resolve => { started = resolve })
  const ack = new Promise(resolve => { release = resolve })
  const { editor, router } = await mountEditor(t, async config => {
    if (config.method === 'put') {
      writes.push(JSON.parse(config.data))
      if (writes.length === 1) { started(); await ack }
      return { data: { success: true, data: { saved_at: `stamp-${writes.length}` } } }
    }
    const data = config.url.endsWith('/draft') ? null : {updated_at:'original', draft_text:'before'}
    return { data: {success: true, data} }
  })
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

test('regeneration confirms the displayed revision only once', async t => {
  const posts = []
  const {editor} = await mountEditor(t, async config => {
    if (config.method === 'post') {
      posts.push(JSON.parse(config.data))
      return {data: {success: true, data: {task_id:'job'}}}
    }
    const data = config.url.endsWith('/draft') ? null : {updated_at:'seen', draft_text:'旧稿'}
    return {data: {success: true, data}}
  })
  editor.regenerateCurrentChapter()
  assert.equal(posts.length, 0)
  await Promise.all([editor.confirmDialog.value.onConfirm(), editor.confirmDialog.value.onConfirm()])
  assert.deepEqual(posts.map(body => body.base_updated_at), ['seen'])
})


test('a failed task discovered after reopening releases the editor and reloads its revision', async t => {
  t.mock.timers.enable({apis:['setInterval', 'setTimeout']})
  let polls = 0
  const {editor} = await mountEditor(t, async config => {
    assert.equal(config.method, 'get')
    if (config.url.endsWith('/task/old')) {
      polls++
      return {data:{success:true, data:{status:'failed', error:'Task was interrupted by backend restart'}}}
    }
    const data = config.url.endsWith('/draft') ? null : {
      updated_at: polls ? 'recovered' : 'busy', draft_text:'作者原稿',
      generation_task_id: polls ? null : 'old', status: polls ? 'failed' : 'generating',
      generation_failure: polls ? 'interrupted' : null,
    }
    return {data:{success:true, data}}
  })
  assert.equal(editor.editorLocked.value, true)
  t.mock.timers.tick(2000)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(polls, 1)
  assert.equal(editor.editorLocked.value, false)
  assert.equal(editor.chapterData.value.updated_at, 'recovered')
  assert.equal(editor.editableDraftText.value, '作者原稿')
  assert.equal(editor.regenerateTaskId.value, '')
})


test('an unknown submission outcome requires a status refresh and never a blind retry', async t => {
  let posts = 0
  const {editor} = await mountEditor(t, async config => {
    if (config.method === 'post') {
      posts++
      return {data:{success:true, data:{}}}
    }
    const data = config.url.endsWith('/draft') ? null : {updated_at:'seen', draft_text:'原文'}
    return {data:{success:true, data}}
  })
  editor.regenerateCurrentChapter()
  await editor.confirmDialog.value.onConfirm()
  assert.equal(editor.regeneratingChapter.value, false)
  assert.equal(editor.editorLocked.value, true)
  await editor.confirmDialog.value.onConfirm()
  assert.equal(posts, 1)
  await editor.reloadGeneration()
  assert.equal(editor.editorLocked.value, false)
  assert.equal(editor.editableDraftText.value, '原文')
  assert.equal(posts, 1)
})


test('a late generation response cannot attach a task to another chapter', async t => {
  let started, finish
  const sent = new Promise(resolve => { started = resolve })
  const response = new Promise(resolve => { finish = resolve })
  const {editor, router} = await mountEditor(t, async config => {
    if (config.method === 'post') {
      started()
      await response
      return {data:{success:true, data:{task_id:'from-one'}}}
    }
    const data = config.url.endsWith('/draft') ? null : {updated_at:'seen', draft_text:config.url}
    return {data:{success:true, data}}
  })
  editor.regenerateCurrentChapter()
  const pending = editor.confirmDialog.value.onConfirm()
  await sent
  await router.push('/book/two')
  finish()
  await pending
  assert.equal(editor.editableDraftText.value, '/api/novel/chapter/two')
  assert.equal(editor.regenerateTaskId.value, '')
  assert.equal(editor.editorLocked.value, false)
})


test('status checks are serial and stop after three misses until a read-only refresh', async t => {
  t.mock.timers.enable({apis:['setInterval', 'setTimeout']})
  let polls = 0, release
  const gate = new Promise(resolve => { release = resolve })
  const {editor} = await mountEditor(t, async config => {
    assert.equal(config.method, 'get')
    if (config.url.endsWith('/task/old')) {
      polls++
      await gate
      return {data:{success:true, data:null}}
    }
    const data = config.url.endsWith('/draft') ? null : {
      updated_at:'seen', draft_text:'原文', generation_task_id: polls ? null : 'old',
    }
    return {data:{success:true, data}}
  })
  const advance = async () => {
    t.mock.timers.tick(10000)
    await new Promise(resolve => setImmediate(resolve))
  }
  await advance()
  assert.equal(polls, 1)
  release()
  await new Promise(resolve => setImmediate(resolve))
  for (let i = 0; i < 4; i++) await advance()
  assert.equal(polls, 3)
  assert.equal(editor.refreshRequired.value, true)
  assert.equal(editor.regeneratingChapter.value, false)
  await editor.reloadGeneration()
  assert.equal(editor.editorLocked.value, false)
})


test('a delayed reload after a failed generation cannot overwrite the next chapter', async t => {
  t.mock.timers.enable({apis:['setInterval', 'setTimeout']})
  let reads = 0, release
  const delayed = new Promise(resolve => { release = resolve })
  const turn = () => new Promise(resolve => setImmediate(resolve))
  const {editor, router} = await mountEditor(t, async config => {
    const ok = data => ({data:{success:true, data}})
    if (config.url.endsWith('/task/first')) return ok({status:'failed'})
    if (config.url.endsWith('/draft')) return ok(null)
    if (config.url.endsWith('/chapter/one')) {
      if (++reads === 1) return ok({generation_task_id:'first', draft_text:'旧章'})
      await delayed
      return ok({status:'failed', draft_text:'过时的第一章'})
    }
    return ok({draft_text:'第二章'})
  })
  t.mock.timers.tick(2000)
  await turn()
  assert.equal(reads, 2)
  await router.push('/book/two')
  editor.editableDraftText.value = '第二章刚键入的一句'
  editor.onEdit()
  release()
  await turn()
  assert.equal(editor.editableDraftText.value, '第二章刚键入的一句')
  assert.equal(editor.dirty.value, true)
})


test('old version and checkpoint reads cannot replace the new chapter history', async t => {
  let release, delay = false
  const gate = new Promise(resolve => {release = resolve})
  const {editor, router} = await mountEditor(t, async config => {
    const id = config.url.includes('/one/') ? 'one' : 'two'
    if (delay && id === 'one') await gate
    const data = config.url.endsWith('/draft') ? null : {
      versions:[{version_id:id}], checkpoints:[{checkpoint_id:id}], diff:id,
    }
    return {data:{success:true, data}}
  })
  delay = true
  const pending = [editor.loadChapterVersions(), editor.loadCheckpointHistory(),
    editor.loadVersionDiff('one'), editor.loadCheckpointDiff(), editor.loadCheckpointDiffById('one')]
  await new Promise(resolve => setImmediate(resolve))
  await router.push('/book/two')
  release()
  await Promise.all(pending)
  assert.equal(editor.chapterVersions.value[0].version_id, 'two')
  assert.equal(editor.checkpointHistory.value[0].checkpoint_id, 'two')
  assert.equal(editor.checkpointDiff.value, 'two')
  assert.equal(editor.versionDiff.value, '')
})

test('in-flight generation locks the narrative inputs and their update handler', async t => {
  const {editor, render} = await mountEditor(t, async config => {
    const data = config.url.endsWith('/draft') ? null : {
      updated_at: 'busy', generation_task_id: 'pending',
      narrative_state_update: {
        character_states: [{name: '林光', current_goal: '找信', current_emotion: '焦急'}],
        foreshadowing: [{description: '信封'}], timeline: ['清晨'], reader_known_facts: ['信丢了'],
      },
    }
    return {data: {success: true, data}}
  })
  assert.equal(editor.editorLocked.value, true)
  const fields = (await render()).match(/<(?:input|textarea)\b[^>]*class="(?:detail-input|timeline-editor)[^>]*>/g)
  assert.equal(fields.length, 5)
  for (const field of fields) assert.match(field, /\bdisabled\b/)
  editor.updateNarrativeField(['character_states', 0, 'current_goal'], '归还信件')
  assert.equal(editor.editableNarrativeState.value.character_states[0].current_goal, '找信')
})

test('a failed task cannot leave the diff for A attached to selected version B', async t => {
  t.mock.timers.enable({apis:['setInterval', 'setTimeout']})
  let failed = false, release
  const gate = new Promise(resolve => { release = resolve })
  const {editor} = await mountEditor(t, async config => {
    const ok = data => ({data:{success:true, data}})
    if (config.url.endsWith('/task/busy')) { failed = true; return ok({status:'failed'}) }
    if (config.url.endsWith('/draft')) return ok(null)
    if (config.url.endsWith('/versions')) return ok({versions:[{version_id:'A'}, {version_id:'B'}]})
    if (config.url.endsWith('/version/A/diff')) return ok({diff:'diff-A'})
    if (config.url.endsWith('/version/B/diff')) { await gate; return ok({diff:'diff-B'}) }
    return ok({generation_task_id: failed ? null : 'busy', draft_text:'原稿'})
  })
  await editor.loadVersionDiff('A')
  assert.equal(editor.versionDiff.value, 'diff-A')
  const pending = editor.loadVersionDiff('B')
  t.mock.timers.tick(2000)
  await new Promise(resolve => setImmediate(resolve))
  release()
  await pending
  assert.equal(failed, true)
  assert.equal(editor.versionDiff.value, '')
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, false)
})

async function mountVersionEditor(t, diff = id => `diff-${id}`, chapter = {}) {
  const writes = []
  const mounted = await mountEditor(t, async config => {
    const ok = data => ({data: {success: true, data}})
    if (config.url.endsWith('/draft')) return ok(null)
    if (config.url.endsWith('/versions')) return ok({versions: [{version_id: 'A'}, {version_id: 'B'}]})
    const version = config.url.match(/\/version\/(.+)\/diff$/)
    if (version) return ok({diff: await diff(version[1])})
    if (config.method !== 'get') writes.push({url: config.url, body: config.data && JSON.parse(config.data)})
    return ok({updated_at: `v${writes.length}`, draft_text: '原稿', ...chapter})
  })
  return {...mounted, writes}
}

test('unsubmitted narrative edits block replacement until locally reset or explicitly confirmed', async t => {
  const {editor, writes} = await mountVersionEditor(t, undefined, {
    narrative_state_update: {character_states: [{current_goal: '找信'}]},
  })
  const goal = ['character_states', 0, 'current_goal']
  await editor.loadVersionDiff('A')
  editor.regenerateCurrentChapter()
  const regenerate = editor.confirmDialog.value.onConfirm
  editor.confirmDialog.value.open = false
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, true)
  const restore = editor.confirmDialog.value.onConfirm
  editor.confirmDialog.value.open = false

  editor.updateNarrativeField(goal, '归还信件')
  assert.equal(editor.dirty.value, false)
  editor.regenerateCurrentChapter()
  assert.equal(editor.confirmDialog.value.open, false)
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, false)
  await regenerate()
  await restore()
  assert.deepEqual(writes, [])
  assert.equal(editor.editableNarrativeState.value.character_states[0].current_goal, '归还信件')

  editor.resetNarrativeEdits()
  assert.equal(editor.editableNarrativeState.value.character_states[0].current_goal, '找信')
  editor.regenerateCurrentChapter()
  assert.equal(editor.confirmDialog.value.open, true)
  editor.confirmDialog.value.open = false
  assert.deepEqual(writes, [])
  editor.updateNarrativeField(goal, '新目标')
  editor.editableDraftText.value = '新正文'
  editor.onEdit()
  await editor.saveChapterEdits()
  assert.equal(writes[0].body.draft_text, '新正文')
  assert.equal('narrative_state_update' in writes[0].body, false)
  await editor.confirmWriteBack()
  assert.equal(writes[1].url, '/api/novel/chapter/one/confirm-state')
  assert.equal(writes[1].body.narrative_state.character_states[0].current_goal, '新目标')
})

test('clearing the only timeline keeps the local reset available', async t => {
  const {editor, render} = await mountVersionEditor(t, undefined, {narrative_state_update: {timeline: ['清晨']}})
  editor.updateNarrativeField(['timeline'], '')
  assert.equal((await render()).includes('撤销叙事状态修改'), true)
  editor.resetNarrativeEdits()
  assert.deepEqual(editor.editableNarrativeState.value.timeline, ['清晨'])
  assert.equal((await render()).includes('撤销叙事状态修改'), false)
})

test('local narrative edits survive cancelled navigation and block checkpoint rollback', async t => {
  const {editor, router, writes} = await mountVersionEditor(t, undefined, {
    narrative_state_update: {character_states: [{current_goal: '找信'}]},
    narrative_state_checkpoint: {before: 'checkpoint.json'},
  })
  const prompts = []
  window.confirm = message => { prompts.push(message); return false }
  editor.updateNarrativeField(['character_states', 0, 'current_goal'], '把信带回去')
  const close = new Event('beforeunload', {cancelable: true})
  window.dispatchEvent(close)
  assert.equal(close.defaultPrevented, true)
  await editor.rollbackState()
  assert.equal(editor.confirmDialog.value.open, false)
  await router.push('/book/two')
  await router.push('/')
  assert.equal(router.currentRoute.value.path, '/book/one')
  assert.equal(prompts.length, 2)
  assert.equal(editor.editableNarrativeState.value.character_states[0].current_goal, '把信带回去')
  assert.deepEqual(writes, [])
  editor.resetNarrativeEdits()
  await router.push('/book/two')
  assert.equal(router.currentRoute.value.path, '/book/two')
})

test('only the latest version preview can finish an A → B → A selection', async t => {
  const replies = []
  const {editor} = await mountVersionEditor(t, () => new Promise(resolve => replies.push(resolve)))
  const first = editor.loadVersionDiff('A')
  const second = editor.loadVersionDiff('B')
  const last = editor.loadVersionDiff('A')
  await new Promise(resolve => setImmediate(resolve))
  replies[1]('diff-B')
  await second
  assert.equal(editor.versionDiffLoading.value, true)
  assert.equal(editor.versionDiff.value, '')
  replies[2]('new-A')
  await last
  replies[0]('old-A')
  await first
  assert.equal(editor.selectedVersionId.value, 'A')
  assert.equal(editor.versionDiff.value, 'new-A')
  assert.equal(editor.versionDiffLoading.value, false)
})

test('restore requires a successful preview, including a valid empty diff', async t => {
  const {editor, writes} = await mountVersionEditor(t, id => id === 'A' ? '' : null)
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, false)
  await editor.loadVersionDiff('A')
  const pending = editor.loadVersionDiff('B')
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, false)
  await pending
  assert.ok(editor.versionError.value)
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, false)
  await editor.loadVersionDiff('A')
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, true)
  const confirm = editor.confirmDialog.value.onConfirm
  await Promise.all([confirm(), confirm()])
  assert.deepEqual(writes.map(w => w.url), ['/api/novel/chapter/one/version/A/restore'])
})

test('a pending preview cannot repopulate a diff after a manuscript save', async t => {
  let release
  const delayed = new Promise(resolve => { release = resolve })
  const {editor} = await mountVersionEditor(t, id => id === 'A' ? 'diff-A' : delayed)
  await editor.loadVersionDiff('A')
  const pending = editor.loadVersionDiff('B')
  assert.equal(editor.versionDiff.value, '')
  editor.editableDraftText.value = '新正文'
  editor.onEdit()
  await editor.saveChapterEdits()
  release('outdated')
  await pending
  assert.equal(editor.dirty.value, false)
  assert.equal(editor.versionDiff.value, '')
  editor.restoreSelectedVersion()
  assert.equal(editor.confirmDialog.value.open, false)
})

test('a restore confirmation belongs to the exact preview and chapter', async t => {
  const {editor, router, writes} = await mountVersionEditor(t)
  await editor.loadVersionDiff('A')
  editor.restoreSelectedVersion()
  const confirm = editor.confirmDialog.value.onConfirm
  await editor.loadVersionDiff('B')
  await confirm()
  await editor.loadVersionDiff('A')
  await confirm()
  await router.push('/book/two')
  await editor.loadVersionDiff('A')
  await confirm()
  assert.deepEqual(writes, [])
})

test('saving a new revision invalidates open restore and regeneration confirmations', async t => {
  const {editor, writes} = await mountVersionEditor(t)
  await editor.loadVersionDiff('A')
  editor.restoreSelectedVersion()
  const restore = editor.confirmDialog.value.onConfirm
  editor.regenerateCurrentChapter()
  const regenerate = editor.confirmDialog.value.onConfirm
  editor.editableDraftText.value = '新正文'
  editor.onEdit()
  await editor.saveChapterEdits()
  await editor.loadVersionDiff('A')
  await restore()
  await regenerate()
  assert.deepEqual(writes.map(w => w.url), ['/api/novel/chapter/one'])
})

test('a full reload retires confirmations even when the revision stays the same', async t => {
  const {editor, writes} = await mountVersionEditor(t)
  editor.regenerateCurrentChapter()
  const regenerate = editor.confirmDialog.value.onConfirm
  await editor.loadData()
  assert.equal(editor.confirmDialog.value.open, false)
  await regenerate()
  assert.deepEqual(writes, [])
})

test('a late restore cannot reload a different chapter over fresh edits', async t => {
  let release
  const delayed = new Promise(resolve => { release = resolve })
  const {editor, router} = await mountEditor(t, async config => {
    if (config.url.endsWith('/version/A/restore')) await delayed
    const data = config.url.endsWith('/draft') ? null : {diff: 'diff-A', draft_text: '原稿'}
    return {data: {success: true, data}}
  })
  await editor.loadVersionDiff('A')
  editor.restoreSelectedVersion()
  const pending = editor.confirmDialog.value.onConfirm()
  await router.push('/book/two')
  assert.equal(editor.editorLocked.value, false)
  editor.editableDraftText.value = '新正文'
  editor.onEdit()
  release()
  await pending
  assert.equal(editor.editableDraftText.value, '新正文')
  assert.equal(editor.dirty.value, true)
})

test('jumping to evidence selects only the exact source quote in the correct chapter', async t => {
  const {editor,router} = await mountEditor(t, async config => {
    assert.equal(config.method, 'get')
    const data = config.url.endsWith('/draft') ? null : {draft_text:'渡口来信，钟上少了一根针。'}
    return {data:{success:true, data}}
  })
  const selected = []
  const input = {value:editor.editableDraftText.value,focus(){},scrollIntoView(){},
    setSelectionRange(a,b){ selected.push(this.value.slice(a,b)) }}
  editor.manuscriptInput.value = input
  await editor.jumpToSource({chapterId:'one',quote:'钟上少了一根针'})
  assert.deepEqual(selected,['钟上少了一根针'])
  await editor.jumpToSource({chapterId:'one',quote:'段落已删'})
  assert.ok(editor.sourceWarning.value)
  assert.equal(router.currentRoute.value.path, '/book/one')
  assert.deepEqual(selected,['钟上少了一根针'])
  await editor.jumpToSource({chapterId:'two',quote:'渡口来信'})
  assert.equal(router.currentRoute.value.path, '/book/two')
  assert.deepEqual(selected,['钟上少了一根针','渡口来信'])
  assert.equal(editor.sourceWarning.value,'')
})

test('unfinished continuity forms survive cancelled chapter navigation and prevent replacement', async t => {
  const {editor,router} = await mountEditor(t, async config => {
    assert.equal(config.method, 'get')
    const data = config.url.endsWith('/draft') ? null : {updated_at:'saved', draft_text:'渡口来信'}
    return {data:{success:true, data}}
  })
  editor.continuityPanel.value = {editingFact:true}
  window.confirm = () => false
  const close = new Event('beforeunload',{cancelable:true})
  window.dispatchEvent(close)
  assert.ok(close.defaultPrevented)
  await router.push('/book/two')
  assert.equal(router.currentRoute.value.path,'/book/one')
  assert.ok(editor.replacementBlocked.value)
  window.confirm = () => true
  await router.push('/book/two')
  assert.equal(router.currentRoute.value.path,'/book/two')
})


const prose = '🌊旧事。\r\n  雨落。\r\n\r\n\t灯亮。\r\n旧事。'
async function rewriteEditor(t, response) {
  const writes = []
  const page = await mountEditor(t, async config => {
    if (config.method === 'post') {
      writes.push(JSON.parse(config.data))
      assert.equal(config.url, '/api/novel/chapter/one/rewrite')
      if (response) await response()
      return {data:{success:true,data:{paragraphs:['斜雨细密。','一盏灯亮起。']}}}
    }
    if (config.method === 'put') {
      writes.push(JSON.parse(config.data))
      return {data:{success:true,data:{saved_at:'stamped'}}}
    }
    const data = config.url.endsWith('/draft') ? null : {updated_at:'r1',draft_text:prose}
    return {data:{success:true,data}}
  })
  const shown = prose.replaceAll('\r\n','\n')
  page.editor.manuscriptInput.value = {value:shown,selectionStart:shown.indexOf('雨落'),selectionEnd:shown.lastIndexOf('。\n')+1}
  return {...page,writes,tool:page.editor.rewrite}
}

test('rewrite previews preserve CRLF, emoji, spacing, unticked lines and undo before save', async t => {
  const {editor, tool, writes} = await rewriteEditor(t)
  tool.open()
  assert.equal(writes.length,0)
  await Promise.all([tool.request(),tool.request()])
  assert.equal(writes.length,1)
  assert.equal(writes[0].selection,'雨落。\r\n\r\n\t灯亮。')
  assert.equal(writes[0].start, Array.from(prose.split('雨落')[0]).length)
  assert.equal(editor.editableDraftText.value, prose)
  assert.equal(editor.dirty.value,false)
  tool.lines[1].use = true
  tool.apply()
  assert.equal(editor.editableDraftText.value,prose.replace('灯亮。','一盏灯亮起。'))
  assert.equal(editor.dirty.value,true)
  tool.undo()
  assert.equal(editor.editableDraftText.value, prose)
  await editor.flushDraft()
  assert.equal(writes.at(-1).draft_text,prose)
})

test('IME, typing during a rewrite and chapter switching retire proposals without overwriting', async t => {
  let release, started
  const gate=new Promise(r=>{release=r}), calling=new Promise(r=>{started=r})
  const {tool,editor,router,writes}=await rewriteEditor(t,async()=>{started(); await gate})
  tool.composing=true
  tool.open()
  await tool.request()
  assert.equal(writes.length,0)
  tool.composing=false
  tool.open()
  const pending=tool.request()
  await calling
  editor.editableDraftText.value+='新句'
  editor.onEdit()
  release()
  await pending
  tool.apply()
  assert.equal(editor.editableDraftText.value,prose+'新句')
  assert.equal(tool.lines.length,0)
  await router.push('/book/two')
  tool.undo()
  assert.equal(editor.editableDraftText.value,prose)
  assert.equal(tool.lines.length,0)
})

test('rewrite flushes a dirty draft and receives no automatic retries after a network error',async t=>{
  const {tool,editor,writes}=await rewriteEditor(t,async()=>{throw Error('Network Error')})
  editor.onEdit()
  tool.open()
  await tool.request()
  assert.equal(writes.length,2)
  assert.equal(writes[1].draft_saved_at,'stamped')
  assert.ok(tool.error)
  assert.equal(editor.editableDraftText.value,prose)
  assert.equal(tool.lines.length,0)
})


test('an incomplete review is visible above the manuscript and never shown as passed', async t => {
  const {editor,render} = await mountEditor(t, async config => {
    const data = config.url.endsWith('/draft') ? null : {updated_at:'saved',draft_text:'潮声',
      incomplete_steps:['narrative_state_update','timeline_check'],timeline_check:{status:'incomplete',passed:false}}
    return {data:{success:true, data}}
  })
  assert.equal(editor.riskLabel(editor.chapterData.value.timeline_check),'未完成')
  assert.match(await render(),/正文已保留[^<]*叙事状态[^<]*时间线/)
  assert.equal(editor.riskLabel({}),'未完成')
  assert.equal(editor.checkSummary({}),'未取得有效结果，请手动复核。')
})


test('a missed length target shows the actual current character count', async t=>{
  const {editor,render}=await mountEditor(t,async config=>{
    const data=config.url.endsWith('/draft')?null:{draft_text:'稿'.repeat(1904),updated_at:'v',length_adjustment:{target_range:[800,1000],applied:true}}
    return {data:{success:true,data}}
  })
  assert.match(await render(),/1904[^<]*800[^<]*1000/)
  editor.editableDraftText.value='潮'.repeat(850)
  assert.doesNotMatch(await render(),/800–1000/)
})
