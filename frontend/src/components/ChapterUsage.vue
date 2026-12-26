<template>
  <section class="chapter-usage">
    <details v-if="chapterId" class="meter">
      <summary>{{ t('usage.title') }} <span v-if="ledger?.calls">{{ t('usage.calls', {count: ledger.calls}) }}</span></summary>
      <button class="refresh" type="button" @click="readUsage">{{ t('usage.refresh') }}</button>
      <p v-if="readError" role="alert">{{ t('usage.failed') }}</p>
      <UsageSummary v-else-if="ledger" :data="ledger" />
      <p v-else>{{ t('common.loading') }}</p>
    </details>
    <p v-if="ledger?.over_budget" class="budget-message" role="status">{{ t('usage.over') }}</p>
    <details class="tariff" @toggle="openForm">
      <summary>{{ t('usage.pricing') }}</summary>
      <form v-if="form" @submit.prevent="save" @input="notice = ''">
        <fieldset :disabled="saving">
          <div class="options">
            <label>{{ t('usage.defaultModel') }}<input v-model.trim="form.default_model" maxlength="160" :placeholder="fallback || t('usage.global')"></label>
            <label>{{ t('usage.currency') }}<select v-model="form.currency"><option>CNY</option><option>USD</option></select></label>
            <label>{{ t('usage.budget') }}<input v-model.trim="form.budget" inputmode="decimal" pattern="[0-9]{1,9}(\.[0-9]{1,8})?" :placeholder="'—'"></label>
          </div>
          <p>{{ t('usage.unit') }}</p>
          <div class="price-rows">
            <div class="row head"><span v-for="label in ['phase','model','input','output']" :key="label">{{ t('usage.'+label) }}</span></div>
            <div v-for="key in stages" :key="key" class="row">
              <span>{{ t('usage.stage.'+key) }}</span>
              <input v-model.trim="form.stages[key].model" :aria-label="t('usage.stage.'+key)+' '+t('usage.model')" :placeholder="form.default_model || fallback || t('usage.inherit')" maxlength="160">
              <input v-for="type in ['input','output']" :key="type" v-model.trim="form.stages[key][type]" :aria-label="t('usage.stage.'+key)+' '+t('usage.'+type)" :placeholder="t('usage.unknown')" inputmode="decimal" pattern="[0-9]{1,9}(\.[0-9]{1,8})?">
            </div>
          </div>
          <label class="stream"><input type="checkbox" v-model="form.stream_usage"> {{ t('usage.stream') }}</label>
          <button type="submit">{{ t('usage.save') }}</button>
        </fieldset>
      </form>
      <p v-if="notice" role="status">{{ t('usage.' + notice) }}</p>
    </details>
  </section>
</template>

<script setup>
import {ref, watch} from 'vue'
import {useI18n} from 'vue-i18n'
import api from '../api/index'
import UsageSummary from './UsageSummary.vue'
const {t} = useI18n()
const props = defineProps({projectId: {type:String, required:true}, chapterId:String, revision:[String, Number]})
const stages = ['planning','simulation','writing','review','chat','branch']
const ledger = ref(null), readError = ref(false), form = ref(null), fallback = ref('')
const notice = ref(''), saving = ref(false)
let reading = 0
async function readUsage() {
  const id = ++reading
  readError.value = false
  if (!props.chapterId) return
  try {
    const {data} = await api.get(`/api/novel/chapter/${props.chapterId}/usage`)
    if (id === reading) ledger.value = data
  } catch {
    if (id === reading) readError.value = true
  }
}
watch(() => [props.chapterId, props.revision], ([cid], previous) => {
  if (cid !== previous?.[0]) ledger.value = null
  readUsage()
}, {immediate:true})
watch(() => props.projectId, () => { form.value = null; notice.value = ''; saving.value = false })
async function openForm(event) {
  if (!event.target.open || form.value || saving.value) return
  const pid = props.projectId
  notice.value = ''
  try {
    const {data} = await api.get(`/api/novel/project/${pid}/pricing`)
    if (pid !== props.projectId || form.value) return
    fallback.value = data.uses_default ? data.default_model : ''
    const rates = {}
    for (const key of stages) rates[key] = data.stages[key] || {model:'',input:'',output:''}
    form.value = {default_model:data.uses_default ? '' : data.default_model, budget:data.budget ?? '',
      stream_usage:data.stream_usage, currency:data.currency, stages:rates}
  } catch { if (pid === props.projectId) notice.value = 'failed' }
}
async function save() {
  if (!form.value || saving.value) return
  const pid = props.projectId
  saving.value = true
  notice.value = ''
  try {
    await api.put(`/api/novel/project/${pid}/pricing`, form.value)
    if (pid !== props.projectId) return
    notice.value = 'saved'
    await readUsage()
  } catch { if (pid === props.projectId) notice.value = 'failed' }
  finally { if (pid === props.projectId) saving.value = false }
}
</script>

<style scoped>
.chapter-usage{font-size:13px;color:inherit;border:1px solid #8884;border-radius:10px;margin:12px 0;flex:none;overflow-wrap:anywhere}
details{padding:12px 15px}details+details{border-top:1px solid #8883}summary{font-weight:600;cursor:pointer;line-height:1.5}summary span{font-weight:400;opacity:.72;margin-left:12px}
p{font-size:12px;line-height:1.65;margin:10px 0}.budget-message{margin:0 14px 8px;color:#9c4e15}
fieldset{padding:0;margin:12px 0 0;min-width:0;border:none}.options,.row{display:grid;align-items:center;gap:8px}.options{grid-template-columns:minmax(0,2fr) 72px minmax(0,1fr)}label{font-size:12px}.options label{display:grid;gap:6px}.row{grid-template-columns:1.2fr 2fr 1fr 1fr;margin-bottom:6px;min-width:360px}.head{font-size:11px;opacity:.75}.price-rows{overflow-x:auto}
input:not([type=checkbox]),select{width:100%;min-width:0;box-sizing:border-box;padding:7px 6px;border:1px solid #8886;border-radius:6px;background:transparent;color:inherit;font:inherit}option{color:#222;background:white}.stream{display:flex;align-items:center;gap:6px;margin:10px 0}
button{border:none;background:#295850;color:white;border-radius:6px;padding:8px 13px;cursor:pointer;font:inherit}button:disabled{opacity:.6}.refresh{margin-top:8px;float:right;background:transparent;padding:0;color:inherit;text-decoration:underline}.meter :deep(.usage-grid){clear:both;padding-top:8px}
</style>
