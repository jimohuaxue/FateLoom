<template>
  <div class="main-view">
    <header class="app-header">
      <div class="header-left">
        <div class="brand" @click="router.push('/')">织命录</div>
      </div>
      <div class="header-center">
        <div class="view-switcher">
          <button 
            v-for="mode in ['graph', 'split', 'workbench']" 
            :key="mode"
            class="switch-btn"
            :class="{ active: viewMode === mode }"
            @click="viewMode = mode"
          >
            {{ { graph: $t('main.layoutGraph'), split: $t('main.layoutSplit'), workbench: $t('main.layoutWorkbench') }[mode] }}
          </button>
        </div>
      </div>
      <div class="header-right">
        <LanguageSwitcher />
        <div class="step-divider"></div>
        <div class="workflow-step">
          <span class="step-num">Step 3/5</span>
          <span class="step-name">{{ $t('novel.step3.chapterGeneration') }}</span>
        </div>
        <div class="step-divider"></div>
        <span class="status-indicator" :class="statusClass">
          <span class="dot"></span>
          {{ statusText }}
        </span>
      </div>
    </header>

    <main class="content-area">
      <div class="panel-wrapper left" :style="leftPanelStyle">
        <GraphPanel 
          v-if="graphData"
          :graphData="graphData"
          :loading="graphLoading"
          :currentPhase="3"
          @refresh="refreshGraph"
          @toggle-maximize="toggleMaximize('graph')"
        />
      </div>

      <div class="panel-wrapper right" :style="rightPanelStyle">
        <div class="chapter-gen-panel">
          <div v-if="!chapterData && libraryChapters.length" class="chapter-gen-start">
            <section class="chapter-shelf">
              <div class="shelf-head">
                <strong>{{ t('novel.recovery.chapterList') }} · {{ libraryChapters.length }}</strong>
                <span>{{ t('novel.recovery.download') }}</span>
                <button v-for="format in ['txt','md']" :key="format" type="button" :disabled="exporting || !hasText" @click="downloadBook(format)">{{ format.toUpperCase() }}</button>
              </div>
              <div v-if="exportError" class="form-error" role="alert">{{ exportError }}</div>
              <nav :aria-label="t('novel.recovery.chapterList')" class="shelf-rows">
                <button v-for="item in libraryChapters" :key="item.chapter_id" @click="reviewItem(item)">
                  <span>{{ t('novel.recovery.chapter', {n:item.chapter_number}) }}</span>
                  <strong>{{ item.title || t('novel.recovery.untitled') }}</strong>
                  <small v-if="item.status === 'failed'" class="unfinished">{{ t('novel.recovery.unfinished') }}</small>
                  <small v-else>{{ t('novel.recovery.wordCount', {n: item.word_count || 0}) }}</small>
                  <span aria-hidden="true">→</span>
                </button>
              </nav>
            </section>
          </div>
          <div v-if="!isGenerating && !chapterData" class="chapter-gen-start">
            <h2>{{ $t('novel.step3.chapterGeneration') }}</h2>
            <p class="chapter-desc">{{ $t('novel.step3.startGeneratingChapter') }}</p>
            
            <div class="chapter-params">
              <div class="param-group">
                <label>{{ $t('novel.home.genreLabel') }}</label>
                <span class="param-value">{{ projectData?.genre || '-' }}</span>
              </div>
              <div class="param-group">
                <label>{{ $t('novel.step3.chapterNumber') }}</label>
                <input v-model.number="chapterNumber" type="number" min="1" class="param-input" />
              </div>
              <div class="param-group">
                <label>{{ $t('novel.step3.targetWords') }}</label>
                <input v-model.number="targetWordCount" type="number" min="500" max="10000" step="500" class="param-input" />
              </div>
              <div class="param-group">
                <label for="passage-recall">{{ recallLabels.label }}</label>
                <select id="passage-recall" v-model.number="recallChars" class="param-input">
                  <option :value="0">{{ recallLabels.off }}</option>
                  <option v-for="size in [450, 900, 1800, 2400]" :key="size" :value="size">{{ size }}</option>
                </select>
              </div>
            </div>

            <div class="chapter-request-section">
              <h3>{{ $t('novel.step3.chapterRequestOptional') }}</h3>
              <button v-if="!recommendation" class="btn-secondary tiny-btn request-recommendation" :disabled="recommending" @click="loadRecommendation">
                {{ recommending ? t('common.loading') : t('novel.step3.nextChapterRecommendation') }}
              </button>
              <div v-if="recommendation" class="recommendation-card">
                <div class="recommendation-head">
                  <div>
                    <div class="recommendation-kicker">{{ $t('novel.step3.nextChapterRecommendation') }}</div>
                    <h4>{{ recommendation.title_hint || `第 ${recommendation.chapter_number || chapterNumber} 章` }}</h4>
                    <p>{{ recommendation.reason || $t('novel.step3.recommendationDesc') }}</p>
                  </div>
                  <button class="btn-secondary tiny-btn" @click="applyRecommendation">
                    {{ $t('novel.step3.applyRecommendation') }}
                  </button>
                </div>
                <div class="recommendation-grid">
                  <div v-for="item in recommendationPreview" :key="item.label" class="recommendation-item">
                    <span>{{ item.label }}</span>
                    <strong>{{ item.value || '-' }}</strong>
                  </div>
                </div>
                <div v-if="recommendation.creative_angle" class="recommendation-angle">
                  <span>{{ $t('novel.step3.recommendationAngle') }}</span>
                  <p>{{ recommendation.creative_angle }}</p>
                </div>
              </div>
              <textarea 
                v-model="chapterGoalText" 
                class="request-input"
                :placeholder="$t('novel.step3.chapterGoalPlaceholder')"
                rows="4"
              ></textarea>

              <div class="chapter-request-grid">
                <input v-model="appearingCharactersText" class="request-input" :placeholder="$t('novel.step3.appearingCharactersPlaceholder')" />
                <input v-model="locationText" class="request-input" :placeholder="$t('novel.step3.locationPlaceholder')" />
                <input v-model="emotionalTargetText" class="request-input" :placeholder="$t('novel.step3.emotionalTargetPlaceholder')" />
                <input v-model="conflictTypeText" class="request-input" :placeholder="$t('novel.step3.conflictTypePlaceholder')" />
                <textarea v-model="requiredEventsText" class="request-input" rows="3" :placeholder="$t('novel.step3.requiredEventsPlaceholder')"></textarea>
                <textarea v-model="secretsToRevealText" class="request-input" rows="3" :placeholder="$t('novel.step3.secretsToRevealPlaceholder')"></textarea>
                <textarea v-model="secretsToHideText" class="request-input" rows="3" :placeholder="$t('novel.step3.secretsToHidePlaceholder')"></textarea>
                <textarea v-model="foreshadowingToAddText" class="request-input" rows="3" :placeholder="$t('novel.step3.foreshadowingToAddPlaceholder')"></textarea>
                <textarea v-model="foreshadowingToPayoffText" class="request-input" rows="3" :placeholder="$t('novel.step3.foreshadowingToPayoffPlaceholder')"></textarea>
                <input v-model="endingHookText" class="request-input" :placeholder="$t('novel.step3.endingHookPlaceholder')" />
              </div>
            </div>

            <ChapterUsage :project-id="currentProjectId" />
            <div class="primary-actions">
              <button 
                class="btn-primary" 
                @click="startChapterGeneration"
                :disabled="isSubmitting"
              >
                {{ isSubmitting ? '...' : $t('novel.step3.startGeneratingChapter') }}
              </button>
              <button class="btn-secondary" @click="runConsistencyCheck" :disabled="checkingConsistency">
                {{ checkingConsistency ? '...' : $t('novel.step4.batchConsistencyCheck') }}
              </button>
              <button class="btn-secondary" @click="goToStyleController">
                文风控制器
              </button>
              <button class="btn-secondary" @click="goToCheckpointOverview">
                {{ $t('novel.step4.checkpointOverview') }}
              </button>
            </div>

            <div v-if="consistencyResult" class="consistency-card" :class="consistencyResult.status">
              <div class="consistency-title">
                {{ $t('novel.step4.batchConsistencyReport') }} · {{ consistencyResult.continuity_score }}/100
              </div>
              <div v-if="consistencyResult.issues?.length" class="consistency-issues">
                <div v-for="(issue, idx) in consistencyResult.issues.slice(0, 6)" :key="idx" class="consistency-issue">
                  <strong>{{ issue.level }}</strong> · Chapter {{ issue.chapter_number || '-' }} · {{ issue.message }}
                </div>
              </div>
              <div v-else class="consistency-clean">{{ $t('novel.step4.consistencyClean') }}</div>
            </div>

            <div v-if="formError" class="form-error">{{ formError }}</div>
          </div>

          <div v-else-if="isGenerating" class="chapter-gen-progress">
            <h2>{{ progressMessage || $t('novel.step3.generatingChapter', { number: chapterNumber }) }}</h2>
            <button v-if="reconnectNeeded" class="btn-secondary" @click="reconnect">{{ t('novel.recovery.reconnect') }}</button>
            <div v-else class="progress-bar-container">
              <div class="progress-bar" :style="{ width: progress + '%' }"></div>
            </div>
            <p v-if="!reconnectNeeded" class="progress-text">{{ progress }}%</p>
            <div v-if="progressDetail && !reconnectNeeded" class="progress-detail">
              <span class="stage-name">{{ progressDetail.current_stage_name || progressDetail.current_stage }}</span>
              <span v-if="progressDetail.current_item" class="stage-item">{{ progressDetail.item_description || progressDetail.current_item }}</span>
            </div>
          </div>

          <div v-else-if="chapterData" class="chapter-gen-result">
            <h2>{{ $t('novel.step3.chapterGenerated', { number: chapterNumber }) }}</h2>
            <div class="chapter-result-actions">
              <button class="btn-primary" @click="goToReview">
                {{ $t('novel.step3.goToReview') }}
              </button>
              <button class="btn-secondary" @click="generateNextChapter">
                {{ $t('novel.step3.generateNextChapter') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import GraphPanel from '../components/GraphPanel.vue'
import ChapterUsage from '../components/ChapterUsage.vue'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import { getNovelProject, getGraphData, listChapters, getNextChapterRecommendation } from '../api/novel'
import { generateChapter, getChapter, checkProjectChapterConsistency, getManuscript } from '../api/novel'
import { getTaskStatus } from '../api/graph'

const route = useRoute()
const router = useRouter()
const { t, locale } = useI18n()

const recallChars = ref(900)
const recallTranslations = {
  zh: { label: '前文摘录上限（字符/次）', off: '关闭' },
  en: { label: 'Earlier excerpts (characters per prompt)', off: 'Off' },
  es: { label: 'Fragmentos anteriores (caracteres por solicitud)', off: 'Desactivar' },
  fr: { label: 'Extraits précédents (caractères par requête)', off: 'Désactivé' },
  pt: { label: 'Trechos anteriores (caracteres por solicitação)', off: 'Desativar' },
  ru: { label: 'Прошлые главы (символов на запрос)', off: 'Выкл.' },
  de: { label: 'Frühere Auszüge (Zeichen pro Anfrage)', off: 'Aus' },
}
const recallLabels = computed(() => recallTranslations[locale.value] || recallTranslations.en)

const currentProjectId = ref(route.params.projectId)
const projectData = ref(null)
const graphData = ref(null)
const graphLoading = ref(false)
const viewMode = ref('split')
const chapterNumber = ref(1)
const targetWordCount = ref(3000)
const chapterGoalText = ref('')
const appearingCharactersText = ref('')
const locationText = ref('')
const emotionalTargetText = ref('')
const conflictTypeText = ref('')
const requiredEventsText = ref('')
const secretsToRevealText = ref('')
const secretsToHideText = ref('')
const foreshadowingToAddText = ref('')
const foreshadowingToPayoffText = ref('')
const endingHookText = ref('')
const isGenerating = ref(false)
const isSubmitting = ref(false)
const checkingConsistency = ref(false)
const consistencyResult = ref(null)
const progress = ref(0)
const progressMessage = ref('')
const progressDetail = ref(null)
const chapterData = ref(null)
const currentChapterId = ref(null)
const currentTaskId = ref(null)
const formError = ref('')
const systemLogs = ref([])
const recommendation = ref(null)
const libraryChapters = ref([])
const exportError = ref('')
const exporting = ref(false)
const recommending = ref(false)
const hasText = computed(() => libraryChapters.value.some(c => (c.draft_text ?? c.draft ?? '').trim()))
function reviewItem(item) {
  router.push({name:'NovelReview', params:{projectId:currentProjectId.value,chapterId:item.chapter_id}})
}
async function downloadBook(format) {
  if (exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    const blob = await getManuscript(currentProjectId.value, format)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    const name = (projectData.value.name || 'FateLoom').replace(/[\\/:*?"<>|]/g,'_').slice(0,80)
    link.download = `${name}.${format}`
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch (e) { exportError.value = e.status === 422 ? t('novel.recovery.noChapters') : e.message }
  finally { exporting.value = false }
}

const statusClass = computed(() => {
  if (isGenerating.value) return 'processing'
  if (chapterData.value) return 'completed'
  return 'ready'
})

const statusText = computed(() => {
  if (isGenerating.value) return progressMessage.value || t('novel.step3.chapterGeneration')
  if (chapterData.value) return t('novel.chapter.completed')
  return t('common.ready')
})

const leftPanelStyle = computed(() => {
  if (viewMode.value === 'graph') return { width: '100%', opacity: 1, transform: 'translateX(0)' }
  if (viewMode.value === 'workbench') return { width: '0%', opacity: 0, transform: 'translateX(-20px)' }
  return { width: '50%', opacity: 1, transform: 'translateX(0)' }
})

const rightPanelStyle = computed(() => {
  if (viewMode.value === 'workbench') return { width: '100%', opacity: 1, transform: 'translateX(0)' }
  if (viewMode.value === 'graph') return { width: '0%', opacity: 0, transform: 'translateX(20px)' }
  return { width: '50%', opacity: 1, transform: 'translateX(0)' }
})

const recommendationPreview = computed(() => {
  const rec = recommendation.value || {}
  return [
    { label: t('novel.step3.recommendationGoal'), value: (rec.chapter_goal || []).join('；') },
    { label: t('novel.step3.recommendationEvents'), value: (rec.required_events || []).join('；') },
    { label: t('novel.step3.recommendationCharacters'), value: (rec.appearing_characters || []).join('、') },
    { label: t('novel.step3.recommendationForeshadowing'), value: (rec.foreshadowing_to_payoff || []).join('、') },
  ]
})

const addLog = (msg) => {
  const time = new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })
  systemLogs.value.push({ time, msg })
  if (systemLogs.value.length > 100) systemLogs.value.shift()
}

const toggleMaximize = (target) => {
  if (viewMode.value === target) {
    viewMode.value = 'split'
  } else {
    viewMode.value = target
  }
}

const loadProject = async () => {
  try {
    const res = await getNovelProject(currentProjectId.value)
    if (res.success) {
      projectData.value = res.data
      if (res.data.graph_id) {
        loadGraph(res.data.graph_id).catch(() => addLog(t('novel.recovery.noGraph')))
      }
      const chaptersRes = await listChapters(currentProjectId.value)
      const chapters = chaptersRes?.success ? chaptersRes.data || [] : []
      const maxChapterNumber = chapters.reduce((max, ch) => {
        const number = Number(ch.chapter_number || 0)
        return Number.isFinite(number) ? Math.max(max, number) : max
      }, 0)
      chapterNumber.value = maxChapterNumber + 1
      libraryChapters.value = chapters
      recommendation.value = null
      const inProgressChapter = chapters.find(ch => ch.generation_task_id)
      if (inProgressChapter?.generation_task_id) {
        chapterNumber.value = inProgressChapter.chapter_number
        currentChapterId.value = inProgressChapter.chapter_id
        currentTaskId.value = inProgressChapter.generation_task_id
        isGenerating.value = true
        resumeChapterTask()
      }
    }
  } catch (e) {
    formError.value = e.message
  }
}

const loadRecommendation = async () => {
  recommending.value = true
  try {
    const res = await getNextChapterRecommendation(currentProjectId.value)
    if (res?.success) {
      recommendation.value = res.data
      if (res.data?.chapter_number) chapterNumber.value = res.data.chapter_number
    }
  } catch (e) {
    formError.value = e.message
  } finally { recommending.value = false }
}

const applyRecommendation = () => {
  const rec = recommendation.value
  if (!rec) return
  if (rec.chapter_number) chapterNumber.value = rec.chapter_number
  chapterGoalText.value = (rec.chapter_goal || []).join('\n')
  requiredEventsText.value = (rec.required_events || []).join('\n')
  appearingCharactersText.value = (rec.appearing_characters || []).join(', ')
  locationText.value = rec.location || ''
  emotionalTargetText.value = rec.emotional_target || ''
  conflictTypeText.value = rec.conflict_type || ''
  secretsToRevealText.value = (rec.secrets_to_reveal || []).join('\n')
  secretsToHideText.value = (rec.secrets_to_hide || []).join('\n')
  foreshadowingToAddText.value = (rec.foreshadowing_to_add || []).join('\n')
  foreshadowingToPayoffText.value = (rec.foreshadowing_to_payoff || []).join('\n')
  endingHookText.value = rec.ending_hook || ''
}

const loadGraph = async (graphId) => {
  graphLoading.value = true
  try {
    const res = await getGraphData(graphId)
    if (res.success) {
      graphData.value = res.data
      addLog('Graph data loaded.')
    }
  } catch (e) {
    addLog(`Error loading graph: ${e.message}`)
  } finally {
    graphLoading.value = false
  }
}

const refreshGraph = () => {
  if (projectData.value?.graph_id) {
    loadGraph(projectData.value.graph_id)
  }
}

const startChapterGeneration = async () => {
  if (isSubmitting.value || isGenerating.value) return
  isSubmitting.value = true
  formError.value = ''
  try {
    const chapterGoals = chapterGoalText.value 
      ? chapterGoalText.value.split('\n').filter(g => g.trim())
      : []

    const res = await generateChapter({
      project_id: currentProjectId.value,
      chapter_number: chapterNumber.value,
      chapter_request: {
        chapter_number: chapterNumber.value,
        recall_chars: recallChars.value,
        chapter_goal: chapterGoals,
        required_events: requiredEventsText.value ? requiredEventsText.value.split('\n').filter(Boolean) : [],
        appearing_characters: appearingCharactersText.value ? appearingCharactersText.value.split(',').map(v => v.trim()).filter(Boolean) : [],
        location: locationText.value,
        emotional_target: emotionalTargetText.value,
        conflict_type: conflictTypeText.value,
        secrets_to_reveal: secretsToRevealText.value ? secretsToRevealText.value.split('\n').filter(Boolean) : [],
        secrets_to_hide: secretsToHideText.value ? secretsToHideText.value.split('\n').filter(Boolean) : [],
        foreshadowing_to_add: foreshadowingToAddText.value ? foreshadowingToAddText.value.split('\n').filter(Boolean) : [],
        foreshadowing_to_payoff: foreshadowingToPayoffText.value ? foreshadowingToPayoffText.value.split('\n').filter(Boolean) : [],
        ending_hook: endingHookText.value,
        word_count: targetWordCount.value,
      }
    })

    if (res.success) {
      chapterNumber.value = res.data.chapter_number || chapterNumber.value
      currentChapterId.value = res.data.chapter_id
      currentTaskId.value = res.data.task_id
      isGenerating.value = true
      progress.value = 0
      addLog(`Chapter generation started: ${res.data.chapter_id}`)
      pollProgress()
    }
  } catch (e) {
    formError.value = e.message || t('novel.step3.chapterGenerationFailed')
    addLog(`Error starting chapter generation: ${e.message}`)
  } finally {
    isSubmitting.value = false
  }
}

let progressTimer = null

let progressEpoch = 0
const pollProgress = () => {
  clearTimeout(progressTimer)
  const epoch = ++progressEpoch
  let misses = 0
  async function check() {
    try {
      const {data:task} = await getTaskStatus(currentTaskId.value)
      if (epoch !== progressEpoch) return
      progress.value = task.progress || 0
      progressMessage.value = task.message || ''
      progressDetail.value = task.progress_detail || null
      if (task.status === 'completed') {
        const result = await getChapter(currentChapterId.value)
        if (epoch !== progressEpoch) return
        chapterData.value = result.data
        isGenerating.value = false
        return
      }
      if (task.status === 'failed') {
        formError.value = task.error || t('novel.recovery.chapterFailed')
        isGenerating.value = false
        await loadProject()
        return
      }
      misses = 0
    } catch (e) {
      if (epoch !== progressEpoch) return
      if (e.status === 404 || ++misses >= 3) {
        progressMessage.value = t('novel.recovery.connection')
        reconnectNeeded.value = true
        return
      }
    }
    if (epoch === progressEpoch) progressTimer = setTimeout(check, 2000)
  }
  check()
}
const reconnectNeeded = ref(false)
const reconnect = async () => {
  reconnectNeeded.value = false
  isGenerating.value = false
  await loadProject()
}

const resumeChapterTask = async () => {
  if (!currentTaskId.value) return
  isGenerating.value = true
  pollProgress()
}

const goToReview = () => {
  router.push({
    name: 'NovelReview',
    params: { projectId: currentProjectId.value, chapterId: currentChapterId.value }
  })
}

const generateNextChapter = () => {
  chapterData.value = null
  currentChapterId.value = null
  currentTaskId.value = null
  chapterGoalText.value = ''
  requiredEventsText.value = ''
  appearingCharactersText.value = ''
  locationText.value = ''
  emotionalTargetText.value = ''
  conflictTypeText.value = ''
  secretsToRevealText.value = ''
  secretsToHideText.value = ''
  foreshadowingToAddText.value = ''
  foreshadowingToPayoffText.value = ''
  endingHookText.value = ''
  formError.value = ''
  loadProject()
}

const runConsistencyCheck = async () => {
  checkingConsistency.value = true
  try {
    const res = await checkProjectChapterConsistency(currentProjectId.value)
    if (res?.success) {
      consistencyResult.value = res.data
    }
  } catch (e) {
    formError.value = e.message || t('novel.step4.loadHistoryFailed')
    addLog(`Consistency check failed: ${e.message}`)
  } finally {
    checkingConsistency.value = false
  }
}

const goToCheckpointOverview = () => {
  router.push({ name: 'NovelCheckpoints', params: { projectId: currentProjectId.value } })
}

const goToStyleController = () => {
  router.push({ name: 'NovelStyleController', params: { projectId: currentProjectId.value } })
}

onMounted(() => {
  loadProject()
})

onUnmounted(() => {
  if (progressTimer) clearInterval(progressTimer)
  progressEpoch++
})
</script>

<style scoped>
.chapter-shelf { margin:0 0 24px; border:1px solid #dedfdc; border-radius:10px; background:white; overflow:hidden; }
.shelf-head, .shelf-rows button { display:flex; align-items:center; gap:10px; padding:12px 14px; }
.shelf-head { background:#f5f6f6; font-size:13px; flex-wrap:wrap; }
.shelf-head strong { margin-right:auto; font-size:15px; color:#242629; }
.shelf-head button { color:#303435; background:white; border:1px solid #c7cbd1; border-radius:6px; padding:5px 10px; cursor:pointer; }
.shelf-head button:disabled { opacity:.5; }
.shelf-rows { max-height:220px; overflow:auto; }
.shelf-rows button { text-align:left; color:#242629; font-size:14px; width:100%; background:white; border:none; border-top:1px solid #eee; cursor:pointer; }
.shelf-rows button:hover,.shelf-head button:hover { background:#fff4ea; }
.shelf-rows strong { flex:1; min-width:0; white-space:nowrap; text-overflow:ellipsis; overflow:hidden; }
.shelf-rows small { color:#626976; }
.shelf-rows .unfinished { color:#b33b1d; }
.request-recommendation { margin-bottom:12px; }

.main-view {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #FFF;
  overflow: hidden;
  font-family: 'Space Grotesk', 'Noto Sans SC', system-ui, sans-serif;
}

.app-header {
  height: 60px;
  border-bottom: 1px solid #EAEAEA;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: #FFF;
  z-index: 100;
  position: relative;
}

.header-center {
  position: absolute;
  left: 50%;
  transform: translateX(-50%);
}

.brand {
  font-family: 'Noto Sans SC', 'Space Grotesk', system-ui, sans-serif;
  font-weight: 900;
  font-size: 18px;
  letter-spacing: 0.16em;
  cursor: pointer;
}

.view-switcher {
  display: flex;
  background: #F5F5F5;
  padding: 4px;
  border-radius: 6px;
  gap: 4px;
}

.switch-btn {
  border: none;
  background: transparent;
  padding: 6px 16px;
  font-size: 12px;
  font-weight: 600;
  color: #666;
  border-radius: 4px;
  cursor: pointer;
  transition: all 0.2s;
}

.switch-btn.active {
  background: #FFF;
  color: #000;
  box-shadow: 0 2px 4px rgba(0,0,0,0.05);
}

.status-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #666;
  font-weight: 500;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 16px;
}

.workflow-step {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}

.step-num {
  font-family: 'JetBrains Mono', monospace;
  font-weight: 700;
  color: #999;
}

.step-name {
  font-weight: 700;
  color: #000;
}

.step-divider {
  width: 1px;
  height: 14px;
  background-color: #E0E0E0;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #CCC;
}

.status-indicator.processing .dot { background: #FF5722; animation: pulse 1s infinite; }
.status-indicator.completed .dot { background: #4CAF50; }
.status-indicator.ready .dot { background: #2196F3; }

@keyframes pulse { 50% { opacity: 0.5; } }

.content-area {
  flex: 1;
  display: flex;
  position: relative;
  overflow: hidden;
}

.panel-wrapper {
  height: 100%;
  overflow: hidden;
  transition: width 0.4s cubic-bezier(0.25, 0.8, 0.25, 1), opacity 0.3s ease, transform 0.3s ease;
  will-change: width, opacity, transform;
}

.panel-wrapper.left {
  border-right: 1px solid #EAEAEA;
}

.chapter-gen-panel {
  padding: 24px;
  max-height: 100%;
  overflow-y: auto;
}

.primary-actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 16px; }
.consistency-card { margin-top: 16px; border: 1px solid #EAEAEA; border-left: 4px solid #4CAF50; border-radius: 8px; padding: 12px; background: #FFF; }
.consistency-card.warning { border-left-color: #FF9800; }
.consistency-card.fail { border-left-color: #F44336; }
.consistency-title { font-weight: 800; font-size: 13px; margin-bottom: 8px; }
.consistency-issues { display: flex; flex-direction: column; gap: 6px; }
.consistency-issue { font-size: 12px; color: #555; background: #FAFAFA; border-radius: 4px; padding: 7px 9px; }
.consistency-clean { color: #2E7D32; font-size: 12px; }
.form-error { margin-top: 16px; padding: 10px 12px; border-radius: 8px; background: #FFEBEE; color: #C62828; font-size: 12px; }
.chapter-gen-start h2,
.chapter-gen-progress h2,
.chapter-gen-result h2 {
  font-size: 18px;
  font-weight: 700;
  margin-bottom: 12px;
}

.chapter-desc {
  color: #666;
  margin-bottom: 24px;
}

.chapter-params {
  display: flex;
  gap: 16px;
  margin-bottom: 24px;
  flex-wrap: wrap;
}

.param-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.param-group label {
  font-size: 12px;
  font-weight: 600;
  color: #666;
}

.param-value {
  font-size: 14px;
  font-weight: 500;
}

.param-input {
  width: 100px;
  padding: 6px 10px;
  border: 1px solid #DDD;
  border-radius: 4px;
  font-size: 14px;
}

.chapter-request-section {
  margin-bottom: 24px;
}

.recommendation-card {
  border: 1px solid #E6EEF8;
  border-left: 4px solid #1565C0;
  background: #F7FBFF;
  border-radius: 10px;
  padding: 14px;
  margin: 10px 0 14px;
}

.recommendation-head {
  display: flex;
  justify-content: space-between;
  gap: 14px;
  align-items: flex-start;
}

.recommendation-kicker {
  font-size: 11px;
  color: #1565C0;
  font-weight: 800;
  letter-spacing: .5px;
}

.recommendation-card h4 {
  margin: 4px 0;
  font-size: 15px;
}

.recommendation-card p {
  margin: 0;
  font-size: 12px;
  color: #666;
  line-height: 1.5;
}

.recommendation-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-top: 12px;
}

.recommendation-item {
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 8px;
  padding: 9px;
  min-width: 0;
}

.recommendation-item span {
  display: block;
  font-size: 11px;
  color: #777;
  margin-bottom: 4px;
}

.recommendation-item strong {
  display: block;
  font-size: 12px;
  color: #111;
  line-height: 1.45;
  font-weight: 700;
}

.recommendation-angle {
  margin-top: 10px;
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 8px;
  padding: 10px 12px;
}

.recommendation-angle span {
  display: block;
  font-size: 11px;
  color: #777;
  margin-bottom: 4px;
}

.recommendation-angle p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #333;
}

.chapter-request-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-top: 12px;
}

.chapter-request-section h3 {
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 8px;
}

.request-input {
  width: 100%;
  padding: 10px;
  border: 1px solid #DDD;
  border-radius: 4px;
  font-size: 14px;
  resize: vertical;
  min-height: 80px;
}

.btn-primary {
  background: #000;
  color: #FFF;
  border: none;
  padding: 10px 24px;
  font-size: 14px;
  font-weight: 600;
  border-radius: 4px;
  cursor: pointer;
  transition: opacity 0.2s;
}

.btn-primary:hover { opacity: 0.85; }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }

.btn-secondary {
  background: #FFF;
  color: #000;
  border: 1px solid #DDD;
  padding: 10px 24px;
  font-size: 14px;
  font-weight: 600;
  border-radius: 4px;
  cursor: pointer;
  margin-left: 12px;
  transition: background 0.2s;
}

.btn-secondary:hover { background: #F5F5F5; }

.progress-bar-container {
  width: 100%;
  height: 8px;
  background: #EEE;
  border-radius: 4px;
  overflow: hidden;
  margin: 16px 0;
}

.progress-bar {
  height: 100%;
  background: #000;
  border-radius: 4px;
  transition: width 0.5s ease;
}

.progress-text {
  font-family: 'JetBrains Mono', monospace;
  font-size: 14px;
  color: #666;
}

.progress-detail {
  margin-top: 12px;
  font-size: 13px;
  color: #888;
}

.stage-name {
  font-weight: 600;
  color: #555;
}

.chapter-result-actions {
  display: flex;
  align-items: center;
  margin-top: 16px;
}
</style>
