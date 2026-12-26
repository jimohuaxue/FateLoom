import test from 'node:test'
import assert from 'node:assert/strict'
import {createServer} from 'vite'
import {createSSRApp, h} from 'vue'
import {renderToString} from 'vue/server-renderer'

test('usage distinguishes unknown, zero, partial totals and an exceeded chapter budget', async t => {
  const server = await createServer({optimizeDeps:{noDiscovery:true},server:{middlewareMode:true,hmr:false,ws:false,open:false},appType:'custom'})
  t.after(() => server.close())
  const prior = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', {configurable:true, value:{getItem:()=>'zh'}})
  t.after(() => prior ? Object.defineProperty(globalThis, 'localStorage', prior) : delete globalThis.localStorage)
  const {default: component} = await server.ssrLoadModule('/src/components/UsageSummary.vue')
  const {default: i18n} = await server.ssrLoadModule('/src/i18n/index.js')
  const render = data => renderToString(createSSRApp({render:()=>h(component,{data})}).use(i18n))
  const sample = {calls:2, input:null, output:0, budget:'2', currency:'CNY', over_budget:true,
    totals:{CNY:'2.45',USD:'0.1'}, unknown:1, rows:[{id:'test',stage:'writing',operation:'regenerate',
      model:'paper',input:null,output:0,at:'2026-01-01T00:00:00Z',retry:true,cost:null,status:'failed'}]}
  const html = await render(sample)
  for (const label of ['未知','CNY 2.45','USD 0.1','已达到','输入','输出','重试','paper','待核实']) assert.ok(html.includes(label), label)
  assert.ok(!html.includes('NaN'))
  const allUnknown = await render({...sample,over_budget:false,totals:{},unknown:2})
  assert.ok(!allUnknown.includes('CNY 0'))
  const empty = await render({calls:0,rows:[]})
  assert.ok(empty.includes('暂无记录'))
})
