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
      if (round === 0) {
        const original = editor.value
        const quote = '南岸的渡船在薄暮里靠岸。'
        const revised = '南岸，渡船泊在夜色里。'
        if (!original.startsWith(quote)) throw Error('Wrong fixture')
        editor.focus()
        editor.setSelectionRange(0, quote.length)
        $('.rewrite .pick').click()
        await wait(() => $('.rewrite button.primary'), 'preview controls')
        $('.rewrite button.primary').click()
        await wait(() => $('.rewrite .pair input'), 'rewrite proposal')
        if (editor.value !== original) throw Error('Preview changed the manuscript')
        $('.rewrite .pair input').click()
        await pause(30)
        $('.rewrite button.primary').click()
        await wait(() => editor.value === revised + original.slice(quote.length), 'scoped rewrite')
        const exported = await fetchOK('/api/novel/project/' + book + '/manuscript?format=txt')
        if ((await exported.text()).includes(revised)) throw Error('Draft exported as saved text')
        $('.rewrite .bar button:last-of-type').click()
        await wait(() => editor.value === original, 'undo rewrite')
      }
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
      const facts = '/api/novel/project/' + book + '/continuity'
      if (round === 0) {
        const button = '.continuity .extract > button'
        await wait(() => $(button) && !$(button).disabled, 'memory controls')
        $(button).click()
        const review = '.continuity .extract article button'
        await wait(() => $(review), 'quoted candidate')
        if ((await json(facts)).data.entries.length) throw Error('Unexpected automatic adoption')
        $(review).click()
        await wait(() => $('.continuity form [type=submit]'), 'review candidate')
        $('.continuity form [type=submit]').click()
        await wait(async () => (await json(facts)).data.entries.length === 1, 'approved fact')
      }
      if ((await json(facts)).data.entries[0]?.value !== '南岸') throw Error('Missing approved fact')
      await signal('done')
    }
  } catch (error) {
    await signal('failed', String(error).slice(0,180))
  }
})()
