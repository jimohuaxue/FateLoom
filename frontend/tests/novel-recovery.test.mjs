import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

// Simulate a lost acknowledgement at the transport boundary, never contacting
// a model. A retry of a generation POST could spend money a second time.
test('an ambiguous network failure never resubmits generation', async t => {
  const vite = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true },
    server: { middlewareMode: true, hmr: false, ws: false }, appType: 'custom' })
  t.after(() => vite.close())
  const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: () => 'zh' } })
  t.after(() => {
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage)
    else delete globalThis.localStorage
  })
  const api = await vite.ssrLoadModule('/src/api/novel.js')
  const { default: client } = await vite.ssrLoadModule('/src/api/index.js')
  const social = await vite.ssrLoadModule('/src/api/simulation.js')
  const sent = []
  const offline = new Error('acknowledgement lost')
  client.defaults.adapter = async config => {
    sent.push(config.url)
    throw offline
  }
  t.mock.method(console, 'error', () => {})
  t.mock.method(console, 'warn', () => {})
  const calls = [
    () => api.buildNovelGraph('p'), () => api.generateCharacters('p'),
    () => api.generateNarrativeConfig('p'), () => api.generateChapter({project_id: 'p'}),
    () => api.regenerateChapter('c'), () => api.chatWithChapterAgent({}),
    () => api.simulateBranch({}),
    () => social.createSimulation({}), () => social.prepareSimulation({}),
    () => social.startSimulation({}), () => social.interviewAgents({}),
  ]
  await Promise.all(calls.map(call => assert.rejects(call, e => e === offline)))
  assert.equal(new Set(sent).size, calls.length)
  assert.equal(sent.length, calls.length)
})
