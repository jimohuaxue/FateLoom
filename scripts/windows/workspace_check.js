// Loaded only by the disposable Electron test copies. All operations stay on loopback.
(async () => {
  const $ = selector => document.querySelector(selector)
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
  const wait = async (test, label) => {
    for (let i=0; i<300; i++) {
      if (await test()) return
      await pause(80)
    }
    throw Error('Timed out waiting for ' + label)
  }
  const fetchOK = async path => {
    const res = await fetch(path, { cache: 'no-store' })
    if (!res.ok) throw Error(`${path} returned ${res.status}`)
    return res
  }
  const json = async path => (await fetchOK(path)).json()
  const signal = async (phase, error='') => {
    const res = await fetch('/__workspace_check', { method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({ phase, error, browser:navigator.userAgent }) })
    if (!res.ok) throw Error('Test observer failed ' + res.status)
    const {round} = await res.json()
    return round
  }
  try {
    const state = await json('/__interruption')
    if (state.cases) {
      const { checkRecovery } = await import('/interruption_check.js')
      return await checkRecovery({ $, wait, pause, signal, json, state })
    }
    if (location.pathname === '/') {
      await wait(() => $('.hero-status-row')?.innerText.includes('SQLite') && $('.hero-logo')?.naturalWidth, 'SQLite homepage')
      if ((await json('/api/system/ready')).storage !== 'sqlite') throw Error('Missing SQLite')
      await signal('home')
      $('.settings-btn').click()
      await wait(() => $('.settings-drawer input'), 'settings')
      $('.drawer-close').click()
      const shelf = await json('/api/novel/project/list?summary=1')
      if (shelf.count !== 1 || shelf.data[0].name !== '渡口来信') throw Error('Unexpected fixture')
      const base = '/novel/' + shelf.data[0].project_id
      const {data} = await json('/api/novel/project/' + shelf.data[0].project_id + '/chapters')
      const chapters = Array.isArray(data) ? data : data.chapters
      if (chapters.length !== 1) throw Error('Missing chapter')
      location.assign(base + '/chapter/' + chapters[0].chapter_id + '/review')
    } else {
      const [, , book, , chapter] = location.pathname.split('/')
      const api = '/api/novel/chapter/' + chapter
      await wait(() => $('.draft-editor')?.value.includes('南岸') && !$('.draft-editor').disabled, 'chapter editor')
      const round = await signal('editor')
      const editor = $('.draft-editor')
      if (round && !editor.value.endsWith('第' + round + '次校样')) throw Error('Wrong text after reopen')
      editor.focus()
      const suffix = '\n第' + (round+1) + '次校样'
      for (const c of suffix) {
        editor.value += c
        editor.dispatchEvent(new Event('input', {bubbles:true}))
        await pause(70)
      }
      await wait(async () => (await json(api + '/draft')).data?.draft_text === editor.value, 'recovery draft')
      await signal('writing')
      $('.save-manuscript').click()
      await wait(async () => (await json(api)).data.draft_text === editor.value && !editor.disabled, 'persisted novel')
      if ((await json(api + '/draft')).data) throw Error('Draft not promoted')
      if ((await json(api + '/versions')).data.count < round+1) throw Error('Missing prior version')
      for (const format of ['txt','md']) {
        const result = await fetchOK('/api/novel/project/' + book + '/manuscript?format=' + format)
        const content = await result.text()
        if (!content.includes(editor.value) || !content.includes('渡口来信')) throw Error('Export mismatch ' + format)
      }
      await signal('done')
    }
  } catch (error) {
    await signal('failed', String(error).slice(0,180))
  }
})()
