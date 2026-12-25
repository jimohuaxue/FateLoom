const { app, BrowserWindow, Menu, dialog, shell } = require('electron')
const { randomBytes } = require('node:crypto')
const { spawn } = require('node:child_process')
const { createInterface } = require('node:readline')
const fs = require('node:fs')
const path = require('node:path')

const packed = path.join(__dirname, '..', 'engine')
const installed = fs.existsSync(path.join(packed, 'runtime', 'python.exe'))
const root = installed ? packed : path.resolve(__dirname, '..')
const python = installed ? path.join(root, 'runtime', 'python.exe') : (process.env.FATELOOM_DEV_PYTHON || 'python3')
const base = process.env.LOCALAPPDATA || app.getPath('appData')
const data = installed ? path.join(base, 'FateLoom') : (process.env.FATELOOM_DATA_DIR || path.join(base, 'FateLoom-dev'))
const logDir = path.join(data, 'logs')
const logFile = path.join(logDir, 'desktop.log')
const icon = installed ? path.join(__dirname, 'mark.png') : path.join(root, 'frontend/public/fateloom-icon.png')
fs.mkdirSync(logDir, { recursive: true })
app.setName('FateLoom')
app.setPath('userData', path.join(data, 'window'))
if (process.platform === 'win32') app.setAppUserModelId('org.fateloom.desktop')
let win, server, timer, origin
let closing = false
let failed = false
function fail(message) {
  if (failed || closing) return
  failed = true
  dialog.showErrorBox('织命录 · FateLoom', `${message}\n\n启动日志位于 ${logFile}`)
  app.quit()
}
function stop() {
  if (closing) return
  closing = true
  clearTimeout(timer)
  if (server && server.exitCode === null) {
    server.stdin.end()
    const fallback = setTimeout(() => { if (server.exitCode === null) server.kill() }, 16000)
    fallback.unref()
  }
}
function openData() { shell.openPath(data).catch(() => {}) }
function menu() {
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    {label:'文件', submenu:[
      {label:'回到首页', accelerator:'Ctrl+Home', click:()=>{if (origin) win.loadURL(origin).catch(()=>{})}},
      {label:'打开作品文件夹',click:()=>shell.openPath(path.join(data,'uploads'))},
      {label:'打开数据目录',click:openData}, {type:'separator'}, {role:'quit',label:'退出'}]},
    {label:'编辑',submenu:[{role:'undo',label:'撤销'},{role:'redo',label:'重做'},{type:'separator'},
      {role:'cut',label:'剪切'},{role:'copy',label:'复制'},{role:'paste',label:'粘贴'},{role:'selectAll',label:'全选'}]},
    {label:'视图',submenu:[{role:'resetZoom',label:'实际大小'},{role:'zoomIn',label:'放大'},
      {role:'zoomOut',label:'缩小'},{type:'separator'},{role:'togglefullscreen',label:'全屏'}]},
    {label:'帮助',submenu:[{label:'使用说明',click:()=>shell.openPath(path.join(root,'使用说明.txt'))},
      {label:'打开日志文件夹',click:()=>shell.openPath(logDir)},
      {label:'关于织命录',click:()=>dialog.showMessageBox(win,{type:'info',icon,title:'关于织命录',message:`织命录 · FateLoom ${app.getVersion()}`,detail:'Windows x64 桌面版\n首次使用请在首页右上角的设置中填写模型地址、模型名称和 API Key。\n\nFateLoom Contributors · AGPL-3.0-only\nBased on MiroFish'})}]}
  ]))
}
async function launch() {
  fs.mkdirSync(path.join(data, 'uploads'), {recursive:true})
  menu()
  win = new BrowserWindow({width:1350, height:900, minWidth:920, minHeight:650, icon,
    backgroundColor:'#fff', title:'织命录 · FateLoom', show:false,
    webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false,webSecurity:true,webviewTag:false}})
  const wc=win.webContents
  wc.setWindowOpenHandler(()=>({action:'deny'}))
  wc.on('will-navigate',(event,url)=>{if (!origin || new URL(url).origin !== origin) event.preventDefault()})
  wc.session.setPermissionRequestHandler((_w,_p,done)=>done(false))
  await wc.session.setProxy({mode:'direct'})
  await win.loadFile(path.join(__dirname,'splash.html'))
  win.show()
  if (fs.existsSync(logFile) && fs.statSync(logFile).size > 2*1024*1024) fs.renameSync(logFile,logFile+'.old')
  const log = fs.openSync(logFile, 'a')
  const nonce = randomBytes(32).toString('hex')
  try {
    server=spawn(python,['-I','-B','-X','utf8','-u',path.join(root,'backend','window_server.py')],{
      windowsHide:true,cwd:data,env:{...process.env,FATELOOM_DATA_DIR:data},stdio:['pipe','pipe',log]})
  } finally {fs.closeSync(log)}
  server.once('error',()=>fail('无法启动随附的 Python 运行环境。请重新解压或安装完整程序。'))
  server.stdin.on('error',()=>fail('本地引擎连接中断。'))
  server.once('exit',()=>{clearTimeout(timer);if (!closing) fail('本地引擎已退出。请查看启动日志。')})
  timer=setTimeout(()=>fail('本地引擎启动超时。请检查安装文件是否完整。'),120000)
  const lines=createInterface({input:server.stdout})
  lines.on('line',line=>{
    const ready=/^READY (\d{1,5})$/.exec(line)
    if (!ready || origin || closing) return
    clearTimeout(timer)
    origin=`http://127.0.0.1:${Number(ready[1])}`
    wc.session.webRequest.onBeforeSendHeaders({urls:['http://*/*','https://*/*']},(details,cb)=>{
      if (new URL(details.url).origin !== origin) return cb({cancel:true})
      details.requestHeaders['X-FateLoom-Window']=nonce
      cb({requestHeaders:details.requestHeaders})
    })
    win.loadURL(origin+'/').catch(()=>fail('无法打开作品工作台。'))
  })
  server.stdin.write(nonce+'\n')
}
if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance',()=>{if (win && !win.isDestroyed()){if(win.isMinimized())win.restore();win.focus()}})
  app.on('window-all-closed',()=>app.quit())
  app.on('before-quit',event=>{
    if (!closing && server && server.exitCode===null && server.pid) {
      event.preventDefault()
      server.once('exit',()=>app.quit())
      stop()
    } else stop()
  })
  app.whenReady().then(launch).catch(e=>fail(`启动失败。${e.message}`))
}
