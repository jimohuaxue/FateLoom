// Run with Electron against a clean test data folder, outside of the installed application.
const {app, BrowserWindow} = require('electron')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
if (!process.env.FATELOOM_UI_CHECK) throw Error('Set a disposable FATELOOM_UI_CHECK directory')
const testDir = fs.mkdtempSync(path.join(process.env.FATELOOM_UI_CHECK, 'ui-'))
process.env.FATELOOM_DATA_DIR = testDir
app.setPath('userData', testDir)
require('../../desktop/main.cjs')
async function check() {
  let w
  for (let i = 0; i < 240; i++) {
    w = BrowserWindow.getAllWindows()[0]
    if (w && w.webContents.getURL().startsWith('http://127.0.0.1:') && !w.webContents.isLoading()) break
    await pause(250)
  }
  assert(w)
  const read = source => w.webContents.executeJavaScript(source)
  await pause(800)
  const name = await read(`document.querySelector('.nav-brand')?.textContent.trim()`)
  assert.equal(name, '织命录')
  assert.equal(await read(`typeof window.require`), 'undefined')
  assert.equal(await read(`fetch('/api/novel/project/list').then(r=>r.json()).then(r=>r.count)`), 0)
  fs.writeFileSync(path.join(testDir, 'home.png'), (await w.webContents.capturePage()).toPNG())
  console.log('WINDOW',name,'width',w.getBounds().width,'color',await read(`getComputedStyle(document.querySelector('.navbar')).backgroundColor`))
  assert(await read(`document.querySelector('.hero-status-row').innerText.includes('SQLite')`))
  assert(await read(`getComputedStyle(document.querySelector('.navbar')).backgroundColor!=='rgba(0, 0, 0, 0)'`))
  await read(`document.querySelector('.configure-model').click()`)
  await pause(700)
  assert(await read(`!!document.querySelector('.settings-drawer input')`))
  await read(`document.querySelector('.drawer-close').click()`)
  await pause(400)
  assert(await read(`Array.from(document.querySelectorAll('button')).some(b=>{if (b.textContent.includes('小说') && !b.textContent.includes('历史')){b.click();return true}return false})`))
  await pause(500)
  assert(await read(`!!document.querySelector('.novel-text-input')`))
  console.log('PASS desktop settings and novel workspace',testDir)
  w.close()
}
app.whenReady().then(check).catch(e=>{console.error(e);app.on('will-quit',()=>{process.exitCode=1});app.quit()})
