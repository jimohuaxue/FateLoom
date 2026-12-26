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
          <span class="step-num">Step 4/5</span>
          <span class="step-name">{{ $t('novel.step4.chapterReview') }}</span>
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
          :currentPhase="4"
          @refresh="refreshGraph"
          @toggle-maximize="toggleMaximize('graph')"
        />
      </div>

      <div class="panel-wrapper right" :style="rightPanelStyle">
        <div class="review-panel">
          <!-- Loading State -->
          <div v-if="loading" class="review-loading">
            <div class="spinner-lg"></div>
            <p>{{ $t('common.loading') }}</p>
          </div>

          <!-- Error State -->
          <div v-else-if="error" class="review-error">
            <p class="error-text">{{ error }}</p>
            <button class="btn-primary" @click="loadData">{{ $t('common.retry') }}</button>
          </div>

          <!-- Chapter Review Content -->
          <div v-else-if="chapterData" class="review-content">
            <!-- Chapter Header -->
              <div class="review-header-block">
                <div class="review-meta">
                  <span class="review-tag">{{ statusText }}</span>
                  <span v-if="chapterData.narrative_state_confirmed" class="review-tag" style="background:#1976D2">Confirmed</span>
                  <span class="review-id">Chapter #{{ chapterData.chapter_number }}</span>
                </div>
              <div v-if="recovery" class="recovery-note" role="status">
                <strong>{{ t('novel.recovery.draftFound') }}</strong>
                <span>{{ new Date(recovery.saved_at).toLocaleString() }} · {{ recovery.title }}</span>
                <p v-if="recovery.base_updated_at !== chapterData.updated_at">{{ t('novel.recovery.baseChanged') }}</p>
                <p class="recovery-preview">{{ recovery.draft_text.slice(0,140) }}</p>
                <div class="review-actions inline-actions">
                  <button class="btn-secondary restore-draft" :disabled="savingChapter || regeneratingChapter" @click="restoreDraft">{{ t('novel.recovery.recover') }}</button>
                  <button class="danger-btn discard-draft" :disabled="savingChapter || regeneratingChapter" @click="confirmDiscard">{{ t('novel.recovery.discard') }}</button>
                </div>
              </div>
              <p v-if="chapterData.status === 'failed' && !regeneratingChapter" role="alert" class="diff-error">
                {{ chapterData.generation_failure === 'interrupted' ? t('novel.recovery.interrupted') :
                   chapterData.generation_failure === 'missing' ? t('novel.recovery.missing') : t('novel.recovery.chapterFailed') }}
              </p>
              <input v-model="editableTitle" :disabled="editorLocked" @input="onEdit" class="review-title-input" :placeholder="$t('novel.step4.chapterReview')" />
              <textarea v-model="editableSummary" :disabled="editorLocked" @input="onEdit" class="review-summary-input" :placeholder="$t('novel.step4.chapterSummary')"></textarea>
              <div class="review-stats">
                <span class="stat-item">{{ $t('novel.chapter.wordCount') }}: {{ chapterData.word_count ?? 0 }}</span>
                <span class="stat-divider">|</span>
                <span class="stat-item">{{ $t('novel.chapter.sceneCount') }}: {{ chapterData.scenes?.length || '-' }}</span>
                <span class="stat-divider">|</span>
                <span class="stat-item">{{ $t('novel.chapter.characterCount') }}: {{ chapterData.characters?.length || chapterData.character_outputs?.length || '-' }}</span>
              </div>
            </div>

            <div class="review-divider"></div>

            <!-- Draft Text Section -->
            <div class="review-section">
              <h2 class="section-heading">{{ $t('novel.step4.draftText') }}</h2>
              <p v-if="unfinished.length" role="alert" class="diff-error">{{ t('rewrite.steps',{steps:unfinished.join(' · ')}) }}</p>
              <p v-if="lengthNotice" class="writeback-desc" role="status">{{ lengthNotice }}</p>
              <div class="draft-strip" aria-live="polite">
                <span>{{ t('novel.recovery.wordCount', { n: Array.from(editableDraftText).length }) }}</span>
                <span class="draft-status" :class="{ warning: draftError }">{{ draftError || draftStatus }}</span>
              </div>
              <textarea ref="manuscriptInput" v-model="editableDraftText" :disabled="editorLocked" @input="onEdit" class="draft-editor"
                        @compositionstart="rewrite.composing = true" @compositionend="rewrite.composing = false"></textarea>
              <SelectionRewrite :tool="rewrite" :locked="editorLocked" />
              <p v-if="sourceWarning" role="status" class="diff-error">{{ sourceWarning }}</p>
              <div class="review-actions inline-actions">
                <button class="btn-secondary save-manuscript" @click="saveChapterEdits" :disabled="editorLocked || !dirty">{{ savingChapter ? '...' : t('novel.recovery.save') }}</button>
                <button class="danger-btn" @click="regenerateCurrentChapter" :disabled="replacementBlocked">
                  {{ regeneratingChapter ? $t('novel.step4.regeneratingChapter') : $t('novel.step4.regenerateChapter') }}
                </button>
              </div>
              <p v-if="dirty || recovery" class="writeback-desc">{{ t('novel.recovery.draftHelp') }}</p>
              <p v-if="narrativeDirty" class="writeback-desc">{{ t('novel.step4.narrativeEditsHelp') }}</p>
              <div v-if="regeneratingChapter" class="regenerate-progress">
                <div class="regenerate-progress-head">
                  <span>{{ regenerateProgressMessage || $t('novel.step4.regeneratingChapter') }}</span>
                  <strong>{{ regenerateProgress }}%</strong>
                </div>
                <div class="progress-bar-container slim">
                  <div class="progress-bar" :style="{ width: regenerateProgress + '%' }"></div>
                </div>
              </div>
              <div v-if="regenerateError" class="diff-error regenerate-error" role="alert">
                {{ regenerateError }}
                <button v-if="refreshRequired" class="btn-secondary" @click="reloadGeneration">{{ t('novel.recovery.refresh') }}</button>
              </div>
              <p class="writeback-desc">{{ $t('novel.step4.regenerateChapterDesc') }}</p>
            </div>

            <div class="review-divider"></div>

            <ChapterUsage :project-id="currentProjectId" :chapter-id="currentChapterId" :revision="`${chapterData.updated_at}-${meterRevision}`" />
            <ContinuityPanel ref="continuityPanel" :project-id="currentProjectId" :chapter-id="currentChapterId"
                             :revision="chapterData.updated_at" :disabled="editorLocked" :unsaved="dirty" @metered="meterRevision++" @jump="jumpToSource" />
            <!-- Chapter Draft Version History -->
            <div class="review-section version-section">
              <div class="history-header">
                <div>
                  <h2 class="section-heading">{{ $t('novel.step4.chapterVersionHistory') }}</h2>
                  <p class="writeback-desc">{{ $t('novel.step4.chapterVersionHistoryDesc') }}</p>
                </div>
                <button class="btn-secondary tiny-btn" @click="loadChapterVersions" :disabled="versionsLoading">
                  {{ versionsLoading ? '...' : $t('common.retry') }}
                </button>
              </div>
              <div v-if="versionError" class="history-error">{{ versionError }}</div>
              <div v-else-if="versionsLoading" class="history-loading">{{ $t('common.loading') }}</div>
              <div v-else-if="!chapterVersions.length" class="history-empty">{{ $t('novel.step4.noChapterVersions') }}</div>
              <div v-else class="version-list">
                <button
                  v-for="version in chapterVersions"
                  :key="version.version_id"
                  class="version-item"
                  :class="{ active: selectedVersionId === version.version_id }"
                  @click="loadVersionDiff(version.version_id)"
                >
                  <div class="version-main">
                    <div class="version-topline">
                      <span class="history-id">{{ version.version_id }}</span>
                      <span class="history-current">{{ version.reason || '-' }}</span>
                    </div>
                    <div class="history-meta">
                      <span>{{ version.created_at || '-' }}</span>
                      <span>{{ $t('novel.chapter.wordCount') }}: {{ version.word_count || 0 }}</span>
                    </div>
                    <div class="version-preview">{{ version.draft_preview || '-' }}</div>
                  </div>
                  <span class="history-action">{{ $t('novel.step4.viewCheckpointDiff') }}</span>
                </button>
              </div>
              <div v-if="selectedVersionId" class="diff-viewer version-diff-viewer">
                <div class="diff-header">
                  <span>{{ selectedVersionId }}</span>
                  <button class="danger-btn tiny-btn" @click="restoreSelectedVersion" :disabled="!canRestoreVersion">
                    {{ restoringVersion ? '...' : $t('novel.step4.restoreChapterVersion') }}
                  </button>
                </div>
                <pre v-if="versionDiff" class="diff-content">{{ versionDiff }}</pre>
                <div v-else-if="versionPreview.diff === ''" class="diff-empty">{{ t('novel.step4.noVersionChanges') }}</div>
                <div v-else class="diff-empty">{{ versionDiffLoading ? $t('common.loading') : $t('novel.step4.noDiffLoaded') }}</div>
              </div>
            </div>

            <div class="review-divider"></div>

            <!-- Next Chapter Hook -->
            <div v-if="chapterData.next_chapter_hook" class="review-section">
              <h2 class="section-heading">{{ $t('novel.step4.nextChapterHook') }}</h2>
              <div class="hook-content">{{ chapterData.next_chapter_hook }}</div>
            </div>

            <!-- Narrative State Writeback Section -->
            <div v-if="narrativeStateUpdate && hasStateChanges" class="review-section writeback-section">
              <h2 class="section-heading">{{ $t('novel.step4.confirmStateWriteBack') }}</h2>
              <p class="writeback-desc">{{ $t('novel.step4.stateWriteBackDesc') }}</p>

              <!-- NPC State Changes -->
              <div v-if="narrativeStateUpdate.character_states?.length" class="state-block">
                <h3 class="state-label">{{ $t('novel.step4.npcStateLabel') }}</h3>
                <div class="state-cards">
                  <div v-for="(npc, idx) in narrativeStateUpdate.character_states" :key="idx" class="state-card">
                    <span class="state-name">{{ npc.name || `Character ${idx + 1}` }}</span>
                    <div v-if="npc.current_emotion || npc.emotion" class="state-detail">
                      <span class="detail-key">{{ $t('novel.step2.charCardEmotion') }}:</span>
                      <input class="detail-input" :disabled="editorLocked" :value="npc.current_emotion || npc.emotion || ''" @input="updateNarrativeField(['character_states', idx, 'current_emotion'], $event.target.value)" />
                    </div>
                    <div v-if="npc.current_goal || npc.goal_update" class="state-detail">
                      <span class="detail-key">Goal:</span>
                      <input class="detail-input" :disabled="editorLocked" :value="npc.current_goal || npc.goal_update || ''" @input="updateNarrativeField(['character_states', idx, 'current_goal'], $event.target.value)" />
                    </div>
                    <div v-if="npc.relationship_changes || npc.relationship_update" class="state-detail">
                      <span class="detail-key">{{ $t('novel.step4.relationshipLabel') }}:</span>
                      <span class="detail-value">{{ formatJson(npc.relationship_changes || npc.relationship_update) }}</span>
                    </div>
                  </div>
                </div>
              </div>

              <!-- Foreshadowing Changes -->
              <div v-if="narrativeStateUpdate.foreshadowing?.length" class="state-block">
                <h3 class="state-label">{{ $t('novel.step4.foreshadowingLabel') }}</h3>
                <div class="foreshadowing-list">
                  <div v-for="(fs, idx) in narrativeStateUpdate.foreshadowing" :key="idx" class="foreshadowing-item">
                    <span class="fs-type" :class="fs.type || 'planted'">{{ fs.type || 'planted' }}</span>
                    <input class="detail-input fs-input" :disabled="editorLocked" :value="fs.description || fs.content || ''" @input="updateNarrativeField(['foreshadowing', idx, 'description'], $event.target.value)" />
                  </div>
                </div>
              </div>

              <!-- Timeline Changes -->
              <div v-if="narrativeStateUpdate.timeline != null" class="state-block">
                <h3 class="state-label">{{ $t('novel.step4.timelineLabel') }}</h3>
                <textarea class="timeline-editor" :disabled="editorLocked" :value="formatJson(narrativeStateUpdate.timeline)" @input="updateNarrativeField(['timeline'], $event.target.value)" />
              </div>

              <!-- Reader Known Facts -->
              <div v-if="narrativeStateUpdate.reader_known_facts?.length" class="state-block">
                <h3 class="state-label">{{ $t('novel.step4.readerFactsLabel') }}</h3>
                <ul class="facts-list">
                  <li v-for="(fact, idx) in narrativeStateUpdate.reader_known_facts" :key="idx">
                    <input class="detail-input" :disabled="editorLocked" :value="fact" @input="updateNarrativeField(['reader_known_facts', idx], $event.target.value)" />
                  </li>
                </ul>
              </div>

              <!-- Confirm Button -->
              <div class="writeback-actions">
                <button 
                  class="btn-primary" 
                  @click="confirmWriteBack"
                  :disabled="mustSave || regeneratingChapter || confirming"
                >
                  {{ confirming ? '...' : $t('novel.chapter.confirmState') }}
                </button>
                <button class="btn-secondary" @click="skipWriteBack">
                  {{ $t('novel.chapter.rejectState') }}
                </button>
                <button v-if="narrativeDirty" class="btn-secondary" :disabled="editorLocked" @click="resetNarrativeEdits">
                  {{ t('novel.step4.resetNarrativeEdits') }}
                </button>
              </div>
            </div>

            <!-- State Checkpoint / Diff -->
            <div v-if="checkpointEntries.length" class="review-section checkpoint-section">
              <h2 class="section-heading">{{ $t('novel.step4.stateCheckpoint') }}</h2>
              <p class="writeback-desc">{{ $t('novel.step4.stateCheckpointDesc') }}</p>
              <div class="checkpoint-grid">
                <div v-for="item in checkpointEntries" :key="item.key" class="checkpoint-item">
                  <span class="checkpoint-key">{{ checkpointLabel(item.key) }}</span>
                  <code class="checkpoint-path">{{ item.value }}</code>
                </div>
              </div>
              <div class="diff-viewer">
                <div class="diff-header">
                  <span>{{ $t('novel.step4.checkpointDiffPreview') }}</span>
                  <div class="diff-actions">
                    <button class="btn-secondary tiny-btn" @click="loadCheckpointDiff" :disabled="diffLoading || rollingBack">
                      {{ diffLoading ? '...' : $t('novel.step4.refreshDiff') }}
                    </button>
                    <button class="danger-btn tiny-btn" @click="rollbackState" :disabled="replacementBlocked || !canRollback">
                      {{ rollingBack ? '...' : $t('novel.step4.rollbackState') }}
                    </button>
                  </div>
                </div>
                <div v-if="rollbackMessage" class="rollback-message">{{ rollbackMessage }}</div>
                <div v-if="diffError" class="diff-error">{{ diffError }}</div>
                <pre v-else-if="checkpointDiff" class="diff-content">{{ checkpointDiff }}</pre>
                <div v-else class="diff-empty">{{ $t('novel.step4.noDiffLoaded') }}</div>
              </div>

              <div class="checkpoint-history-panel">
                <div class="history-header">
                  <h3 class="history-heading">{{ $t('novel.step4.checkpointHistory') }}</h3>
                  <div class="diff-actions">
                    <button class="btn-secondary tiny-btn" @click="goToCheckpointOverview">
                      {{ $t('novel.step4.checkpointOverview') }}
                    </button>
                    <button class="btn-secondary tiny-btn" @click="loadCheckpointHistory" :disabled="historyLoading">
                      {{ historyLoading ? '...' : $t('common.retry') }}
                    </button>
                  </div>
                </div>
                <div v-if="historyError" class="history-error">{{ historyError }}</div>
                <div v-else-if="historyLoading" class="history-loading">{{ $t('common.loading') }}</div>
                <div v-else-if="!checkpointHistory.length" class="history-empty">{{ $t('novel.step4.noCheckpointHistory') }}</div>
                <div v-else class="history-list">
                  <button
                    v-for="item in checkpointHistory"
                    :key="item.checkpoint_id"
                    class="history-item"
                    :class="{ active: selectedCheckpointId === item.checkpoint_id }"
                    @click="loadCheckpointDiffById(item.checkpoint_id)"
                  >
                    <div class="history-main">
                      <div class="history-topline">
                        <span class="history-id">{{ item.checkpoint_id }}</span>
                        <span v-if="item.is_current" class="history-current">{{ $t('novel.step4.currentCheckpoint') }}</span>
                      </div>
                      <div class="history-meta">
                        <span>{{ $t('novel.step4.checkpointCreatedAt') }}: {{ item.created_at || '-' }}</span>
                        <span>{{ $t('novel.step4.checkpointStrategy') }}: {{ item.merge_strategy || '-' }}</span>
                      </div>
                      <div class="history-meta">
                        <span>{{ item.chapter_id || '-' }}</span>
                        <span>{{ item.manifest_file || '-' }}</span>
                      </div>
                    </div>
                    <span class="history-action">{{ $t('novel.step4.viewCheckpointDiff') }}</span>
                  </button>
                </div>
              </div>
            </div>

            <!-- No state changes -->
            <div v-if="!narrativeStateUpdate" class="review-section">
              <p class="no-changes">No narrative state changes to write back.</p>
            </div>

            <div class="review-divider"></div>

            <!-- Structured Consistency Checks -->
            <div v-if="checkCards.length" class="review-section">
              <h2 class="section-heading">{{ $t('novel.step4.consistencyChecks') }}</h2>
              <div class="check-grid">
                <div v-for="card in checkCards" :key="card.key" class="check-card" :class="riskClass(card.data)">
                  <div class="check-card-header">
                    <span class="check-title">{{ card.title }}</span>
                    <span class="risk-badge">{{ riskLabel(card.data) }}</span>
                  </div>
                  <div class="check-summary">{{ checkSummary(card.data) }}</div>
                  <div v-if="checkItems(card.data).length" class="check-items">
                    <div v-for="(item, idx) in checkItems(card.data)" :key="idx" class="check-item">
                      {{ item }}
                    </div>
                  </div>
                  <details class="raw-details">
                    <summary>{{ $t('novel.step4.rawJson') }}</summary>
                    <pre>{{ formatJson(card.data) }}</pre>
                  </details>
                </div>
              </div>
            </div>

            <!-- Agent Logs -->
            <div v-if="agentLogs.length" class="review-section">
              <h2 class="section-heading">{{ $t('novel.step4.agentLogs') }}</h2>
              <div class="agent-log-list">
                <details v-for="(log, idx) in agentLogs" :key="idx" class="agent-log-item">
                  <summary class="log-stage">{{ agentLogLabel(log.stage || log.agent || `Step ${idx + 1}`) }}</summary>
                  <pre class="log-content">{{ prettyLogContent(log.content || log.output || log.summary || log.message || '') }}</pre>
                </details>
              </div>
            </div>

            <!-- Navigation Actions -->
            <div class="review-actions">
              <button class="btn-secondary" @click="goToChapterGeneration">
                {{ $t('novel.step4.continueNextChapter') }}
              </button>
              <button class="btn-secondary" @click="goToCheckpointOverview">
                {{ $t('novel.step4.checkpointOverview') }}
              </button>
              <button class="danger-btn" @click="regenerateCurrentChapter" :disabled="replacementBlocked">
                {{ regeneratingChapter ? $t('novel.step4.regeneratingChapter') : $t('novel.step4.regenerateChapter') }}
              </button>
              <button class="btn-primary" @click="goToInteraction">
                {{ $t('novel.step4.goToInteraction') }} →
              </button>
            </div>
          </div>

          <!-- No chapter data -->
          <div v-else class="review-empty">
            <p>No chapter data available.</p>
            <button class="btn-primary" @click="router.push('/')">Go Home</button>
          </div>
        </div>
      </div>
    </main>

    <ConfirmModal
      v-model="confirmDialog.open"
      :title="confirmDialog.title"
      :message="confirmDialog.message"
      :confirm-text="confirmDialog.confirmText"
      :cancel-text="$t('common.cancel')"
      variant="danger"
      @confirm="confirmDialog.onConfirm"
    />
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useI18n } from 'vue-i18n'
import GraphPanel from '../components/GraphPanel.vue'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import ChapterUsage from '../components/ChapterUsage.vue'
import ContinuityPanel from '../components/ContinuityPanel.vue'
import SelectionRewrite from '../components/SelectionRewrite.vue'
import { useSelectionRewrite } from '../composables/useSelectionRewrite'
import {
  getNovelProject,
  getChapter,
  getGraphData,
  confirmNarrativeState,
  getChapterAgentLog,
  listChapterCheckpoints,
  getChapterCheckpointDiff,
  getChapterCheckpointDiffById,
  rollbackNarrativeState,
  updateChapter, getRecoveryDraft, putRecoveryDraft, deleteRecoveryDraft,
  listChapterVersions,
  getChapterVersionDiff,
  restoreChapterVersion,
  regenerateChapter,
} from '../api/novel'
import { getTaskStatus } from '../api/graph'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const currentProjectId = ref(route.params.projectId)
const currentChapterId = ref(route.params.chapterId)
const projectData = ref(null)
const chapterData = ref(null)
const manuscriptInput = ref(null)
const continuityPanel = ref(null)
const sourceWarning = ref('')

async function jumpToSource({chapterId, quote}) {
  if (!chapterId || !quote) return
  if (chapterId !== currentChapterId.value) {
    const cancelled = await router.push({name:'NovelReview', params:{projectId:currentProjectId.value, chapterId}})
    if (cancelled) return
  }
  await nextTick()
  if (chapterId !== currentChapterId.value) return
  const input = manuscriptInput.value
  const start = input?.value.indexOf(quote) ?? -1
  if (start < 0 || input.disabled) {
    sourceWarning.value = t('usage.jumpFailed')
    return
  }
  sourceWarning.value = ''
  input.focus({preventScroll:true})
  input.setSelectionRange(start, start + quote.length)
  input.scrollIntoView({block:'center'})
}
const agentLogs = ref([])
const graphData = ref(null)
const graphLoading = ref(false)
const viewMode = ref('workbench')
const loading = ref(true)
const error = ref('')
const confirming = ref(false)
const savingChapter = ref(false)
const diffLoading = ref(false)
const rollingBack = ref(false)
const checkpointDiff = ref('')
const diffError = ref('')
const rollbackMessage = ref('')
const historyLoading = ref(false)
const historyError = ref('')
const checkpointHistory = ref([])
const selectedCheckpointId = ref('')
const editableTitle = ref('')
const editableSummary = ref('')
const editableDraftText = ref('')
const chapterVersions = ref([])
const versionsLoading = ref(false)
const versionError = ref('')
const versionPreview = ref(null)
const selectedVersionId = computed(() => versionPreview.value?.versionId || '')
const versionDiff = computed(() => versionPreview.value?.diff ?? '')
const versionDiffLoading = computed(() => Boolean(versionPreview.value?.loading))
const restoringVersion = ref(false)
const regeneratingChapter = ref(false)
const regenerateTaskId = ref('')
const regenerateProgress = ref(0)
const regenerateProgressMessage = ref('')
const regenerateError = ref('')
const refreshRequired = ref(false)
let regenerateTimer = null
let generationEpoch = 0
const confirmDialog = ref({
  open: false,
  title: '',
  message: '',
  confirmText: '',
  onConfirm: () => {}
})

const currentCheckpointId = computed(() => {
  const manifest = chapterData.value?.narrative_state_checkpoint?.manifest || ''
  return manifest ? manifest.replace(/\.json$/, '') : ''
})

const editableNarrativeState = ref(null)
const initialNarrativeState = ref('null')
const narrativeDirty = computed(() => JSON.stringify(editableNarrativeState.value) !== initialNarrativeState.value)

function resetNarrativeEdits() {
  editableNarrativeState.value = JSON.parse(initialNarrativeState.value)
}

const narrativeStateUpdate = computed(() => {
  if (editableNarrativeState.value) return editableNarrativeState.value
  if (!chapterData.value?.narrative_state_update) return null
  return chapterData.value.narrative_state_update
})

const hasStateChanges = computed(() => {
  const ns = narrativeStateUpdate.value
  if (!ns) return false
  return !!(
    (ns.character_states && ns.character_states.length) ||
    (ns.foreshadowing && ns.foreshadowing.length) ||
    ns.timeline != null ||
    (ns.reader_known_facts && ns.reader_known_facts.length)
  )
})

const checkpointEntries = computed(() => {
  const checkpoint = chapterData.value?.narrative_state_checkpoint || {}
  return Object.entries(checkpoint)
    .filter(([, value]) => value)
    .map(([key, value]) => ({ key, value }))
})

const canRollback = computed(() => {
  const checkpoint = chapterData.value?.narrative_state_checkpoint || {}
  return !!checkpoint.before && chapterData.value?.narrative_state_writeback_status !== 'rolled_back'
})

const checkCards = computed(() => {
  if (!chapterData.value) return []
  const cards = [
    { key: 'worldview_check', title: t('novel.step4.worldviewCheckResult'), data: chapterData.value.worldview_check },
    { key: 'timeline_check', title: t('novel.step4.timelineCheckResult'), data: chapterData.value.timeline_check },
    { key: 'knowledge_permission_check', title: t('novel.step4.knowledgePermissionCheckResult'), data: chapterData.value.knowledge_permission_check },
    { key: 'foreshadowing_check', title: t('novel.step4.foreshadowingCheckResult'), data: chapterData.value.foreshadowing_check },
    { key: 'style_polish', title: t('novel.step4.stylePolishResult'), data: chapterData.value.style_polish },
    { key: 'character_arc_check', title: t('novel.step4.characterArcCheckResult'), data: chapterData.value.character_arc_check },
    { key: 'reader_experience_check', title: t('novel.step4.readerExperienceCheckResult'), data: chapterData.value.reader_experience_check },
    { key: 'author_preference_learning', title: t('novel.step4.authorPreferenceLearningResult'), data: chapterData.value.author_preference_learning },
  ]
  return cards.filter(card => card.data && (typeof card.data !== 'object' || Object.keys(card.data).length))
})

const statusClass = computed(() => {
  if (confirming.value || regeneratingChapter.value) return 'processing'
  if (chapterData.value?.status === 'failed') return 'error'
  if (chapterData.value) return 'completed'
  if (error.value) return 'error'
  return 'processing'
})

const statusText = computed(() => {
  if (regeneratingChapter.value) return regenerateProgressMessage.value || t('novel.step4.regeneratingChapter')
  if (confirming.value) return t('common.processing')
  if (chapterData.value?.status === 'failed') return t('common.failed')
  if (chapterData.value) return t('novel.chapter.completed')
  if (error.value) return t('common.error')
  return t('common.loading')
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

const toggleMaximize = (target) => {
  if (viewMode.value === target) {
    viewMode.value = 'split'
  } else {
    viewMode.value = target
  }
}

let loadEpoch = 0
const loadData = async () => {
  rewrite.invalidate()
  rewrite.composing = false
  const epoch = ++loadEpoch
  sourceWarning.value = ''
  confirmDialog.value.open = false
  versionPreview.value = null
  restoringVersion.value = false
  diffLoading.value = historyLoading.value = versionsLoading.value = false
  const chapterId = currentChapterId.value
  loading.value = true
  error.value = ''
  try {
    const projRes = await getNovelProject(currentProjectId.value)
    if (epoch !== loadEpoch) return
    if (projRes.success) {
      projectData.value = projRes.data
      if (projRes.data.graph_id) {
        await loadGraph(projRes.data.graph_id)
        if (epoch !== loadEpoch) return
      }
    } else {
      error.value = projRes.error || 'Failed to load project'
      loading.value = false
      return
    }

    const chapRes = await getChapter(chapterId)
    if (epoch !== loadEpoch) return
    if (chapRes.success) {
      chapterData.value = chapRes.data
      savedAt = null
      dirty.value = false
      recovery.value = null
      draftError.value = ''
      draftStatus.value = ''
      try {
        const draft = await getRecoveryDraft(chapterId)
        if (epoch !== loadEpoch) return
        recovery.value = draft.data
      } catch {
        if (epoch !== loadEpoch) return
        draftError.value = t('novel.recovery.draftUnreadable')
      }
      if (chapRes.data.generation_task_id && !regeneratingChapter.value) {
        regeneratingChapter.value = true
        regenerateTaskId.value = chapRes.data.generation_task_id
        pollRegenerationProgress()
      }
      editableTitle.value = chapRes.data?.title || ''
      editableSummary.value = chapRes.data?.summary || ''
      editableDraftText.value = chapRes.data?.draft_text || chapRes.data?.draft || ''
      initialNarrativeState.value = JSON.stringify(chapRes.data.narrative_state_update ?? null)
      resetNarrativeEdits()
      checkpointDiff.value = ''
      diffError.value = ''
      rollbackMessage.value = ''
      historyError.value = ''
      checkpointHistory.value = []
      selectedCheckpointId.value = currentCheckpointId.value
      try {
        const logRes = await getChapterAgentLog(chapterId)
        if (epoch !== loadEpoch) return
        if (logRes.success) {
          agentLogs.value = logRes.data?.logs || []
        }
      } catch (_) {
        // agent logs are optional
      }
      if (epoch !== loadEpoch) return
      if (chapRes.data?.narrative_state_checkpoint?.diff) {
        await loadCheckpointDiff()
      }
      if (epoch === loadEpoch) await loadCheckpointHistory()
      if (epoch === loadEpoch) await loadChapterVersions()
    } else {
      error.value = chapRes.error || 'Failed to load chapter'
    }
  } catch (e) {
    if (epoch === loadEpoch) error.value = e.message || 'An error occurred'
  } finally {
    if (epoch === loadEpoch) loading.value = false
  }
}

const loadGraph = async (graphId) => {
  const epoch = loadEpoch
  graphLoading.value = true
  try {
    const res = await getGraphData(graphId)
    if (epoch === loadEpoch && res.success) {
      graphData.value = res.data
    }
  } catch (e) {
    console.warn('Failed to load graph:', e)
  } finally {
    if (epoch === loadEpoch) graphLoading.value = false
  }
}

const refreshGraph = () => {
  if (projectData.value?.graph_id) {
    loadGraph(projectData.value.graph_id)
  }
}

const renderDraft = (draft) => {
  if (!draft) return '<p style="color:#999">No draft content available.</p>'
  return draft.replace(/\n\n/g, '</p><p>').replace(/\n/g, '<br>')
}

const formatJson = (obj) => {
  if (!obj) return ''
  if (typeof obj === 'string') return obj
  try {
    return JSON.stringify(obj, null, 2)
  } catch {
    return String(obj)
  }
}

const lengthNotice = computed(() => {
  const range = chapterData.value?.length_adjustment?.target_range
  if (!Array.isArray(range) || range.length !== 2 || !range.every(Number.isFinite)) return ''
  const n = Array.from(editableDraftText.value).length
  const [min, max] = range
  return n < min || n > max ? t('rewrite.outside', {n, min, max}) : ''
})
const unfinished = computed(() => (chapterData.value?.incomplete_steps || []).map(key => {
  if (key === 'narrative_state_update') return t('rewrite.stateUpdate')
  if (key === 'length_adjustment') return t('rewrite.length')
  return checkCards.value.find(card => card.key === key)?.title || key
}))
const missingReport = data => data?.status === 'incomplete' ||
  (data && typeof data === 'object' && !Object.keys(data).length)
const riskLabel = (data) => {
  if (missingReport(data)) return t('rewrite.incomplete')
  if (!data || typeof data !== 'object') return '-'
  if (data.passed === true && !data.risk_level) return t('novel.step4.passed')
  return data.risk_level || (data.passed === false ? t('novel.step4.needReview') : t('novel.step4.passed'))
}

const riskClass = (data) => {
  if (missingReport(data)) return 'risk-medium'
  const risk = String(riskLabel(data)).toLowerCase()
  if (risk.includes('高') || risk.includes('high') || data?.passed === false) return 'risk-high'
  if (risk.includes('中') || risk.includes('medium')) return 'risk-medium'
  return 'risk-low'
}

const checkSummary = (data) => {
  if (missingReport(data)) return t('rewrite.noReport')
  if (!data) return ''
  if (typeof data === 'string') return data
  return data.overall_assessment || data.summary || data.reader_impact || data.assessment || (
    data.passed === false ? t('novel.step4.needReview') : t('novel.step4.noMajorIssue')
  )
}

const flattenCheckItem = (item) => {
  if (item === null || item === undefined) return ''
  if (typeof item === 'string') return item
  if (typeof item === 'number' || typeof item === 'boolean') return String(item)
  const preferred = [
    item.description,
    item.forbidden_fact,
    item.evidence,
    item.reason,
    item.suggestion,
    item.evidence,
    item.segment,
    item.character,
    item.content,
    item.note,
  ].filter(Boolean)
  if (preferred.length) return preferred.join(' · ')
  return JSON.stringify(item)
}

const checkItems = (data) => {
  if (!data || typeof data !== 'object') return []
  const keys = [
    'issues',
    'timeline_risks',
    'permission_violations',
    'premature_reveals',
    'logic_holes',
    'should_payoff',
    'too_obvious',
    'too_hidden',
    'style_notes',
    'arc_changes',
    'ooc_risks',
    'next_arc_suggestions',
    'boring_segments',
    'reader_questions',
    'evidence',
    'suggestions',
  ]
  const items = []
  keys.forEach((key) => {
    const value = data[key]
    if (Array.isArray(value)) {
      value.forEach(item => {
        const text = flattenCheckItem(item)
        if (text) items.push(`[${key}] ${text}`)
      })
    }
  })
  return items.slice(0, 8)
}

const checkpointLabel = (key) => {
  const map = {
    before: t('novel.step4.checkpointBefore'),
    update: t('novel.step4.checkpointUpdate'),
    after: t('novel.step4.checkpointAfter'),
    diff: t('novel.step4.checkpointDiff'),
    manifest: t('novel.step4.checkpointManifest'),
  }
  return map[key] || key
}

const agentLogLabel = (stage) => {
  const map = {
    planning: t('novel.step4.logPlanning'),
    character_simulation: t('novel.step4.logCharacterSimulation'),
    conflict_push: t('novel.step4.logConflictPush'),
    worldview_check: t('novel.step4.worldviewCheckResult'),
    timeline_check: t('novel.step4.timelineCheckResult'),
    knowledge_permission_check: t('novel.step4.knowledgePermissionCheckResult'),
    foreshadowing_check: t('novel.step4.foreshadowingCheckResult'),
    style_polish: t('novel.step4.stylePolishResult'),
    character_arc_check: t('novel.step4.characterArcCheckResult'),
    reader_experience_check: t('novel.step4.readerExperienceCheckResult'),
    author_preference_learning: t('novel.step4.authorPreferenceLearningResult'),
  }
  return map[stage] || stage
}

const prettyLogContent = (content) => {
  if (!content) return ''
  if (typeof content !== 'string') return formatJson(content)
  try {
    return JSON.stringify(JSON.parse(content), null, 2)
  } catch {
    return content
  }
}

const loadCheckpointDiff = async () => {
  if (!currentChapterId.value) return
  diffLoading.value = true
  diffError.value = ''
  const epoch = loadEpoch
  try {
    const res = await getChapterCheckpointDiff(currentChapterId.value)
    if (epoch !== loadEpoch) return
    if (res?.success) {
      checkpointDiff.value = res.data?.diff || ''
    } else {
      diffError.value = res?.error || t('novel.step4.loadDiffFailed')
    }
  } catch (e) {
    if (epoch !== loadEpoch) return
    diffError.value = e.message || t('novel.step4.loadDiffFailed')
  } finally {
    if (epoch === loadEpoch) diffLoading.value = false
  }
}

const loadCheckpointHistory = async () => {
  if (!currentChapterId.value) return
  historyLoading.value = true
  historyError.value = ''
  const epoch = loadEpoch
  try {
    const res = await listChapterCheckpoints(currentChapterId.value)
    if (epoch !== loadEpoch) return
    if (res?.success) {
      checkpointHistory.value = res.data?.checkpoints || []
      selectedCheckpointId.value = res.data?.current_checkpoint_id || checkpointHistory.value[0]?.checkpoint_id || selectedCheckpointId.value
      if (!selectedCheckpointId.value && checkpointHistory.value.length) {
        selectedCheckpointId.value = checkpointHistory.value[0].checkpoint_id
      }
      if (!checkpointDiff.value && selectedCheckpointId.value) {
        await loadCheckpointDiffById(selectedCheckpointId.value)
      }
    } else {
      historyError.value = res?.error || t('novel.step4.loadHistoryFailed')
    }
  } catch (e) {
    if (epoch !== loadEpoch) return
    historyError.value = e.message || t('novel.step4.loadHistoryFailed')
  } finally {
    if (epoch === loadEpoch) historyLoading.value = false
  }
}

const loadCheckpointDiffById = async (checkpointId) => {
  if (!currentChapterId.value || !checkpointId) return
  diffLoading.value = true
  diffError.value = ''
  selectedCheckpointId.value = checkpointId
  const epoch = loadEpoch
  try {
    const res = await getChapterCheckpointDiffById(currentChapterId.value, checkpointId)
    if (epoch !== loadEpoch) return
    if (res?.success) {
      checkpointDiff.value = res.data?.diff || ''
      rollbackMessage.value = ''
    } else {
      diffError.value = res?.error || t('novel.step4.loadDiffFailed')
    }
  } catch (e) {
    if (epoch !== loadEpoch) return
    diffError.value = e.message || t('novel.step4.loadDiffFailed')
  } finally {
    if (epoch === loadEpoch) diffLoading.value = false
  }
}

const rollbackState = async () => {
  if (!currentChapterId.value || replacementBlocked.value || !canRollback.value) return
  const epoch = loadEpoch
  confirmDialog.value = {
    open: true,
    title: t('novel.step4.rollbackState'),
    message: t('novel.step4.rollbackConfirm'),
    confirmText: t('common.confirm'),
    onConfirm: () => epoch === loadEpoch && doRollbackState(),
  }
}

const doRollbackState = async () => {
  if (replacementBlocked.value || !canRollback.value) return
  rollingBack.value = true
  rollbackMessage.value = ''
  diffError.value = ''
  try {
    const res = await rollbackNarrativeState(currentChapterId.value, {
      reason: 'rollback from review page'
    })
    if (res?.success) {
      rollbackMessage.value = t('novel.step4.rollbackSuccess')
      await loadData()
    } else {
      diffError.value = res?.error || t('novel.step4.rollbackFailed')
    }
  } catch (e) {
    diffError.value = e.message || t('novel.step4.rollbackFailed')
  } finally {
    rollingBack.value = false
  }
}

const loadChapterVersions = async () => {
  if (!currentChapterId.value) return
  versionsLoading.value = true
  versionError.value = ''
  const epoch = loadEpoch
  try {
    const res = await listChapterVersions(currentChapterId.value)
    if (epoch !== loadEpoch) return
    if (res?.success) {
      chapterVersions.value = res.data?.versions || []
    } else {
      versionError.value = res?.error || t('novel.step4.loadChapterVersionsFailed')
    }
  } catch (e) {
    if (epoch !== loadEpoch) return
    versionError.value = e.message || t('novel.step4.loadChapterVersionsFailed')
  } finally {
    if (epoch === loadEpoch) versionsLoading.value = false
  }
}

const loadVersionDiff = async (versionId) => {
  const chapterId = currentChapterId.value
  if (!chapterId || !versionId) return
  // Each selection gets a unique preview, even when returning to the same version.
  versionPreview.value = {chapterId, versionId, loading: true, diff: null}
  const preview = versionPreview.value
  versionError.value = ''
  try {
    const res = await getChapterVersionDiff(chapterId, versionId)
    if (preview !== versionPreview.value) return
    if (res?.success && typeof res.data?.diff === 'string') {
      preview.diff = res.data.diff
    } else {
      versionError.value = res?.error || t('novel.step4.loadDiffFailed')
    }
  } catch (e) {
    if (preview !== versionPreview.value) return
    versionError.value = e.message || t('novel.step4.loadDiffFailed')
  } finally {
    preview.loading = false
  }
}

const canRestoreVersion = computed(() => !replacementBlocked.value && versionPreview.value?.diff != null &&
  versionPreview.value.chapterId === currentChapterId.value)

const restoreSelectedVersion = () => {
  if (!canRestoreVersion.value) return
  const preview = versionPreview.value
  confirmDialog.value = {
    open: true,
    title: t('novel.step4.restoreChapterVersion'),
    message: t('novel.step4.restoreChapterVersionConfirm'),
    confirmText: t('common.confirm'),
    onConfirm: () => doRestoreSelectedVersion(preview),
  }
}

const doRestoreSelectedVersion = async (preview) => {
  if (!canRestoreVersion.value || preview !== versionPreview.value) return
  const epoch = loadEpoch
  restoringVersion.value = true
  versionError.value = ''
  try {
    const res = await restoreChapterVersion(preview.chapterId, preview.versionId)
    if (epoch !== loadEpoch) return
    if (res?.success) {
      await loadData()
    } else {
      versionError.value = res?.error || t('novel.step4.restoreChapterVersionFailed')
    }
  } catch (e) {
    if (epoch !== loadEpoch) return
    versionError.value = e.message || t('novel.step4.restoreChapterVersionFailed')
  } finally {
    if (epoch === loadEpoch) restoringVersion.value = false
  }
}

const regenerateCurrentChapter = () => {
  if (!currentChapterId.value || replacementBlocked.value) return
  regenerateError.value = ''
  if (chapterData.value?.narrative_state_confirmed) {
    regenerateError.value = t('novel.step4.regenerateChapterBlocked')
    return
  }
  const epoch = loadEpoch
  const chapterId = currentChapterId.value
  const revision = chapterData.value?.updated_at
  confirmDialog.value = {
    open: true,
    title: t('novel.step4.regenerateChapter'),
    message: t('novel.step4.regenerateChapterConfirm'),
    confirmText: t('novel.step4.regenerateChapter'),
    onConfirm: () => epoch === loadEpoch && doRegenerateCurrentChapter(chapterId, revision),
  }
}

const doRegenerateCurrentChapter = async (chapterId, revision) => {
  if (!chapterId || currentChapterId.value !== chapterId || replacementBlocked.value) return
  if (chapterData.value?.updated_at !== revision || chapterData.value?.narrative_state_confirmed) return
  const epoch = ++generationEpoch
  regeneratingChapter.value = true
  regenerateProgress.value = 0
  regenerateProgressMessage.value = t('novel.step4.regeneratingChapter')
  regenerateError.value = ''
  try {
    const res = await regenerateChapter(chapterId, {
      base_updated_at: revision,
      version_reason: 'before manual regeneration from review page',
      chapter_request: chapterData.value?.chapter_request || {},
    })
    if (epoch !== generationEpoch) return
    if (!res?.success || !res.data?.task_id) return requireRefresh()
    regenerateTaskId.value = res.data.task_id
    pollRegenerationProgress()
  } catch (e) {
    if (epoch !== generationEpoch) return
    if (!e.status || e.status >= 500) return requireRefresh()
    if (e.status === 409) return requireRefresh(e.message)
    regeneratingChapter.value = false
    regenerateError.value = e.message || t('novel.step4.regenerateChapterFailed')
  }
}

function resetGeneration() {
  ++generationEpoch
  clearTimeout(regenerateTimer)
  regenerateTimer = null
  regeneratingChapter.value = false
  regenerateTaskId.value = ''
  regenerateProgress.value = 0
  regenerateProgressMessage.value = ''
  regenerateError.value = ''
  refreshRequired.value = false
}

const requireRefresh = (message = t('novel.recovery.connection')) => {
  regeneratingChapter.value = false
  refreshRequired.value = true
  regenerateError.value = message
}

const reloadGeneration = async () => {
  if (dirty.value || savingChapter.value) return
  resetGeneration()
  await loadData()
}

const pollRegenerationProgress = () => {
  const epoch = ++generationEpoch
  const taskId = regenerateTaskId.value
  let misses = 0
  clearTimeout(regenerateTimer)
  const check = async () => {
    if (epoch !== generationEpoch) return
    let task
    try {
      task = (await getTaskStatus(taskId)).data
      if (!['pending', 'processing', 'completed', 'failed'].includes(task?.status)) {
        throw new Error('Invalid task status')
      }
    } catch (e) {
      if (epoch !== generationEpoch) return
      if (e.status === 404 || ++misses >= 3) return requireRefresh()
      regenerateTimer = setTimeout(check, misses * 2000)
      return
    }
    if (epoch !== generationEpoch) return
    if (task.status === 'completed' || task.status === 'failed') {
      // Both outcomes change the server revision and release the generation lock.
      return reloadGeneration()
    }
    misses = 0
    regenerateProgress.value = task.progress || 0
    regenerateProgressMessage.value = task.message || ''
    regenerateTimer = setTimeout(check, 2000)
  }
  regenerateTimer = setTimeout(check, 2000)
}

const confirmWriteBack = async () => {
  if (mustSave.value || editorLocked.value) return
  confirming.value = true
  try {
    let normalizedNarrativeState = narrativeStateUpdate.value ? JSON.parse(JSON.stringify(narrativeStateUpdate.value)) : null
    if (normalizedNarrativeState && typeof normalizedNarrativeState.timeline === 'string') {
      try {
        normalizedNarrativeState.timeline = JSON.parse(normalizedNarrativeState.timeline)
      } catch {
        normalizedNarrativeState.timeline = normalizedNarrativeState.timeline
          .split('\n')
          .map(line => line.trim())
          .filter(Boolean)
      }
    }

    const res = await confirmNarrativeState(currentChapterId.value, {
      narrative_state: normalizedNarrativeState
    })
    if (!res.success) {
      error.value = res.error || 'Failed to confirm state writeback'
    } else {
      await loadData()
    }
  } catch (e) {
    error.value = e.message || 'Failed to confirm state writeback'
  } finally {
    confirming.value = false
  }
}

const recovery = ref(null)
const draftStatus = ref('')
const draftError = ref('')
const dirty = ref(false)
const editorLocked = computed(() => Boolean(loading.value || refreshRequired.value || recovery.value || savingChapter.value || regeneratingChapter.value ||
  chapterData.value?.generation_task_id || confirming.value || restoringVersion.value || rollingBack.value))
const editingFact = computed(() => Boolean(continuityPanel.value?.editingFact))
const mustSave = computed(() => Boolean(refreshRequired.value || dirty.value || recovery.value || savingChapter.value || editingFact.value))
const replacementBlocked = computed(() => editorLocked.value || dirty.value || narrativeDirty.value || editingFact.value)
let editRevision = 0
let syncedRevision = 0
let savedAt = null
let draftTimer
let pendingSave = null
const readEdits = () => ({title: editableTitle.value, summary: editableSummary.value,
  draft_text: editableDraftText.value, base_updated_at: chapterData.value.updated_at})

const meterRevision = ref(0)
const rewrite = useSelectionRewrite({
  input: manuscriptInput, text: editableDraftText, locked: editorLocked,
  snapshot: () => ({cid:currentChapterId.value, pid:currentProjectId.value, revision:chapterData.value?.updated_at}),
  prepare: async () => await flushDraft() ? {savedAt} : null,
  change: text => { editableDraftText.value = text; onEdit() },
  metered: () => { meterRevision.value++ },
})
function onEdit() {
  rewrite.invalidate()
  editRevision++
  dirty.value = true
  draftStatus.value = t('novel.recovery.waiting')
  clearTimeout(draftTimer)
  draftTimer = setTimeout(flushDraft, 600)
}

async function flushDraft() {
  // Navigation and the debounce timer may await the same request. Only an
  // acknowledgement for the latest edit lets the router unmount the editor.
  while (dirty.value && editRevision !== syncedRevision) {
    clearTimeout(draftTimer)
    if (editorLocked.value) return false
    if (!pendingSave) pendingSave = saveDraftRevision().finally(() => { pendingSave = null })
    if (!await pendingSave) return false
  }
  return !savingChapter.value
}

async function saveDraftRevision() {
  const revision = editRevision
  draftStatus.value = t('novel.recovery.saving')
  const body = {...readEdits(), saved_at: savedAt}
  try {
    const { data } = await putRecoveryDraft(currentChapterId.value, body)
    savedAt = data.saved_at
    syncedRevision = revision
    draftError.value = ''
    if (revision === editRevision) draftStatus.value = t('novel.recovery.saved')
    return true
  } catch (e) {
    draftError.value = e.status === 409 ? t('novel.recovery.draftConflict') : t('novel.recovery.saveFailed')
    return false
  }
}

function restoreDraft() {
  const draft = recovery.value
  editableTitle.value = draft.title
  editableSummary.value = draft.summary
  editableDraftText.value = draft.draft_text
  savedAt = draft.saved_at
  recovery.value = null
  dirty.value = true
  draftStatus.value = t('novel.recovery.saved')
}
function confirmDiscard() {
  confirmDialog.value = {open:true, title:t('novel.recovery.discard'), message:t('novel.recovery.discardConfirm'),
    confirmText:t('novel.recovery.discard'), onConfirm:async () => {
      if (!recovery.value) return
      savingChapter.value = true
      try {
        await deleteRecoveryDraft(currentChapterId.value, recovery.value.saved_at)
        recovery.value = null
        draftError.value = ''
      } catch (e) { draftError.value = e.message || t('novel.recovery.saveFailed') }
      finally { savingChapter.value = false }
    }}
}
async function saveChapterEdits() {
  if (editorLocked.value || !dirty.value) return
  clearTimeout(draftTimer)
  savingChapter.value = true
  try {
    if (pendingSave) await pendingSave
    const res = await updateChapter(currentChapterId.value, {...readEdits(), draft_saved_at: savedAt})
    versionPreview.value = null
    rewrite.invalidate()
    chapterData.value = res.data
    dirty.value = false
    savedAt = null
    syncedRevision = editRevision
    draftStatus.value = t('novel.recovery.savedFinal')
    draftError.value = ''
    await loadChapterVersions()
  } catch (e) {
    draftError.value = e.status === 409 ? t('novel.recovery.draftConflict') : t('novel.recovery.saveFailed')
  } finally { savingChapter.value = false }
}
function guardClose(event) {
  if (editingFact.value || narrativeDirty.value || (editRevision !== syncedRevision && dirty.value)) {
    event.preventDefault()
    event.returnValue = true
  }
}
function shortcut(event) {
  if (event.isComposing || rewrite.composing) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    saveChapterEdits()
  }
}
async function canLeaveEditor(switchingChapter) {
  if (savingChapter.value || confirming.value || rollingBack.value) return false
  if (dirty.value && !await flushDraft()) {
    if (switchingChapter || savingChapter.value || !window.confirm(t('novel.recovery.notSaved'))) return false
  }
  if (editingFact.value && !window.confirm(t('usage.leaveFact'))) return false
  return !narrativeDirty.value || window.confirm(t('novel.step4.leaveNarrativeEdits'))
}
onBeforeRouteLeave(() => canLeaveEditor(false))
onBeforeRouteUpdate(async to => {
  if (!await canLeaveEditor(true)) return false
  resetGeneration()
  graphData.value = null
  graphLoading.value = false
  agentLogs.value = []
  chapterVersions.value = []
  currentProjectId.value = to.params.projectId
  currentChapterId.value = to.params.chapterId
  await loadData()
})

const updateNarrativeField = (path, value) => {
  if (editorLocked.value || !editableNarrativeState.value) return
  let current = editableNarrativeState.value
  for (let i = 0; i < path.length - 1; i++) {
    current = current[path[i]]
    if (!current) return
  }
  current[path[path.length - 1]] = value
}

const skipWriteBack = () => {
  goToInteraction()
}

const goToChapterGeneration = () => {
  router.push({
    name: 'NovelChapter',
    params: { projectId: currentProjectId.value }
  })
}

const goToCheckpointOverview = () => {
  router.push({
    name: 'NovelCheckpoints',
    params: { projectId: currentProjectId.value }
  })
}

const goToInteraction = () => {
  router.push({
    name: 'NovelInteraction',
    params: {
      projectId: currentProjectId.value,
      chapterId: currentChapterId.value
    }
  })
}

onMounted(() => {
  window.addEventListener('beforeunload', guardClose)
  window.addEventListener('keydown', shortcut)
  loadData()
})

onUnmounted(() => {
  rewrite.invalidate()
  ++loadEpoch
  versionPreview.value = null
  clearTimeout(draftTimer)
  window.removeEventListener('beforeunload', guardClose)
  window.removeEventListener('keydown', shortcut)
  resetGeneration()
})
</script>

<style scoped>
.draft-strip { display:flex; justify-content:space-between; align-items:center; gap:12px; font-size:13px; color:#535e6d; margin-bottom:10px; }
.draft-status { color:#18754b; text-align:right; }
.draft-status.warning { color:#a03618; }
.recovery-note { padding:14px 16px; display:grid; gap:8px; line-height:1.55; margin:0 0 15px; color:#61410d; background:#fff9ea; border:1px solid #eed5a5; border-radius:10px; overflow-wrap:anywhere; font-size:14px; }
.recovery-preview { color:#4e5361; white-space:pre-wrap; }
.recovery-note .review-actions { margin-top:4px; }
.recovery-note .discard-draft { padding: 9px 14px; }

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

.status-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #666;
  font-weight: 500;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #CCC;
}

.status-indicator.processing .dot { background: #FF5722; animation: pulse 1s infinite; }
.status-indicator.completed .dot { background: #4CAF50; }
.status-indicator.error .dot { background: #F44336; }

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

/* Review Panel Styles */
.review-panel {
  padding: 24px;
  max-height: 100%;
  overflow-y: auto;
}

.review-loading,
.review-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 300px;
  color: #999;
}

.spinner-lg {
  width: 40px;
  height: 40px;
  border: 3px solid #E0E0E0;
  border-top-color: #FF5722;
  border-radius: 50%;
  animation: spin 1s linear infinite;
  margin-bottom: 16px;
}

@keyframes spin { to { transform: rotate(360deg); } }

.review-error {
  padding: 40px;
  text-align: center;
}

.error-text {
  color: #F44336;
  font-size: 14px;
  margin-bottom: 16px;
}

/* Review Header */
.review-header-block {
  margin-bottom: 20px;
}

.review-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.review-tag {
  background: #4CAF50;
  color: #FFF;
  padding: 4px 12px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.5px;
  border-radius: 3px;
}

.review-id {
  font-family: 'JetBrains Mono', monospace;
  font-size: 12px;
  color: #999;
}

.review-title {
  font-size: 24px;
  font-weight: 700;
  color: #000;
  margin: 0 0 8px 0;
}

.review-title-input {
  width: 100%;
  font-size: 24px;
  font-weight: 700;
  color: #000;
  margin: 0 0 8px 0;
  border: 1px solid #DDD;
  border-radius: 4px;
  padding: 10px 12px;
  background: #FFF;
}

.review-summary {
  color: #666;
  font-size: 14px;
  line-height: 1.6;
  margin-bottom: 8px;
}

.review-summary-input {
  width: 100%;
  min-height: 90px;
  color: #666;
  font-size: 14px;
  line-height: 1.6;
  margin-bottom: 8px;
  border: 1px solid #DDD;
  border-radius: 4px;
  padding: 10px 12px;
  background: #FFF;
  resize: vertical;
  font-family: inherit;
}

.review-stats {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #999;
}

.stat-item {
  font-family: 'JetBrains Mono', monospace;
  font-size: 12px;
}

.stat-divider {
  color: #DDD;
}

.review-divider {
  border-top: 1px solid #EAEAEA;
  margin: 24px 0;
}

/* Sections */
.review-section {
  margin-bottom: 24px;
}

.section-heading {
  font-size: 16px;
  font-weight: 700;
  color: #000;
  margin-bottom: 12px;
}

.draft-content {
  background: #FAFAFA;
  border: 1px solid #EAEAEA;
  border-radius: 4px;
  padding: 20px;
  font-size: 14px;
  line-height: 1.8;
  color: #333;
  max-height: 400px;
  overflow-y: auto;
}

.draft-editor {
  width: 100%;
  min-height: 360px;
  background: #FAFAFA;
  border: 1px solid #EAEAEA;
  border-radius: 4px;
  padding: 20px;
  font-size: 14px;
  line-height: 1.8;
  color: #333;
  resize: vertical;
  font-family: inherit;
}

.draft-content :deep(p) {
  margin-bottom: 12px;
}

.hook-content {
  background: #FFF8E1;
  border-left: 3px solid #FF9800;
  padding: 12px 16px;
  font-size: 14px;
  line-height: 1.6;
  color: #333;
  border-radius: 0 4px 4px 0;
}

/* Writeback Section */
.writeback-section {
  background: #F5F5F5;
  border-radius: 8px;
  padding: 20px;
}

.writeback-desc {
  font-size: 13px;
  color: #666;
  margin-bottom: 16px;
}

.state-block {
  margin-bottom: 16px;
}

.state-label {
  font-size: 13px;
  font-weight: 600;
  color: #333;
  margin-bottom: 8px;
}

.state-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px;
}

.state-card {
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 4px;
  padding: 12px;
}

.state-name {
  font-weight: 600;
  font-size: 14px;
  color: #000;
  display: block;
  margin-bottom: 6px;
}

.state-detail {
  font-size: 12px;
  color: #666;
  margin-bottom: 4px;
}

.detail-key {
  color: #999;
}

.detail-value {
  color: #333;
}

.detail-input,
.timeline-editor {
  width: 100%;
  border: 1px solid #DDD;
  background: #FFF;
  border-radius: 4px;
  padding: 6px 8px;
  font-size: 12px;
  color: #333;
  font-family: inherit;
}

.timeline-editor {
  min-height: 120px;
  resize: vertical;
}

.fs-input {
  flex: 1;
}

.foreshadowing-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.foreshadowing-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 4px;
}

.fs-type {
  font-size: 10px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 3px;
  text-transform: uppercase;
}

.fs-type.planted {
  background: #E3F2FD;
  color: #1565C0;
}

.fs-type.resolved,
.fs-type.payoff {
  background: #E8F5E9;
  color: #2E7D32;
}

.fs-desc {
  font-size: 13px;
  color: #555;
}

.timeline-info {
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 4px;
  padding: 12px;
  font-family: 'JetBrains Mono', monospace;
  font-size: 12px;
  color: #666;
  white-space: pre-wrap;
}

.facts-list {
  padding-left: 20px;
  font-size: 13px;
  color: #555;
  line-height: 1.8;
}

.writeback-actions {
  display: flex;
  gap: 12px;
  margin-top: 20px;
}

/* Buttons */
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
  transition: background 0.2s;
}

.btn-secondary:hover { background: #F5F5F5; }

.no-changes {
  color: #999;
  font-size: 13px;
  font-style: italic;
}

.checkpoint-section {
  border: 1px solid #E3F2FD;
  background: #F8FBFF;
  border-radius: 8px;
  padding: 18px;
}

.checkpoint-grid {
  display: grid;
  gap: 10px;
}

.checkpoint-item {
  display: grid;
  grid-template-columns: 120px 1fr;
  gap: 12px;
  align-items: start;
  padding: 10px 12px;
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 6px;
}

.checkpoint-key {
  font-size: 12px;
  font-weight: 700;
  color: #1565C0;
}

.checkpoint-path {
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
  color: #333;
  white-space: pre-wrap;
  word-break: break-all;
}

.diff-viewer {
  margin-top: 14px;
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 8px;
  overflow: hidden;
}

.diff-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  background: #F5F7FA;
  border-bottom: 1px solid #EAEAEA;
  font-size: 12px;
  font-weight: 800;
  color: #333;
}

.diff-actions {
  display: inline-flex;
  gap: 8px;
  align-items: center;
}

.tiny-btn {
  padding: 5px 10px;
  font-size: 11px;
}

.danger-btn {
  background: #C62828;
  color: #FFF;
  border: 1px solid #C62828;
  border-radius: 4px;
  cursor: pointer;
  font-weight: 700;
  transition: opacity 0.2s;
}

.danger-btn:hover {
  opacity: 0.85;
}

.danger-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.diff-content {
  margin: 0;
  padding: 12px;
  max-height: 360px;
  overflow: auto;
  background: #111;
  color: #F5F5F5;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
  line-height: 1.5;
  white-space: pre;
}

.diff-empty,
.diff-error,
.rollback-message {
  padding: 12px;
  color: #999;
  font-size: 12px;
}

.diff-error {
  color: #C62828;
}

.rollback-message {
  color: #2E7D32;
  background: #E8F5E9;
  border-bottom: 1px solid #C8E6C9;
}

.checkpoint-history-panel {
  margin-top: 16px;
  border-top: 1px solid #EEF2F6;
  padding-top: 16px;
}

.history-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.history-heading {
  margin: 0;
  font-size: 14px;
  font-weight: 800;
  color: #111;
}

.history-loading,
.history-empty,
.history-error {
  padding: 10px 12px;
  font-size: 12px;
  border-radius: 6px;
}

.history-loading,
.history-empty {
  background: #FAFAFA;
  color: #888;
}

.history-error {
  background: #FFEBEE;
  color: #C62828;
}

.history-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.version-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.history-item {
  width: 100%;
  display: flex;
  justify-content: space-between;
  gap: 16px;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid #EAEAEA;
  border-radius: 8px;
  background: #FFF;
  cursor: pointer;
  transition: all 0.2s ease;
}

.version-item {
  width: 100%;
  display: flex;
  justify-content: space-between;
  gap: 16px;
  text-align: left;
  padding: 12px 14px;
  border: 1px solid #EAEAEA;
  border-radius: 8px;
  background: #FFF;
  cursor: pointer;
  transition: all 0.2s ease;
}

.history-item:hover,
.version-item:hover {
  border-color: #BFD7F7;
  box-shadow: 0 4px 14px rgba(21, 101, 192, 0.06);
}

.history-item.active,
.version-item.active {
  border-color: #1565C0;
  background: #F4F9FF;
}

.history-main,
.version-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.history-topline,
.version-topline {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.version-preview {
  font-size: 12px;
  color: #777;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.version-diff-viewer {
  margin-top: 12px;
}

.history-id {
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
  font-weight: 700;
  color: #1565C0;
  word-break: break-all;
}

.history-current {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 999px;
  color: #2E7D32;
  background: #E8F5E9;
}

.history-meta {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
  color: #666;
}

.history-meta span {
  word-break: break-all;
}

.history-action {
  flex-shrink: 0;
  align-self: center;
  font-size: 12px;
  font-weight: 700;
  color: #1565C0;
  white-space: nowrap;
}

.check-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 14px;
}

.check-card {
  border: 1px solid #EAEAEA;
  border-radius: 8px;
  padding: 14px;
  background: #FFF;
}

.check-card.risk-low {
  border-left: 4px solid #4CAF50;
}

.check-card.risk-medium {
  border-left: 4px solid #FF9800;
}

.check-card.risk-high {
  border-left: 4px solid #F44336;
}

.check-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.check-title {
  font-size: 14px;
  font-weight: 800;
  color: #111;
}

.risk-badge {
  font-size: 11px;
  font-weight: 700;
  padding: 3px 8px;
  border-radius: 999px;
  background: #F5F5F5;
  color: #555;
  white-space: nowrap;
}

.risk-low .risk-badge {
  background: #E8F5E9;
  color: #2E7D32;
}

.risk-medium .risk-badge {
  background: #FFF8E1;
  color: #F57C00;
}

.risk-high .risk-badge {
  background: #FFEBEE;
  color: #C62828;
}

.check-summary {
  color: #555;
  font-size: 13px;
  line-height: 1.6;
  margin-bottom: 10px;
}

.check-items {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 10px;
}

.check-item {
  background: #FAFAFA;
  border: 1px solid #EEE;
  border-radius: 4px;
  padding: 7px 9px;
  color: #555;
  font-size: 12px;
  line-height: 1.5;
}

.raw-details {
  margin-top: 8px;
  font-size: 12px;
  color: #777;
}

.raw-details summary {
  cursor: pointer;
  font-weight: 700;
}

.raw-details pre {
  margin-top: 8px;
  padding: 10px;
  background: #111;
  color: #F5F5F5;
  border-radius: 6px;
  overflow-x: auto;
  white-space: pre-wrap;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
}

.agent-log-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.agent-log-item {
  padding: 10px 14px;
  background: #FAFAFA;
  border: 1px solid #EEE;
  border-radius: 4px;
}

.log-stage {
  font-size: 11px;
  font-weight: 600;
  color: #FF5722;
  text-transform: uppercase;
  letter-spacing: 0.5px;
  display: block;
  margin-bottom: 4px;
  cursor: pointer;
}

.log-content {
  font-size: 13px;
  color: #555;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-x: auto;
  margin: 8px 0 0;
  font-family: 'JetBrains Mono', monospace;
}

.review-actions {
  margin-top: 24px;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}


.regenerate-progress {
  margin-top: 12px;
  padding: 12px;
  background: #FFF8F6;
  border: 1px solid #FFE0D6;
  border-radius: 8px;
}

.regenerate-progress-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  font-size: 12px;
  font-weight: 700;
  color: #BF360C;
}

.progress-bar-container.slim {
  height: 8px;
  background: #FFEDE8;
  border-radius: 999px;
  overflow: hidden;
}

.progress-bar {
  height: 100%;
  background: linear-gradient(90deg, #FF5722, #FF9800);
  transition: width 0.25s ease;
}

.regenerate-error {
  margin-top: 10px;
}

.inline-actions {
  margin-top: 12px;
}
</style>
