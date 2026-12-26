// A disposable packaged copy uses the normal Vue routes and actual retry buttons.
export async function checkRecovery({ $, wait, pause, signal, json, state }) {
  const { cases, first } = state
  const check = (ok, label) => { if (!ok) throw Error(label) }
  const counters = async count => {
    const { calls, posts } = await json('/__interruption')
    const expected = cases.slice(0, count).map(item => item.endpoint)
    check(calls === count && JSON.stringify(posts) === JSON.stringify(expected),
      `Expected ${count} confirmed retries, saw ${calls} model calls and ${posts.length} submissions`)
  }
  if (location.pathname === '/') {
    await wait(() => $('.hero-status-row')?.innerText.includes('SQLite'), 'startup')
    if (first) {
      await counters(4)
      for (const item of cases) {
        const { data } = await json('/api/graph/task/' + item.task)
        check(data.status === 'processing', 'Worker not running at exit')
        if (item.stage === 'characters') check(data.progress === 50, 'Expected 50%')
      }
      return signal('armed')
    }
    await counters(0)
    return location.assign(cases[0].page)
  }
  const index = cases.findIndex(item => item.page === location.pathname)
  check(index >= 0, 'Wrong recovery route')
  const item = cases[index]
  const chapter = item.stage === 'chapter'
  const api = '/api/novel/chapter/' + item.chapter
  const checkNarrativeFields = locked => {
    const fields = document.querySelectorAll('.writeback-section input, .writeback-section textarea')
    check(fields.length === 5 && [...fields].every(field => field.matches(':disabled') === locked),
      `Narrative fields should be ${locked ? 'locked' : 'editable'}`)
    check([...fields].some(field => field.value === '找信'), 'Lost character goal')
  }
  if (chapter) {
    await wait(() => $('.draft-editor') && !$('.draft-editor').disabled, 'reopened editor')
    check($('.draft-editor').value === '渡船离岸时，林光还站在雨里。', 'Missing original')
    check($('.review-header-block [role=alert]')?.innerText.includes('上次退出'), 'Missing chapter warning')
    const { data } = await json(api)
    check(data.generation_failure === 'interrupted' && !data.generation_task_id, 'Stale chapter task')
    check((await json(api + '/versions')).data.count === 1, 'Missing snapshot')
    checkNarrativeFields(false)
    $('.save-manuscript + .danger-btn').click()
    await wait(() => $('.confirm-btn.primary'), 'regeneration confirmation')
  } else {
    await wait(() => $('.recovery-panel[role=alert]'), 'interrupted ' + item.stage)
    const labels = {graph: '重新构建图谱', characters: '重新生成角色卡', config: '重新生成叙事配置'}
    check($('.recovery-panel').innerText.includes('上次退出'), 'Missing interruption reason')
    check($('.recovery-actions button').innerText.trim() === labels[item.stage], 'Incorrect retry label')
    const { data } = await json('/api/novel/project/' + item.project)
    check(data.task_failure?.stage === item.stage && data.characters[0].name === '林光', 'Lost cards or stage')
  }
  const old = (await json('/api/graph/task/' + item.task)).data
  check(old.status === 'failed' && old.progress === 0, 'Stale task progress')
  await pause(250)
  await counters(index)
  const retry = $(chapter ? '.confirm-btn.primary' : '.recovery-actions button')
  check(!retry.disabled && retry.getClientRects().length, 'Retry not visible')
  retry.click()
  await wait(async () => (await json('/__interruption')).calls >= index + 1, 'retry ' + item.stage)
  await counters(index + 1)
  if (!chapter) return location.assign(cases[index + 1].page)
  checkNarrativeFields(true)
  const { data } = await json(api)
  check(data.generation_task_id && data.generation_task_id !== item.task, 'Missing new task')
  check(data.draft_text === '渡船离岸时，林光还站在雨里。', 'Retry overwrote original')
  check((await json(item.draft)).data.draft_text === '第二章的暂存稿，尚未采纳。', 'Lost recovery draft')
  await signal('recovered')
}
