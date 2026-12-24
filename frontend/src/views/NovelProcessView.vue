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
          <span class="step-num">Step {{ currentStep }}/5</span>
          <span class="step-name">{{ currentStep === 1 ? $t('novel.step1.worldBuild') : $t('novel.step2.characterCreation') }}</span>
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
          :graphData="graphData"
          :loading="graphLoading"
          :currentPhase="currentPhase >= 2 ? 2 : currentPhase"
          @refresh="refreshGraph"
          @toggle-maximize="toggleMaximize('graph')"
        />
      </div>

      <div class="panel-wrapper right" :style="rightPanelStyle">
        <div class="novel-workbench">
          <div v-if="problem" role="alert" class="recovery-panel">
            <strong>{{ stageKey[problem.stage] ? t(`novel.recovery.${problem.stage}`) + ' · ' : '' }}{{ t('novel.recovery.' + problem.reason) }}</strong>
            <p v-if="problem.detail">{{ problem.detail }}</p>
            <div class="recovery-actions">
              <button v-if="problem.stage !== 'upload'" class="action-btn" @click="retryStep">{{ retryLabel }}</button>
              <button v-if="currentStep === 2 && projectData?.characters?.length && !problem.check" class="action-btn secondary-action" @click="keepCards">{{ t('novel.recovery.keepCards') }}</button>
              <button class="action-btn secondary-action" @click="router.push('/')">{{ t('novel.recovery.back') }}</button>
            </div>
          </div>
          <p v-if="graphWarning" class="review-message">{{ t('novel.recovery.noGraph') }}</p>
          <section v-if="currentStep === 1" class="step-card" :class="{ active: currentStep === 1 }">
            <div class="card-header">
              <div class="step-info">
                <span class="step-num">01</span>
                <span class="step-title">{{ $t('novel.step1.worldBuild') }}</span>
              </div>
              <div class="step-status">
                <span v-if="problem" class="badge failed">{{ t('common.failed') }}</span>
                <span v-else-if="currentPhase === 3" class="badge success">{{ $t('common.completed') }}</span>
                <span v-else-if="currentPhase >= 0" class="badge processing">{{ phaseLabel }}</span>
                <span v-else class="badge pending">{{ $t('common.pending') }}</span>
              </div>
            </div>

            <div class="card-content">
              <p class="description">{{ $t('novel.step1.worldBuildDesc') }}</p>

              <div v-if="projectData" class="info-card">
                <div class="info-row">
                  <span class="info-label">Project ID</span>
                  <span class="info-value mono">{{ projectData.project_id }}</span>
                </div>
                <div class="info-row">
                  <span class="info-label">{{ $t('novel.home.genreLabel') }}</span>
                  <span class="info-value">{{ projectData.genre || '-' }}</span>
                </div>
                <div class="info-row">
                  <span class="info-label">{{ $t('novel.home.hookLabel') }}</span>
                  <span class="info-value">{{ projectData.core_hook || projectData.hook || '-' }}</span>
                </div>
              </div>


              <div v-if="showStep1Progress" class="task-progress-card">
                <h2>{{ graphProgressMessage || phaseLabel || $t('novel.step1.graphBuildQueued') }}</h2>
                <div class="progress-bar-container">
                  <div class="progress-bar" :style="{ width: activeGraphProgress + '%' }"></div>
                </div>
                <p class="progress-text">{{ activeGraphProgress }}%</p>
                <div v-if="graphProgressDetail" class="progress-detail">
                  <span class="stage-name">{{ graphProgressDetail.current_stage_name || graphProgressDetail.current_stage }}</span>
                  <span v-if="graphProgressDetail.current_item" class="stage-item">{{ graphProgressDetail.item_description || graphProgressDetail.current_item }}</span>
                </div>
              </div>

              <div v-if="projectData?.ontology?.entity_types?.length" class="tags-container">
                <span class="tag-label">ENTITY TYPES</span>
                <div class="tags-list">
                  <span v-for="item in projectData.ontology.entity_types" :key="item.name" class="entity-tag">{{ item.name }}</span>
                </div>
              </div>

              <div v-if="projectData?.ontology?.edge_types?.length" class="tags-container">
                <span class="tag-label">RELATION TYPES</span>
                <div class="tags-list">
                  <span v-for="item in projectData.ontology.edge_types" :key="item.name" class="entity-tag">{{ item.name }}</span>
                </div>
              </div>

              <div v-if="phase === 3 && graphData" class="stats-grid">
                <div class="stat-card">
                  <span class="stat-value">{{ graphStats.nodes }}</span>
                  <span class="stat-label">Nodes</span>
                </div>
                <div class="stat-card">
                  <span class="stat-value">{{ graphStats.edges }}</span>
                  <span class="stat-label">Edges</span>
                </div>
                <div class="stat-card">
                  <span class="stat-value">{{ graphStats.types }}</span>
                  <span class="stat-label">Types</span>
                </div>
              </div>

              <button v-if="phase === 3" class="action-btn" @click="proceedToCharacterCreation">
                {{ $t('novel.step1.enterCharacterCreation') }} ➝
              </button>

              <div v-else-if="phase === -2" class="done-box">
                <p>{{ t('novel.recovery.notStarted') }}</p>
                <button class="action-btn" @click="launchStage('graph')">{{ t('novel.recovery.startGraph') }}</button>
              </div>
            </div>
          </section>

          <section v-else class="step-card" :class="{ active: currentStep === 2 }">
            <div class="card-header">
              <div class="step-info">
                <span class="step-num">02</span>
                <span class="step-title">{{ $t('novel.step2.characterCreation') }}</span>
              </div>
              <div class="step-status">
                <span v-if="problem" class="badge failed">{{ t('common.failed') }}</span>
                <span v-else-if="phase === 3" class="badge success">{{ $t('common.completed') }}</span>
                <span v-else-if="isGeneratingCharacters || isGeneratingConfig" class="badge processing">{{ statusText }}</span>
                <span v-else class="badge pending">{{ $t('common.pending') }}</span>
              </div>
            </div>

            <div class="card-content">
              <p class="description">{{ $t('novel.step2.characterCreationDesc') }}</p>


              <div v-if="showStep2Progress" class="task-progress-card">
                <h2>{{ activeStep2Message }}</h2>
                <div class="progress-bar-container">
                  <div class="progress-bar" :style="{ width: activeStep2Progress + '%' }"></div>
                </div>
                <p class="progress-text">{{ activeStep2Progress }}%</p>
                <div v-if="activeStep2Detail" class="progress-detail">
                  <span class="stage-name">{{ activeStep2Detail.current_stage_name || activeStep2Detail.current_stage }}</span>
                  <span v-if="activeStep2Detail.current_item" class="stage-item">{{ activeStep2Detail.item_description || activeStep2Detail.current_item }}</span>
                </div>
              </div>

              <div v-if="characterReviewMessage" class="review-message">{{ characterReviewMessage }}</div>

              <div v-if="projectData?.characters?.length" class="stats-grid">
                <div class="stat-card">
                  <span class="stat-value">{{ projectData.characters.length }}</span>
                  <span class="stat-label">{{ $t('novel.step2.characterCards') }}</span>
                </div>
                <div class="stat-card">
                  <span class="stat-value">{{ graphStats.nodes }}</span>
                  <span class="stat-label">Nodes</span>
                </div>
                <div class="stat-card">
                  <span class="stat-value">{{ graphStats.edges }}</span>
                  <span class="stat-label">Edges</span>
                </div>
              </div>

              <div v-if="projectData?.characters?.length" class="character-list">
                <div v-for="(character, index) in projectData.characters" :key="character.name || index" class="character-card" :class="{ editing: editingCharacterIndex === index }">
                  <div class="character-top">
                    <div>
                      <div class="character-name">{{ character.name || `Character ${index + 1}` }}</div>
                      <div class="character-role">{{ character.role || character.archetype || '-' }}</div>
                    </div>
                    <div class="character-actions">
                      <span class="character-badge">{{ $t('novel.step2.charCardRole') }}</span>
                      <button class="tiny-action" @click="editCharacter(index)">{{ $t('novel.step2.reviewEdit') }}</button>
                    </div>
                  </div>

                  <div v-if="editingCharacterIndex === index" class="character-editor">
                    <div v-for="field in editableCharacterFields" :key="field.key" class="edit-field">
                      <label>{{ $t(field.labelKey) }}</label>
                      <textarea
                        v-if="field.multiline"
                        v-model="characterDraft[field.key]"
                        rows="2"
                      ></textarea>
                      <input v-else v-model="characterDraft[field.key]" />
                    </div>
                    <div class="editor-actions">
                      <button class="action-btn compact-action" @click="saveCharacterReview" :disabled="isSavingCharacterReview">
                        {{ isSavingCharacterReview ? $t('common.saving') : $t('novel.step2.reviewSave') }}
                      </button>
                      <button class="action-btn secondary-action compact-action" @click="cancelCharacterEdit" :disabled="isSavingCharacterReview">
                        {{ $t('common.cancel') }}
                      </button>
                    </div>
                  </div>

                  <div v-else class="character-grid">
                    <div><span>{{ $t('novel.step2.charCardPublicGoal') }}:</span> {{ character.public_goal || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardHiddenGoal') }}:</span> {{ character.hidden_goal || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardFear') }}:</span> {{ character.fear || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardSecret') }}:</span> {{ character.secret || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardBelief') }}:</span> {{ character.belief || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardFlaw') }}:</span> {{ character.flaw || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardArc') }}:</span> {{ character.arc || '-' }}</div>
                    <div><span>{{ $t('novel.step2.charCardSpeechStyle') }}:</span> {{ character.speech_style || '-' }}</div>
                  </div>
                </div>
              </div>

              <div v-if="hasCharacterReviewHistory" class="review-history-panel">
                <div class="review-history-header">
                  <div>
                    <h3>{{ $t('novel.step2.reviewHistory') }}</h3>
                    <p>{{ $t('novel.step2.reviewHistoryDesc') }}</p>
                  </div>
                  <button class="tiny-action" @click="loadCharacterReviewHistory" :disabled="isLoadingCharacterReviews">
                    {{ $t('novel.home.reloadHistory') }}
                  </button>
                </div>

                <div class="review-history-list">
                  <button
                    v-for="review in characterReviewHistory.slice(0, 6)"
                    :key="review.review_id"
                    class="review-history-item"
                    :class="{ active: selectedCharacterReview?.review_id === review.review_id }"
                    @click="showCharacterReviewDiff(review)"
                  >
                    <span class="review-id">{{ review.review_id }}</span>
                    <span class="review-time">{{ formatReviewTime(review.created_at) }}</span>
                    <span class="review-stats">+{{ review.diff_stats?.additions || 0 }} / -{{ review.diff_stats?.deletions || 0 }}</span>
                  </button>
                </div>

                <div v-if="selectedCharacterReview" class="review-diff-box">
                  <div class="review-diff-toolbar">
                    <span>{{ selectedCharacterReview.review_id }}</span>
                    <div class="rollback-actions">
                      <button class="tiny-action danger" @click="rollbackCharacterReviewVersion(selectedCharacterReview, 'before')" :disabled="isRollingBackCharacterReview">
                        {{ $t('novel.step2.rollbackBefore') }}
                      </button>
                      <button class="tiny-action" @click="rollbackCharacterReviewVersion(selectedCharacterReview, 'after')" :disabled="isRollingBackCharacterReview">
                        {{ $t('novel.step2.rollbackAfter') }}
                      </button>
                    </div>
                  </div>
                  <pre class="diff-preview">{{ characterReviewDiff || $t('novel.step2.selectReviewDiff') }}</pre>
                </div>
              </div>


              <div v-if="!problem && projectData?.characters?.length && phase !== 3 && !isGeneratingCharacters && !isGeneratingConfig" class="done-box review-gate">
                <p>{{ $t('novel.step2.reviewGateDesc') }}</p>
                <button class="action-btn" @click="continueAfterCharacterReview" :disabled="isSavingCharacterReview">
                  {{ $t('novel.step2.confirmCharactersAndGenerateConfig') }} ➝
                </button>
                <button class="action-btn secondary-action" @click="startCharacterGeneration" :disabled="isSavingCharacterReview">
                  {{ $t('novel.step2.regenerateCharacters') }}
                </button>
              </div>

              <div v-if="phase === 3" class="done-box">
                <p>{{ $t('novel.step2.setupCompleteDesc') }}</p>
                <button class="action-btn secondary-action" @click="goToStyleController">
                  文风控制器
                </button>
                <button class="action-btn" @click="goToChapterView">
                  {{ $t('novel.step2.startChapterGeneration') }} ➝
                </button>
                <button class="action-btn secondary-action" @click="goToCheckpointOverview">
                  {{ $t('novel.step4.checkpointOverview') }}
                </button>
              </div>

              <div v-else-if="isGeneratingConfig" class="done-box">
                <p>{{ $t('novel.step2.generatingConfig') }}</p>
              </div>

            </div>
          </section>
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
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import { createNovelProject, getNovelProject, updateNovelProject, uploadNovovelMaterials, getGraphData, generateCharacters, buildNovelGraph, generateNarrativeConfig, listCharacterReviews, getCharacterReviewDiff, rollbackCharacterReview } from '../api/novel'
import { getTaskStatus } from '../api/graph'
import { getPendingUpload, clearPendingUpload } from '../store/pendingUpload'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const viewMode = ref('split')
const currentStep = ref(1)
const currentPhase = ref(-1)
const projectData = ref(null)
const graphData = ref(null)
const graphLoading = ref(false)
const phase = ref(-1)
const phaseLabel = ref(t('novel.step1.worldBuildDesc'))
const progressText = ref(t('novel.step2.generatingCharacters'))
const graphProgress = ref(0)
const graphProgressMessage = ref('')
const graphProgressDetail = ref(null)
const characterProgress = ref(0)
const characterProgressDetail = ref(null)
const configProgress = ref(0)
const configProgressMessage = ref('')
const configProgressDetail = ref(null)
const isGeneratingCharacters = ref(false)
const isGeneratingConfig = ref(false)
const editingCharacterIndex = ref(-1)
const characterDraft = ref({})
const isSavingCharacterReview = ref(false)
const characterReviewMessage = ref('')
const characterReviewHistory = ref([])
const characterReviewDiff = ref('')
const selectedCharacterReview = ref(null)
const isLoadingCharacterReviews = ref(false)
const isRollingBackCharacterReview = ref(false)

let pollTimer = null
let epoch = 0
let disposed = false
const problem = ref(null)
const graphWarning = ref(false)
const stageKey = { graph: 'retryGraph', characters: 'retryCharacters', config: 'retryConfig' }
const retryLabel = computed(() => t(`novel.recovery.${problem.value?.check ? 'reconnect' : stageKey[problem.value?.stage] || 'refresh'}`))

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

const statusClass = computed(() => {
  if (problem.value) return 'error'
  if (isGeneratingCharacters.value || isGeneratingConfig.value || (currentStep.value === 1 && phase.value === 1)) return 'processing'
  return 'completed'
})
const statusText = computed(() => {
  if (problem.value) return t('common.failed')
  if (isGeneratingCharacters.value) return t('novel.step2.generatingCharacters')
  if (isGeneratingConfig.value) return t('novel.step2.generatingConfig')
  if (currentStep.value === 1 && phase.value === 1) return t('common.processing')
  return phase.value === 3 ? t('common.completed') : t('common.ready')
})

const graphStats = computed(() => ({
  nodes: graphData.value?.node_count || graphData.value?.nodes?.length || 0,
  edges: graphData.value?.edge_count || graphData.value?.edges?.length || 0,
  types: projectData.value?.ontology?.entity_types?.length || 0,
}))

const activeGraphProgress = computed(() => Math.max(0, Math.min(100, graphProgress.value || 0)))
const activeStep2Progress = computed(() => {
  if (isGeneratingConfig.value || phase.value === 2) return Math.max(0, Math.min(100, configProgress.value || 0))
  return Math.max(0, Math.min(100, characterProgress.value || 0))
})
const activeStep2Message = computed(() => {
  if (isGeneratingConfig.value || phase.value === 2) return configProgressMessage.value || t('novel.step2.generatingConfig')
  return progressText.value || t('novel.step2.generatingCharacters')
})
const activeStep2Detail = computed(() => {
  if (isGeneratingConfig.value || phase.value === 2) return configProgressDetail.value
  return characterProgressDetail.value
})
const showStep1Progress = computed(() => !problem.value && currentStep.value === 1 && [0, 1, 2].includes(phase.value))
const showStep2Progress = computed(() => !problem.value && (isGeneratingCharacters.value || isGeneratingConfig.value))
const hasUnsavedCharacterReview = computed(() => editingCharacterIndex.value >= 0)
const hasCharacterReviewHistory = computed(() => characterReviewHistory.value.length > 0)

const addLog = () => {}

const toggleMaximize = (target) => {
  viewMode.value = viewMode.value === target ? 'split' : target
}

const clearTimers = () => {
  epoch++
  clearTimeout(pollTimer)
  pollTimer = null
}

const loadGraph = async (graphId) => {
  graphLoading.value = true
  try {
    const res = await getGraphData(graphId)
    if (res.success) graphData.value = res.data
    graphWarning.value = false
  } catch {
    graphWarning.value = true
  } finally {
    graphLoading.value = false
  }
}

const refreshGraph = () => {
  if (projectData.value?.graph_id) loadGraph(projectData.value.graph_id)
}

const formatReviewTime = (value) => {
  if (!value) return '-'
  try {
    return new Date(value).toLocaleString()
  } catch (_) {
    return value
  }
}

const loadCharacterReviewHistory = async () => {
  if (!projectData.value?.project_id) return
  isLoadingCharacterReviews.value = true
  try {
    const res = await listCharacterReviews(projectData.value.project_id)
    if (res.success) characterReviewHistory.value = res.data.reviews || []
  } catch (e) {
    characterReviewMessage.value = e.message || t('novel.step2.reviewHistoryLoadFailed')
  } finally {
    isLoadingCharacterReviews.value = false
  }
}

const showCharacterReviewDiff = async (review) => {
  if (!projectData.value?.project_id || !review?.review_id) return
  selectedCharacterReview.value = review
  characterReviewDiff.value = t('common.loading')
  try {
    const res = await getCharacterReviewDiff(projectData.value.project_id, review.review_id)
    if (res.success) characterReviewDiff.value = res.data.diff || ''
  } catch (e) {
    characterReviewDiff.value = e.message || t('novel.step2.reviewDiffLoadFailed')
  }
}

const rollbackCharacterReviewVersion = async (review, targetVersion = 'before') => {
  if (!projectData.value?.project_id || !review?.review_id) return
  isRollingBackCharacterReview.value = true
  characterReviewMessage.value = ''
  try {
    const res = await rollbackCharacterReview(projectData.value.project_id, review.review_id, {
      target_version: targetVersion,
      reason: `manual rollback from ${review.review_id}/${targetVersion}`
    })
    if (res.success) {
      const proj = await getNovelProject(projectData.value.project_id)
      if (proj.success) projectData.value = proj.data
      characterReviewMessage.value = t('novel.step2.reviewRollbackSaved')
      await loadCharacterReviewHistory()
      if (characterReviewHistory.value.length) await showCharacterReviewDiff(characterReviewHistory.value[0])
    }
  } catch (e) {
    characterReviewMessage.value = e.message || t('novel.step2.reviewRollbackFailed')
  } finally {
    isRollingBackCharacterReview.value = false
  }
}

function failStep(stage, reason, detail = '', check = false) {
  clearTimers()
  currentStep.value = ['characters', 'config'].includes(stage) ? 2 : 1
  phase.value = currentPhase.value = -1
  isGeneratingCharacters.value = isGeneratingConfig.value = false
  graphProgress.value = configProgress.value = characterProgress.value = 0
  graphProgressDetail.value = configProgressDetail.value = characterProgressDetail.value = null
  characterReviewMessage.value = ''
  problem.value = { stage, reason, detail, check }
}

function begin(stage) {
  clearTimers()
  problem.value = null
  currentStep.value = stage === 'graph' ? 1 : 2
  phase.value = currentPhase.value = stage === 'config' ? 2 : 1
  isGeneratingCharacters.value = stage === 'characters'
  isGeneratingConfig.value = stage === 'config'
  characterReviewMessage.value = ''
  graphProgress.value = configProgress.value = characterProgress.value = 0
  graphProgressDetail.value = configProgressDetail.value = characterProgressDetail.value = null
  graphProgressMessage.value = phaseLabel.value = t('novel.step1.graphBuildQueued')
  progressText.value = t('novel.step2.generatingCharacters')
  configProgressMessage.value = t('novel.step2.generatingConfig')
  return epoch
}

async function follow(stage, id, serial, misses = 0) {
  if (serial !== epoch || disposed) return
  let task
  try {
    task = (await getTaskStatus(id)).data
    if (!task?.status) throw new Error('No task status')
  } catch (e) {
    if (serial !== epoch || disposed) return
    if (e.status === 404) return failStep(stage, 'missing')
    if (misses >= 2) return failStep(stage, 'connection', '', true)
    pollTimer = setTimeout(() => follow(stage, id, serial, misses + 1), 2000 * (misses + 1))
    return
  }
  if (serial !== epoch || disposed) return
  if (task.status === 'failed') {
    return failStep(stage, task.error === 'Task was interrupted by backend restart' ? 'interrupted' : 'failed',
      task.error === 'Task was interrupted by backend restart' ? '' : task.error)
  }
  if (task.status === 'completed') {
    await reconnect()
    return
  }
  const [percent, label, detail] = {
    graph: [graphProgress, graphProgressMessage, graphProgressDetail],
    characters: [characterProgress, progressText, characterProgressDetail],
    config: [configProgress, configProgressMessage, configProgressDetail],
  }[stage]
  percent.value = task.progress ?? 0
  label.value = task.message || label.value
  detail.value = task.progress_detail || null
  pollTimer = setTimeout(() => follow(stage, id, serial), 2000)
}

async function launchStage(stage) {
  const id = projectData.value?.project_id
  if (!id || disposed || isGeneratingCharacters.value || isGeneratingConfig.value || isSavingCharacterReview.value) return
  if (stage === 'characters' && hasUnsavedCharacterReview.value) {
    characterReviewMessage.value = t('novel.step2.reviewHint')
    return
  }
  const serial = begin(stage)
  try {
    const send = {
      graph: () => buildNovelGraph(id),
      characters: () => generateCharacters(id),
      config: () => generateNarrativeConfig(id, {chapter_number: 1}),
    }[stage]
    const { data } = await send()
    if (serial !== epoch || disposed) return
    if (!data?.task_id) return failStep(stage, 'connection', '', true)
    const actual = data.stage || stage
    await follow(actual, data.task_id, actual === stage ? serial : begin(actual))
  } catch (e) {
    if (serial !== epoch || disposed) return
    if (!e.status || e.status >= 500) return failStep(stage, 'connection', '', true)
    failStep(stage, 'failed', e.message)
  }
}
const startCharacterGeneration = () => launchStage('characters')
const startNarrativeConfigGeneration = () => launchStage('config')
const retryStep = () => problem.value?.check ? reconnect() : launchStage(problem.value.stage)
const keepCards = () => {
  problem.value = null
  phase.value = currentPhase.value = 1
  characterReviewMessage.value = t('novel.step2.reviewHint')
}

const createAndBuildProject = async (pending) => {
  const res = await createNovelProject({
    name: pending.novelFormData?.name || 'Novel Project',
    genre: pending.novelFormData?.genre || '',
    hook: pending.novelFormData?.hook || pending.simulationRequirement || '',
    core_hook: pending.novelFormData?.hook || pending.simulationRequirement || '',
    theme: pending.novelFormData?.theme || '',
    simulation_requirement: pending.simulationRequirement || ''
  })
  if (!res.success) return

  projectData.value = res.data
  await router.replace({
    name: 'NovelProcess',
    params: { projectId: res.data.project_id }
  })
  currentPhase.value = 0
  phase.value = 0
  graphProgress.value = 5
  graphProgressMessage.value = t('novel.step1.creatingProject')

  const formData = new FormData()
  ;(pending.files || []).forEach((file) => formData.append('files', file))
  if (pending.simulationRequirement) formData.append('simulation_requirement', pending.simulationRequirement)

  graphProgress.value = 12
  graphProgressMessage.value = t('novel.step1.uploadingMaterials')

  const uploadRes = await uploadNovovelMaterials(res.data.project_id, formData)
  if (!uploadRes.success) return

  const projRes = await getNovelProject(res.data.project_id)
  if (projRes.success) projectData.value = projRes.data

  await launchStage('graph')
}

async function reconnect() {
  clearTimers()
  const serial = epoch
  const projectId = projectData.value?.project_id || route.params.projectId
  if (!projectId || projectId === 'new') return failStep('upload', 'incomplete')
  try {
    const {data: book} = await getNovelProject(projectId)
    if (disposed || serial !== epoch) return
    projectData.value = book
    problem.value = null
    isGeneratingCharacters.value = isGeneratingConfig.value = false
    if (book.graph_id) loadGraph(book.graph_id)
    if (book.characters?.length) loadCharacterReviewHistory()
    for (const [stage, id] of [['graph',book.graph_build_task_id], ['characters',book.character_generation_task_id], ['config',book.narrative_config_task_id]]) {
      if (id) return follow(stage, id, begin(stage))
    }
    if (book.task_failure) return failStep(book.task_failure.stage, book.task_failure.reason)
    if (book.narrative_config && Object.keys(book.narrative_config).length) {
      currentStep.value = 2
      phase.value = currentPhase.value = 3
    } else if (book.characters?.length) {
      currentStep.value = 2
      keepCards()
    } else if (book.graph_id) {
      currentStep.value = 1
      phase.value = currentPhase.value = 3
    } else if (book.files?.length || book.total_text_length) {
      currentStep.value = 1
      phase.value = currentPhase.value = -2
    } else failStep('upload', 'incomplete')
  } catch (e) {
    if (serial === epoch && !disposed) failStep('load', 'connection', '', true)
  }
}

const proceedToCharacterCreation = async () => {
  currentStep.value = 2
  if (projectData.value?.characters?.length) {
    phase.value = projectData.value?.narrative_config && Object.keys(projectData.value.narrative_config).length ? 3 : 1
    currentPhase.value = phase.value === 3 ? 3 : 1
    characterProgress.value = 100
    characterReviewMessage.value = t('novel.step2.reviewHint')
    return
  }
  await startCharacterGeneration()
}


const editableCharacterFields = [
  { key: 'name', labelKey: 'novel.step2.charCardName' },
  { key: 'role', labelKey: 'novel.step2.charCardRole' },
  { key: 'public_goal', labelKey: 'novel.step2.charCardPublicGoal', multiline: true },
  { key: 'hidden_goal', labelKey: 'novel.step2.charCardHiddenGoal', multiline: true },
  { key: 'fear', labelKey: 'novel.step2.charCardFear', multiline: true },
  { key: 'secret', labelKey: 'novel.step2.charCardSecret', multiline: true },
  { key: 'belief', labelKey: 'novel.step2.charCardBelief', multiline: true },
  { key: 'flaw', labelKey: 'novel.step2.charCardFlaw', multiline: true },
  { key: 'arc', labelKey: 'novel.step2.charCardArc', multiline: true },
  { key: 'speech_style', labelKey: 'novel.step2.charCardSpeechStyle', multiline: true },
]

const cloneCharacter = (character) => JSON.parse(JSON.stringify(character || {}))

const editCharacter = (index) => {
  editingCharacterIndex.value = index
  characterDraft.value = cloneCharacter(projectData.value?.characters?.[index])
  characterReviewMessage.value = ''
}

const cancelCharacterEdit = () => {
  editingCharacterIndex.value = -1
  characterDraft.value = {}
}

const saveCharacterReview = async () => {
  if (!projectData.value?.project_id || editingCharacterIndex.value < 0) return
  const characters = (projectData.value.characters || []).map((item, index) => (
    index === editingCharacterIndex.value ? cloneCharacter(characterDraft.value) : cloneCharacter(item)
  ))
  isSavingCharacterReview.value = true
  characterReviewMessage.value = ''
  try {
    const res = await updateNovelProject(projectData.value.project_id, {
      characters,
      character_review_reason: t('novel.step2.manualReviewReason')
    })
    if (res.success) {
      projectData.value = res.data
      editingCharacterIndex.value = -1
      characterDraft.value = {}
      characterReviewMessage.value = t('novel.step2.reviewSaved')
      await loadCharacterReviewHistory()
      if (characterReviewHistory.value.length) await showCharacterReviewDiff(characterReviewHistory.value[0])
    }
  } catch (e) {
    characterReviewMessage.value = e.message || t('novel.step2.reviewSaveFailed')
  } finally {
    isSavingCharacterReview.value = false
  }
}

const continueAfterCharacterReview = async () => {
  if (hasUnsavedCharacterReview.value) await saveCharacterReview()
  if (isSavingCharacterReview.value || hasUnsavedCharacterReview.value) return
  await startNarrativeConfigGeneration()
}

const goToChapterView = () => {
  router.push({ name: 'NovelChapter', params: { projectId: projectData.value.project_id } })
}

const goToStyleController = () => {
  router.push({ name: 'NovelStyleController', params: { projectId: projectData.value.project_id } })
}

const goToCheckpointOverview = () => {
  router.push({ name: 'NovelCheckpoints', params: { projectId: projectData.value.project_id } })
}

const init = async () => {
  const pending = getPendingUpload()
  const projectId = route.params.projectId
  if (projectId && projectId !== 'new') {
    await reconnect()
    return
  }
  if (pending.isPending && pending.mode === 'novel' && pending.files?.length) {
    try {
      await createAndBuildProject(pending)
      clearPendingUpload()
    } catch (e) {
      failStep('upload', 'incomplete', e.message)
    }
  } else failStep('upload', 'incomplete')
}

onMounted(init)
onUnmounted(() => { disposed = true; clearTimers() })
</script>

<style scoped>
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
.header-center { position: absolute; left: 50%; transform: translateX(-50%); }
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
.switch-btn.active { background: #FFF; color: #000; box-shadow: 0 2px 4px rgba(0,0,0,0.05); }
.header-right { display: flex; align-items: center; gap: 16px; }
.workflow-step { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.step-num { font-family: 'JetBrains Mono', monospace; font-weight: 700; color: #999; }
.step-name { font-weight: 700; color: #000; }
.step-divider { width: 1px; height: 14px; background-color: #E0E0E0; }
.status-indicator { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #666; font-weight: 500; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #CCC; }
.status-indicator.processing .dot { background: #FF5722; animation: pulse 1s infinite; }
.badge.failed, .status-indicator.error { background: #fff0e9; color: #a03618; }
.status-indicator.error .dot { background: #bf4625; }
.recovery-panel { border: 1px solid #efb99f; background: #fff8f3; padding: 18px; border-radius: 12px; margin-bottom: 16px; color:#873316; line-height:1.65; overflow-wrap:anywhere; }
.recovery-panel p { margin: 6px 0; font-size: 13px; }
.recovery-actions { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.recovery-actions .action-btn { width:auto; padding:9px 14px; margin:0; font-size:13px; }
.status-indicator.completed .dot { background: #4CAF50; }
@keyframes pulse { 50% { opacity: 0.5; } }
.content-area { flex: 1; display: flex; position: relative; overflow: hidden; }
.panel-wrapper {
  height: 100%;
  overflow: hidden;
  transition: width 0.4s cubic-bezier(0.25, 0.8, 0.25, 1), opacity 0.3s ease, transform 0.3s ease;
  will-change: width, opacity, transform;
}
.panel-wrapper.left { border-right: 1px solid #EAEAEA; }
.novel-workbench { height: 100%; overflow-y: auto; padding: 24px; background: #FAFAFA; }
.step-card {
  background: #FFF;
  border-radius: 8px;
  padding: 20px;
  box-shadow: 0 2px 8px rgba(0,0,0,0.04);
  border: 1px solid #EAEAEA;
}
.step-card.active { border-color: #FF5722; box-shadow: 0 4px 12px rgba(255, 87, 34, 0.08); }
.card-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }
.step-info { display: flex; align-items: center; gap: 12px; }
.step-title { font-weight: 600; font-size: 14px; letter-spacing: 0.5px; }
.badge { font-size: 10px; padding: 4px 8px; border-radius: 4px; font-weight: 600; text-transform: uppercase; }
.badge.success { background: #E8F5E9; color: #2E7D32; }
.badge.processing { background: #FF5722; color: #FFF; }
.badge.pending { background: #F5F5F5; color: #999; }
.api-note { font-family: 'JetBrains Mono', monospace; font-size: 10px; color: #999; margin-bottom: 8px; }
.description { font-size: 12px; color: #666; line-height: 1.5; margin-bottom: 16px; }
.info-card, .done-box {
  background: #FAFAFA;
  border: 1px solid #EEE;
  border-radius: 8px;
  padding: 14px;
  margin-bottom: 16px;
}
.info-row { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 8px; font-size: 12px; }
.info-label { color: #888; }
.info-value { color: #111; text-align: right; }
.mono { font-family: 'JetBrains Mono', monospace; }
.tags-container { margin-top: 12px; }
.tag-label { display: block; font-size: 10px; color: #AAA; margin-bottom: 8px; font-weight: 600; }
.tags-list { display: flex; flex-wrap: wrap; gap: 8px; }
.entity-tag {
  background: #F5F5F5;
  border: 1px solid #EEE;
  padding: 4px 10px;
  border-radius: 4px;
  font-size: 11px;
  color: #333;
  font-family: 'JetBrains Mono', monospace;
}
.stats-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
.stat-card { background: #FAFAFA; border: 1px solid #EEE; border-radius: 8px; padding: 12px; }
.stat-value { display: block; font-size: 20px; font-weight: 700; color: #111; }
.stat-label { font-size: 11px; color: #777; }
.action-btn {
  margin-top: 16px;
  width: 100%;
  border: none;
  background: #111;
  color: #FFF;
  border-radius: 8px;
  padding: 12px 16px;
  font-weight: 700;
  cursor: pointer;
}
.secondary-action { background: #FFF; color: #111; border: 1px solid #DDD; }
.task-progress-card {
  background: #FFF;
  border: 1px solid #EEE;
  border-radius: 8px;
  padding: 16px;
  margin: 16px 0;
}
.task-progress-card h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: #111;
}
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
  margin: 0;
}
.progress-detail {
  margin-top: 12px;
  font-size: 13px;
  color: #888;
}
.stage-name { font-weight: 600; color: #555; }
.stage-item { margin-left: 8px; }
.review-message {
  background: #FFF7ED;
  border: 1px solid #FED7AA;
  border-radius: 8px;
  color: #9A3412;
  font-size: 12px;
  padding: 10px 12px;
  margin: 12px 0;
}
.character-list { display: grid; gap: 12px; margin-top: 16px; }
.character-card { background: #FAFAFA; border: 1px solid #EEE; border-radius: 8px; padding: 14px; }
.character-card.editing { background: #FFF; border-color: #111; box-shadow: 0 6px 16px rgba(0,0,0,0.06); }
.character-top { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 10px; }
.character-name { font-size: 14px; font-weight: 700; color: #111; }
.character-role { font-size: 12px; color: #777; }
.character-actions { display: flex; align-items: flex-start; gap: 8px; }
.character-badge { font-size: 10px; padding: 4px 8px; border-radius: 999px; background: #111; color: #FFF; height: fit-content; }
.tiny-action {
  border: 1px solid #DDD;
  background: #FFF;
  color: #111;
  border-radius: 999px;
  padding: 4px 9px;
  font-size: 10px;
  font-weight: 700;
  cursor: pointer;
}
.character-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 12px; font-size: 12px; color: #444; }
.character-grid span { color: #888; }
.character-editor { display: grid; gap: 10px; }
.edit-field { display: grid; gap: 6px; }
.edit-field label { font-size: 11px; font-weight: 700; color: #777; }
.edit-field input,
.edit-field textarea {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #DDD;
  border-radius: 6px;
  padding: 8px 10px;
  font: inherit;
  font-size: 12px;
  color: #111;
  background: #FFF;
}
.edit-field textarea { resize: vertical; min-height: 56px; }
.editor-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.compact-action { margin-top: 4px; padding: 10px 12px; }
.review-gate { border-color: #DDD; background: #FFF; }
.review-history-panel {
  border: 1px solid #EEE;
  border-radius: 8px;
  background: #FFF;
  padding: 14px;
  margin-top: 16px;
}
.review-history-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.review-history-header h3 { margin: 0; font-size: 14px; color: #111; }
.review-history-header p { margin: 4px 0 0; font-size: 12px; color: #777; }
.review-history-list { display: grid; gap: 8px; }
.review-history-item {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(120px, 0.9fr) auto;
  gap: 8px;
  align-items: center;
  border: 1px solid #EEE;
  border-radius: 8px;
  background: #FAFAFA;
  padding: 8px 10px;
  cursor: pointer;
  text-align: left;
}
.review-history-item.active { border-color: #111; background: #FFF; }
.review-id { font-family: 'JetBrains Mono', monospace; font-size: 11px; color: #111; overflow: hidden; text-overflow: ellipsis; }
.review-time, .review-stats { font-size: 11px; color: #777; }
.review-diff-box { margin-top: 12px; border: 1px solid #EEE; border-radius: 8px; overflow: hidden; }
.review-diff-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-bottom: 1px solid #EEE;
  background: #FAFAFA;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
}
.rollback-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.tiny-action.danger { border-color: #FCA5A5; color: #991B1B; background: #FEF2F2; }
.diff-preview {
  margin: 0;
  max-height: 260px;
  overflow: auto;
  padding: 12px;
  background: #111;
  color: #E5E7EB;
  font-size: 11px;
  line-height: 1.45;
  white-space: pre-wrap;
}
.done-box p { margin: 0 0 12px; color: #555; font-size: 12px; }
</style>
