<template>
  <section class="continuity" :aria-label="tr('title')" :aria-busy="busy">
    <header class="row">
      <h2>{{ tr('title') }}</h2>
      <button type="button" :disabled="busy" @click="load">{{ tr('refresh') }}</button>
      <button type="button" class="primary" :disabled="locked || !revision" @click="begin()">{{ tr('add') }}</button>
    </header>
    <p>{{ tr('intro') }}</p>
    <div class="extract">
      <button type="button" :disabled="cannotSuggest" @click="suggest">
        {{ tr(extracting ? 'suggesting' : 'suggest') }}
      </button>
      <p>{{ tr('suggestCost') }}</p>
      <p v-if="unsaved || !revision" class="warning">{{ tr('saveFirst') }}</p>
      <p v-if="noSuggestions" role="status">{{ tr('noSuggestions') }}</p>
      <template v-if="suggestions.length">
        <strong>{{ tr('tentative') }}</strong>
        <div class="records">
          <article v-for="(item, index) in suggestions" :key="index">
            <strong>{{ item.character }} · {{ tr(`kinds.${item.kind}`) }} · {{ item.topic }}</strong>
            <span v-if="item.stage"> · {{ tr(`stages.${item.stage}`) }}</span>
            <div class="detail">{{ item.value }}</div>
            <blockquote>{{ item.quote }}</blockquote>
            <div class="row">
              <button type="button" :disabled="cannotSuggest" @click="adopt(item)">{{ tr('adopt') }}</button>
              <button type="button" :disabled="locked" @click="dismiss(item)">{{ tr('ignore') }}</button>
            </div>
          </article>
        </div>
      </template>
    </div>
    <p v-if="error" class="warning" role="alert">{{ error }}</p>
    <form v-if="form" @submit.prevent="submit">
      <fieldset :disabled="busy || disabled">
        <legend>{{ editing ? tr('edit') : tr('add') }}</legend>
        <p v-if="editing">{{ tr('editHelp') }}</p>
        <p>{{ tr('guide') }}</p>
        <div class="fields">
          <label>{{ tr('character') }}<input v-model.trim="form.character" required maxlength="80"></label>
          <label>{{ tr('kind') }}
            <select v-model="form.kind">
              <option v-for="kind in kinds" :key="kind" :value="kind">{{ tr(`kinds.${kind}`) }}</option>
            </select>
          </label>
          <label>{{ tr('topic') }}<input v-model.trim="form.topic" required maxlength="120"></label>
          <label>{{ tr('reveal') }}<input v-model.number="form.reveal_chapter" type="number" min="1" step="1"></label>
          <label v-if="form.kind === 'foreshadowing'">{{ tr('stage') }}
            <select v-model="form.stage">
              <option v-for="stage in stages" :key="stage" :value="stage">{{ tr(`stages.${stage}`) }}</option>
            </select>
          </label>
        </div>
        <label>{{ tr('value') }}<textarea v-model="form.value" rows="2" required maxlength="300"></textarea></label>
        <label>{{ tr('quote') }}<textarea v-model="form.quote" rows="2" required maxlength="500"></textarea></label>
        <div v-if="outdated" class="row warning" role="alert">
          {{ tr(form.source_revision !== revision ? 'errors.sourceChanged' : 'errors.outdated') }}
          <button v-if="canRecheck" type="button" @click="recheck">{{ tr('recheck') }}</button>
        </div>
        <div class="row">
          <button class="primary" type="submit" :disabled="outdated || !revision || (adopting && unsaved)">{{ tr('confirm') }}</button>
          <button type="button" @click="cancel">{{ t('common.cancel') }}</button>
        </div>
      </fieldset>
    </form>
    <div v-if="entries.length" class="row filters">
      <input type="search" v-model="search" :placeholder="tr('search')" :aria-label="tr('search')">
      <select v-model="filter" :aria-label="tr('filter')">
        <option value="all">{{ tr('all') }}</option>
        <option value="chapter">{{ tr('chapter') }}</option>
        <option value="foreshadowing">{{ tr('kinds.foreshadowing') }}</option>
        <option v-for="state in statuses" :key="state" :value="state">{{ tr(`statuses.${state}`) }}</option>
      </select>
    </div>
    <p v-if="busy" role="status">{{ t('common.loading') }}</p>
    <p v-else-if="!visible.length && !error">{{ tr('empty') }}</p>
    <div class="records">
      <article v-for="entry in visible" :key="entry.id" :class="entry.status">
        <div class="row">
          <strong>{{ entry.character }} · {{ tr(`kinds.${entry.kind}`) }} · {{ entry.topic }}</strong>
          <span v-if="entry.stage">{{ tr(`stages.${entry.stage}`) }}</span>
          <span class="badge">{{ tr(`statuses.${entry.status}`) }}</span>
        </div>
        <div class="detail">{{ entry.value }}</div>
        <div class="row">
          <button type="button" class="link" :disabled="locked || entry.reason === 'missing'" @click="jump(entry)">
            {{ tr('source', { n: entry.chapter_number }) }}
          </button>
          <span>{{ tr('known', { n: entry.reveal_chapter }) }}</span>
        </div>
        <blockquote>{{ entry.quote }}</blockquote>
        <p v-if="entry.reason" class="warning">{{ tr(`errors.${entry.reason}`) }}</p>
        <template v-if="entry.status === 'pending'">
          <p class="warning">{{ tr(`conflicts.${entry.conflict}`) }}</p>
          <div v-if="byId[entry.conflict_id]" class="prior">
            {{ tr('prior') }} · {{ byId[entry.conflict_id].value }}
            <span v-if="byId[entry.conflict_id].stage"> · {{ tr(`stages.${byId[entry.conflict_id].stage}`) }}</span>
            <button type="button" class="link" :disabled="locked" @click="jump(byId[entry.conflict_id])">
              {{ tr('source', { n: byId[entry.conflict_id].chapter_number }) }}
            </button>
            <blockquote>{{ byId[entry.conflict_id].quote }}</blockquote>
          </div>
          <p>{{ tr('review') }}</p>
        </template>
        <div v-if="revoking === entry.id" class="row warning">
          {{ tr('confirmRevoke') }}
          <button type="button" :disabled="locked" @click="revoke(entry)">{{ t('common.confirm') }}</button>
          <button type="button" :disabled="locked" @click="revoking = ''">{{ t('common.cancel') }}</button>
        </div>
        <div v-else-if="entry.status !== 'revoked'" class="row">
          <template v-if="entry.status === 'pending'">
            <button type="button" class="primary" :disabled="locked" @click="review(entry, 'accept')">{{ tr('accept') }}</button>
            <button type="button" :disabled="locked" @click="review(entry, 'ignore')">{{ tr('ignore') }}</button>
          </template>
          <button v-if="entry.chapter_id === chapterId" type="button" :disabled="locked || !revision" @click="begin(entry)">{{ tr('edit') }}</button>
          <button v-if="entry.status === 'confirmed'" type="button" :disabled="locked || !revision" @click="begin(entry, true)">{{ tr('continue') }}</button>
          <button type="button" class="warning" :disabled="locked" @click="revoking = entry.id">{{ tr('revoke') }}</button>
        </div>
      </article>
    </div>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import service from '../api/index.js'

const props = defineProps({ projectId: String, chapterId: String, revision: String, disabled: Boolean, unsaved: Boolean })
const emit = defineEmits(['jump', 'metered'])
const { t } = useI18n()
const tr = (key, params) => t(`continuity.${key}`, params || {})
const kinds = ['knowledge', 'identity', 'alias', 'location', 'relationship', 'secret', 'event', 'foreshadowing']
const stages = ['planted', 'developed', 'resolved', 'abandoned']
const statuses = ['pending', 'stale', 'confirmed', 'ignored', 'revoked']
const entries = ref([])
const version = ref(null)
const busy = ref(false)
const error = ref('')
const form = ref(null)
const suggestions = ref([])
const noSuggestions = ref(false)
const extracting = ref(false)
const adopting = ref(null)
// NovelReviewView checks this before navigation, closing or replacing the manuscript.
defineExpose({ editingFact: computed(() => Boolean(form.value || extracting.value || suggestions.value.length)) })
const editing = ref(null)
const revoking = ref('')
const filter = ref('all')
const search = ref('')
const locked = computed(() => props.disabled || busy.value || !!form.value || version.value === null)
const cannotSuggest = computed(() => locked.value || props.unsaved || !props.revision)
const byId = computed(() => Object.fromEntries(entries.value.map(entry => [entry.id, entry])))
const visible = computed(() => {
  const query = search.value.trim().toLowerCase()
  return entries.value.filter(entry => {
    const matches = filter.value === 'all' || filter.value === entry.status || filter.value === entry.kind ||
      (filter.value === 'chapter' && entry.chapter_id === props.chapterId)
    return matches && [entry.character, entry.topic, entry.value].some(text => text.toLowerCase().includes(query))
  }).sort((a, b) => statuses.indexOf(a.status) - statuses.indexOf(b.status) ||
    b.reveal_chapter - a.reveal_chapter || b.revision - a.revision)
})
const outdated = computed(() => form.value && (form.value.version !== version.value || form.value.source_revision !== props.revision))
const canRecheck = computed(() => props.revision && version.value !== null &&
  (!editing.value || byId.value[editing.value.id]?.revision === editing.value.revision))

let sequence = 0
async function request(method, suffix = '', data) {
  if (!props.projectId || !props.chapterId) return
  if (method !== 'get' && (props.disabled || busy.value || version.value === null)) return
  const ticket = ++sequence
  const isExtraction = suffix === '/suggest'
  extracting.value = isExtraction
  busy.value = true
  error.value = ''
  revoking.value = ''
  try {
    const url = `/api/novel/project/${encodeURIComponent(props.projectId)}/continuity${suffix}`
    const response = await service.request({method, url, data})
    if (ticket !== sequence) return
    if (isExtraction) {
      if (props.disabled || props.unsaved) return
      if (!Array.isArray(response.data?.suggestions)) throw new Error('Invalid suggestions')
      suggestions.value = response.data.suggestions.slice(0, 8).filter(validSuggestion)
      noSuggestions.value = suggestions.value.length === 0
      return
    }
    entries.value = response.data.entries
    version.value = response.data.version
    if (method !== 'get') {
      if (form.value) {
        if (adopting.value) suggestions.value = suggestions.value.filter(item => item !== adopting.value)
        search.value = ''
        filter.value = 'all'
      }
      cancel()
    }
  } catch (err) {
    if (ticket !== sequence) return
    error.value = err.data?.error || tr(isExtraction ? 'errors.extractFailed' : 'errors.failed')
    if (!isExtraction && (method === 'get' || !err.status || err.status >= 500)) version.value = null
  } finally {
    if (ticket === sequence) {
      busy.value = false
      extracting.value = false
      if (isExtraction) emit('metered')
    }
  }
}
const load = () => request('get')
onMounted(load)
onBeforeUnmount(() => { sequence++ })
watch(() => [props.projectId, props.chapterId, props.revision], ([project, chapter], [oldProject, oldChapter]) => {
  suggestions.value = []
  noSuggestions.value = false
  if (project !== oldProject || chapter !== oldChapter) {
    sequence++
    busy.value = false
    entries.value = []
    version.value = null
    filter.value = 'all'
    search.value = ''
    cancel()
  }
  load()
})

function validSuggestion(item) {
  const fields = { character:80, topic:120, value:300, quote:500 }
  const allowed = ['chapter_id', 'source_revision', 'kind', 'stage', ...Object.keys(fields)]
  return item?.chapter_id === props.chapterId && item.source_revision === props.revision &&
    Object.keys(item).every(key => allowed.includes(key)) && kinds.includes(item.kind) &&
    (item.kind === 'foreshadowing' ? stages.includes(item.stage) : item.stage === undefined) &&
    Object.entries(fields).every(([key, max]) => typeof item[key] === 'string' && item[key].trim() && item[key].length <= max)
}
function suggest() {
  if (cannotSuggest.value) return
  return request('post', '/suggest', {chapter_id: props.chapterId, source_revision: props.revision})
}
function dismiss(item) {
  if (!locked.value) suggestions.value = suggestions.value.filter(candidate => candidate !== item)
}
function adopt(item) {
  if (cannotSuggest.value || !suggestions.value.includes(item) || !validSuggestion(item)) return
  begin()
  adopting.value = item
  Object.assign(form.value, item)
}

function begin(entry, advance = false) {
  if (locked.value || !props.revision) return
  error.value = ''
  revoking.value = ''
  editing.value = advance ? null : entry || null
  form.value = {
    version: version.value, chapter_id: props.chapterId, source_revision: props.revision,
    kind: entry?.kind || 'knowledge', character: entry?.character || '', topic: entry?.topic || '',
    value: editing.value?.value || '', quote: editing.value?.quote || '',
    reveal_chapter: editing.value?.reveal_chapter ?? null,
    stage: editing.value?.stage || (advance ? 'developed' : 'planted'),
  }
}
function cancel() {
  form.value = null
  adopting.value = null
  editing.value = null
  error.value = ''
}
function recheck() {
  if (!canRecheck.value) return
  form.value.version = version.value
  form.value.source_revision = props.revision
}
function submit() {
  if (!form.value || outdated.value || !props.revision || (adopting.value && props.unsaved)) return
  const data = { ...form.value }
  if (data.kind !== 'foreshadowing') delete data.stage
  if (data.reveal_chapter === '') data.reveal_chapter = null
  return editing.value ? request('put', `/${editing.value.id}`, data) : request('post', '', data)
}
function review(entry, decision) {
  return request('post', `/${entry.id}/review`, {version: version.value, decision})
}
function revoke(entry) {
  return request('delete', `/${entry.id}`, {version: version.value})
}
function jump(entry) {
  emit('jump', {chapterId: entry.chapter_id, quote: entry.quote})
}
</script>

<style scoped>
.continuity { margin: 24px 0; padding-block: 16px; border-block: 1px solid #eaeaea; font-size: 13px; color: #222; overflow-wrap: anywhere; }
h2 { font-size: 16px; margin: 0 auto 0 0; }
p { color: #525965; margin: 8px 0; line-height: 1.6; }
.row { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
button, input, textarea, select { box-sizing: border-box; border: 1px solid #ccd1d7; border-radius: 5px; padding: 7px 10px; background: white; color: inherit; font: inherit; max-width: 100%; min-width: 0; }
button { cursor: pointer; font-weight: 550; }
button:hover:enabled { border-color: #354155; }
button:disabled { opacity: .55; cursor: not-allowed; }
.primary { background: #192231; border-color: #192231; color: white; }
.link { color: #215997; text-decoration: underline; padding: 3px 0; background: transparent; border: 0; }
.warning { color: #943710; }
fieldset, article { border: 1px solid #dce1e8; border-radius: 7px; padding: 12px; margin: 8px 0; min-width: 0; }
fieldset { background: #f7f9fb; }
legend, label { font-weight: 600; }
.fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(200px, 100%), 1fr)); gap: 0 12px; }
label { display: grid; gap: 5px; margin-bottom: 10px; }
label > * { font-weight: 400; }
textarea { resize: vertical; width: 100%; }
.filters input { flex: 1 1 200px; }
.extract { margin: 12px 0; padding: 12px; border-radius: 7px; background: #f4f7fb; }
.extract article { background: white; }
.records { max-height: 480px; overflow: auto; }
.badge { margin-left: auto; padding: 2px 8px; border-radius: 4px; background: #edf1f6; font-size: 12px; }
.pending, .stale { border-left: 3px solid #c66a20; }
.pending .badge, .stale .badge { background: #fff0da; color: #843a0a; }
.detail { margin-top: 6px; white-space: pre-wrap; }
blockquote { margin: 6px 0 10px; padding: 7px 12px; border-left: 2px solid #bac5d2; background: #f6f8fa; white-space: pre-wrap; line-height: 1.6; }
.prior { padding-left: 12px; }
</style>