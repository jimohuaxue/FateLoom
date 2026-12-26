<template>
  <div class="main-view">
    <header class="app-header">
      <div class="header-left">
        <div class="brand" @click="router.push('/')">织命录</div>
      </div>
      <div class="header-center">
        <div class="view-switcher">
          <button
            v-for="mode in ['overview', 'diff']"
            :key="mode"
            class="switch-btn"
            :class="{ active: activePane === mode }"
            @click="activePane = mode"
          >
            {{ mode === 'overview' ? $t('novel.step4.checkpointOverview') : $t('novel.step4.checkpointCompare') }}
          </button>
        </div>
      </div>
      <div class="header-right">
        <LanguageSwitcher />
        <div class="step-divider"></div>
        <div class="workflow-step">
          <span class="step-num">Project</span>
          <span class="step-name">{{ $t('novel.step4.checkpointOverview') }}</span>
        </div>
        <div class="step-divider"></div>
        <span class="status-indicator" :class="statusClass">
          <span class="dot"></span>
          {{ statusText }}
        </span>
      </div>
    </header>

    <main class="content-area">
      <section class="checkpoint-panel">
        <div v-if="loading" class="empty-state">
          <div class="spinner-lg"></div>
          <p>{{ $t('common.loading') }}</p>
        </div>

        <div v-else-if="error" class="error-state">
          <p>{{ error }}</p>
          <button class="btn-primary" @click="loadData">{{ $t('common.retry') }}</button>
        </div>

        <template v-else>
          <div class="overview-header">
            <div>
              <div class="eyebrow">PROJECT CHECKPOINTS</div>
              <h1>{{ overview?.project_name || currentProjectId }}</h1>
              <p>{{ $t('novel.step4.checkpointOverviewDesc') }}</p>
            </div>
            <div class="header-actions">
              <button class="btn-secondary" @click="goToChapter">{{ $t('novel.step3.chapterGeneration') }}</button>
              <button class="btn-primary" @click="runConsistencyCheck" :disabled="checkingConsistency">
                {{ checkingConsistency ? '...' : $t('novel.step4.batchConsistencyCheck') }}
              </button>
            </div>
          </div>

          <div class="stats-grid">
            <button
              class="stat-card stat-button"
              :class="{ active: listMode === 'chapters' }"
              @click="showChapterCards"
            >
              <span class="stat-value">{{ overview?.chapters_count || 0 }}</span>
              <span class="stat-label">{{ $t('novel.step4.totalChapters') }}</span>
            </button>
            <button
              class="stat-card stat-button"
              :class="{ active: listMode === 'checkpoints' }"
              @click="showCheckpointCards"
            >
              <span class="stat-value">{{ overview?.checkpoints_count || 0 }}</span>
              <span class="stat-label">Checkpoints</span>
            </button>
            <div class="stat-card">
              <span class="stat-value">{{ overview?.rollback_count || 0 }}</span>
              <span class="stat-label">Rollbacks</span>
            </div>
            <div class="stat-card">
              <span class="stat-value">{{ overview?.narrative_state_summary?.timeline || 0 }}</span>
              <span class="stat-label">Timeline</span>
            </div>
          </div>

          <div class="longform-grid">
            <section class="longform-panel">
              <div class="section-title-row">
                <div>
                  <h2>{{ $t('novel.step4.longformTimelineWorkbench') }}</h2>
                  <p class="section-subtitle">{{ $t('novel.step4.longformTimelineDesc') }}</p>
                </div>
                <button class="btn-secondary tiny-btn" @click="loadTimeline" :disabled="timelineLoading">
                  {{ timelineLoading ? '...' : $t('common.retry') }}
                </button>
              </div>
              <div v-if="timelineError" class="message err-msg">{{ timelineError }}</div>
              <div v-else-if="timelineLoading" class="empty-inline">{{ $t('common.loading') }}</div>
              <div v-else-if="!timelineEvents.length" class="empty-inline">{{ $t('novel.step4.noTimelineEvents') }}</div>
              <div v-else class="timeline-list">
                <div v-for="event in timelineEvents.slice(0, 8)" :key="event.event_id || `${event.chapter_id}-${event.event}`" class="timeline-event">
                  <span class="timeline-dot"></span>
                  <div>
                    <div class="timeline-title">Ch.{{ event.chapter_number || '-' }} · {{ event.event || event.description || '-' }}</div>
                    <div class="timeline-meta">
                      <span>{{ event.date || '-' }}</span>
                      <span>{{ event.location || '-' }}</span>
                      <span>{{ formatCharacters(event.characters) }}</span>
                    </div>
                    <p v-if="event.cause_and_effect">{{ event.cause_and_effect }}</p>
                  </div>
                </div>
              </div>
            </section>

            <section class="longform-panel">
              <div class="section-title-row">
                <div>
                  <h2>{{ $t('novel.step4.authorPreferences') }}</h2>
                  <p class="section-subtitle">{{ $t('novel.step4.authorPreferencesDesc') }}</p>
                </div>
                <button class="btn-secondary tiny-btn" @click="loadAuthorPreferences" :disabled="preferencesLoading">
                  {{ preferencesLoading ? '...' : $t('common.retry') }}
                </button>
              </div>
              <div v-if="preferencesError" class="message err-msg">{{ preferencesError }}</div>
              <div v-else-if="preferencesLoading" class="empty-inline">{{ $t('common.loading') }}</div>
              <div v-else class="preference-tags">
                <span v-for="tag in preferenceTags" :key="tag" class="preference-tag">{{ tag }}</span>
                <span v-if="!preferenceTags.length" class="muted">{{ $t('common.noData') }}</span>
              </div>
            </section>
          </div>

          <div v-if="consistencyResult" class="consistency-card" :class="consistencyResult.status">
            <div class="consistency-head">
              <div>
                <h2>{{ $t('novel.step4.batchConsistencyReport') }}</h2>
                <p>{{ $t('novel.step4.consistencyScore') }}: {{ consistencyResult.continuity_score }}/100 · {{ consistencyResult.status }}</p>
              </div>
              <span class="score-badge">{{ consistencyResult.summary?.issue_count || 0 }} issues</span>
            </div>
            <div v-if="consistencyResult.issues?.length" class="issue-list">
              <div v-for="(issue, idx) in consistencyResult.issues" :key="idx" class="issue-item" :class="issue.level">
                <span class="issue-level">{{ issue.level }}</span>
                <span>Chapter {{ issue.chapter_number || '-' }} · {{ issue.message }}</span>
              </div>
            </div>
            <div v-else class="clean-text">{{ $t('novel.step4.consistencyClean') }}</div>
          </div>

          <div class="workspace-grid">
            <section class="list-panel">
              <div class="section-title-row">
                <h2>{{ listMode === 'chapters' ? $t('novel.step4.chapterCards') : $t('novel.step4.checkpointHistory') }}</h2>
                <div class="list-actions">
                  <button
                    class="btn-secondary tiny-btn"
                    :class="{ active: listMode === 'checkpoints' }"
                    @click="showCheckpointCards"
                  >
                    Checkpoints
                  </button>
                  <button
                    class="btn-secondary tiny-btn"
                    :class="{ active: listMode === 'chapters' }"
                    @click="showChapterCards"
                  >
                    {{ $t('novel.step4.totalChapters') }}
                  </button>
                  <button class="btn-secondary tiny-btn" @click="loadData">{{ $t('common.retry') }}</button>
                </div>
              </div>

              <template v-if="listMode === 'chapters'">
                <div v-if="chaptersLoading" class="empty-inline">{{ $t('common.loading') }}</div>
                <div v-else-if="chaptersError" class="message err-msg">{{ chaptersError }}</div>
                <div v-else-if="!chapters.length" class="empty-inline">{{ $t('novel.step4.noChapterCards') }}</div>
                <article
                  v-for="chapter in chapters"
                  :key="chapter.chapter_id"
                  class="chapter-card"
                  :class="{ active: selectedChapterId === chapter.chapter_id }"
                  @click="selectChapter(chapter)"
                >
                  <div class="chapter-card-head">
                    <div>
                      <span class="chapter-num">Chapter {{ chapter.chapter_number || '-' }}</span>
                      <h3>{{ chapter.title || chapter.summary || chapter.chapter_id }}</h3>
                    </div>
                    <span class="pill" :class="chapterStatusClass(chapter.status)">{{ chapter.status || '-' }}</span>
                  </div>
                  <p class="chapter-summary">{{ chapter.summary || $t('common.noData') }}</p>
                  <div class="row-meta">
                    <span>{{ $t('novel.chapter.wordCount') }}: {{ chapter.word_count || 0 }}</span>
                    <span>{{ $t('novel.chapter.sceneCount') }}: {{ chapter.scenes?.length || 0 }}</span>
                    <span>{{ $t('novel.step4.checkpointHistory') }}: {{ chapterCheckpointCount(chapter) }}</span>
                    <span>{{ formatDate(chapter.updated_at || chapter.created_at) }}</span>
                  </div>
                  <div class="chapter-actions" @click.stop>
                    <button class="btn-primary tiny-btn" @click="goToChapterReview(chapter)">
                      {{ $t('novel.step4.viewEditChapter') }}
                    </button>
                    <button class="btn-secondary tiny-btn" @click="goToChapterInteraction(chapter)">
                      {{ $t('novel.step4.goToInteraction') }}
                    </button>
                    <button
                      class="btn-secondary tiny-btn"
                      :disabled="!chapterCheckpointCount(chapter)"
                      @click="selectChapterCheckpoint(chapter)"
                    >
                      {{ $t('novel.step4.viewCheckpointDiff') }}
                    </button>
                    <button
                      class="danger-btn tiny-btn"
                      @click="deleteChapterCard(chapter)"
                      :disabled="deletingChapterId === chapter.chapter_id"
                    >
                      {{ deletingChapterId === chapter.chapter_id ? '...' : $t('novel.step4.deleteChapter') }}
                    </button>
                  </div>
                </article>
              </template>

              <template v-else>
                <div v-if="!checkpoints.length" class="empty-inline">{{ $t('novel.step4.noCheckpointHistory') }}</div>
                <button
                  v-for="item in checkpoints"
                  :key="item.checkpoint_id"
                  class="checkpoint-row"
                  :class="{ active: selectedCheckpointId === item.checkpoint_id }"
                  @click="selectCheckpoint(item)"
                >
                  <div class="row-main">
                    <div class="row-title">
                      <span class="mono">{{ item.checkpoint_id }}</span>
                      <span v-if="item.is_rollback" class="pill danger">rollback</span>
                      <span v-if="item.is_current" class="pill ok">current</span>
                    </div>
                    <div class="row-meta">
                      <span>Chapter {{ item.source_chapter_id || item.chapter_id || '-' }}</span>
                      <span>{{ item.chapter_title || '-' }}</span>
                      <span>{{ item.created_at || '-' }}</span>
                    </div>
                    <div class="row-meta">
                      <span>{{ item.merge_strategy || '-' }}</span>
                      <span>+{{ item.diff_stats?.additions || 0 }} / -{{ item.diff_stats?.deletions || 0 }}</span>
                    </div>
                  </div>
                  <span class="row-action">{{ $t('novel.step4.viewCheckpointDiff') }}</span>
                </button>
              </template>
            </section>

            <section class="diff-panel">
              <div class="section-title-row">
                <div>
                  <h2>{{ selectedCheckpointId || $t('novel.step4.checkpointCompare') }}</h2>
                  <p class="section-subtitle">{{ $t('novel.step4.compareHint') }}</p>
                </div>
                <div class="diff-actions">
                  <select v-model="rightVersion" class="version-select" @change="compareSelected">
                    <option value="before">before</option>
                    <option value="after">after</option>
                  </select>
                  <button class="btn-secondary tiny-btn" @click="loadSelectedRawDiff" :disabled="diffLoading || !selectedCheckpointId">
                    {{ diffLoading ? '...' : $t('novel.step4.checkpointDiff') }}
                  </button>
                  <button class="danger-btn tiny-btn" @click="rollbackSelected" :disabled="rollingBack || !selectedCheckpointId">
                    {{ rollingBack ? '...' : $t('novel.step4.rollbackState') }}
                  </button>
                </div>
              </div>

              <div v-if="message" class="message ok-msg">{{ message }}</div>
              <div v-if="diffError" class="message err-msg">{{ diffError }}</div>

              <div v-if="compareData" class="compare-stats">
                <div>
                  <span>{{ $t('novel.step4.currentCheckpoint') }}</span>
                  <strong>{{ summarizeState(compareData.left?.summary) }}</strong>
                </div>
                <div>
                  <span>{{ selectedCheckpointId }} / {{ rightVersion }}</span>
                  <strong>{{ summarizeState(compareData.right?.summary) }}</strong>
                </div>
                <div>
                  <span>Diff</span>
                  <strong>+{{ compareData.diff_stats?.additions || 0 }} / -{{ compareData.diff_stats?.deletions || 0 }}</strong>
                </div>
              </div>

              <pre v-if="diffContent" class="diff-content">{{ diffContent }}</pre>
              <div v-else class="empty-inline">{{ $t('novel.step4.noDiffLoaded') }}</div>
            </section>
          </div>
        </template>
      </section>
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
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import {
  listProjectCheckpoints,
  getProjectCheckpointDiff,
  compareProjectCheckpointState,
  rollbackProjectCheckpoint,
  checkProjectChapterConsistency,
  listChapters,
  deleteChapter,
  getProjectTimeline,
  getAuthorPreferences,
} from '../api/novel'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const currentProjectId = ref(route.params.projectId)
const activePane = ref('overview')
const loading = ref(true)
const error = ref('')
const overview = ref(null)
const checkpoints = ref([])
const selectedCheckpointId = ref('')
const rightVersion = ref('after')
const diffContent = ref('')
const compareData = ref(null)
const diffLoading = ref(false)
const rollingBack = ref(false)
const checkingConsistency = ref(false)
const consistencyResult = ref(null)
const diffError = ref('')
const message = ref('')
const listMode = ref('checkpoints')
const chapters = ref([])
const chaptersLoading = ref(false)
const chaptersError = ref('')
const selectedChapterId = ref('')
const deletingChapterId = ref('')
const timelineEvents = ref([])
const timelineLoading = ref(false)
const timelineError = ref('')
const authorPreferences = ref({})
const preferencesLoading = ref(false)
const preferencesError = ref('')
const confirmDialog = ref({
  open: false,
  title: '',
  message: '',
  confirmText: '',
  onConfirm: () => {}
})

const statusClass = computed(() => {
  if (loading.value || diffLoading.value || rollingBack.value || checkingConsistency.value || deletingChapterId.value) return 'processing'
  if (error.value || diffError.value) return 'error'
  return 'completed'
})

const statusText = computed(() => {
  if (loading.value) return t('common.loading')
  if (diffLoading.value || rollingBack.value || checkingConsistency.value) return t('common.processing')
  if (error.value || diffError.value) return t('common.error')
  return t('common.ready')
})

const preferenceTags = computed(() => {
  const prefs = authorPreferences.value || {}
  const keys = ['style_likes', 'style_dislikes', 'plot_preferences', 'character_preferences', 'revision_notes']
  return keys.flatMap(key => (Array.isArray(prefs[key]) ? prefs[key].map(value => `${key}: ${value}`) : [])).slice(0, 16)
})

const loadData = async () => {
  loading.value = true
  error.value = ''
  try {
    const res = await listProjectCheckpoints(currentProjectId.value)
      if (res?.success) {
        overview.value = res.data
        checkpoints.value = res.data?.checkpoints || []
        await Promise.all([loadTimeline(), loadAuthorPreferences()])
        if (listMode.value === 'chapters') {
          await loadChapters()
        }
      if (!selectedCheckpointId.value && checkpoints.value.length) {
        await selectCheckpoint(checkpoints.value[0])
      }
    } else {
      error.value = res?.error || 'Failed to load checkpoints'
    }
  } catch (e) {
    error.value = e.message || 'Failed to load checkpoints'
  } finally {
    loading.value = false
  }
}

const loadTimeline = async () => {
  if (timelineLoading.value) return
  timelineLoading.value = true
  timelineError.value = ''
  try {
    const res = await getProjectTimeline(currentProjectId.value)
    if (res?.success) {
      timelineEvents.value = res.data?.events || []
    } else {
      timelineError.value = res?.error || 'Failed to load timeline'
    }
  } catch (e) {
    timelineError.value = e.message || 'Failed to load timeline'
  } finally {
    timelineLoading.value = false
  }
}

const loadAuthorPreferences = async () => {
  if (preferencesLoading.value) return
  preferencesLoading.value = true
  preferencesError.value = ''
  try {
    const res = await getAuthorPreferences(currentProjectId.value)
    if (res?.success) {
      authorPreferences.value = res.data || {}
    } else {
      preferencesError.value = res?.error || 'Failed to load author preferences'
    }
  } catch (e) {
    preferencesError.value = e.message || 'Failed to load author preferences'
  } finally {
    preferencesLoading.value = false
  }
}

const loadChapters = async (force = false) => {
  if (chaptersLoading.value) return
  if (chapters.value.length && !force) return

  chaptersLoading.value = true
  chaptersError.value = ''
  try {
    const res = await listChapters(currentProjectId.value)
    if (res?.success) {
      chapters.value = Array.isArray(res.data) ? res.data : []
      if (!selectedChapterId.value && chapters.value.length) {
        selectedChapterId.value = chapters.value[0].chapter_id
      }
    } else {
      chaptersError.value = res?.error || 'Failed to load chapters'
    }
  } catch (e) {
    chaptersError.value = e.message || 'Failed to load chapters'
  } finally {
    chaptersLoading.value = false
  }
}

const showChapterCards = async () => {
  listMode.value = 'chapters'
  await loadChapters(true)
}

const showCheckpointCards = () => {
  listMode.value = 'checkpoints'
}

const chapterCheckpointCount = (chapter) => {
  if (!chapter?.chapter_id) return 0
  return checkpoints.value.filter(item => {
    const sourceId = item.source_chapter_id || String(item.chapter_id || '').replace(/_rollback$/, '')
    return sourceId === chapter.chapter_id
  }).length
}

const getChapterCheckpoints = (chapter) => {
  if (!chapter?.chapter_id) return []
  return checkpoints.value.filter(item => {
    const sourceId = item.source_chapter_id || String(item.chapter_id || '').replace(/_rollback$/, '')
    return sourceId === chapter.chapter_id
  })
}

const selectChapter = (chapter) => {
  if (!chapter?.chapter_id) return
  selectedChapterId.value = chapter.chapter_id
}

const selectChapterCheckpoint = async (chapter) => {
  const chapterCheckpoints = getChapterCheckpoints(chapter)
  if (!chapterCheckpoints.length) return
  listMode.value = 'checkpoints'
  await selectCheckpoint(chapterCheckpoints[0])
}

const deleteChapterCard = (chapter) => {
  if (!chapter?.chapter_id || deletingChapterId.value) return
  const chapterName = chapter.title || chapter.summary || `Chapter ${chapter.chapter_number || ''}` || chapter.chapter_id
  confirmDialog.value = {
    open: true,
    title: t('novel.step4.deleteChapter'),
    message: t('novel.step4.deleteChapterConfirm', { title: chapterName }),
    confirmText: t('novel.step4.deleteChapter'),
    onConfirm: () => doDeleteChapterCard(chapter),
  }
}

const doDeleteChapterCard = async (chapter) => {
  deletingChapterId.value = chapter.chapter_id
  chaptersError.value = ''
  diffError.value = ''
  message.value = ''
  try {
    const res = await deleteChapter(chapter.chapter_id)
    if (res?.success) {
      chapters.value = chapters.value.filter(item => item.chapter_id !== chapter.chapter_id)
      if (selectedChapterId.value === chapter.chapter_id) {
        selectedChapterId.value = chapters.value[0]?.chapter_id || ''
      }
      consistencyResult.value = null
      message.value = t('novel.step4.deleteChapterSuccess')
      const resOverview = await listProjectCheckpoints(currentProjectId.value)
      if (resOverview?.success) {
        overview.value = resOverview.data
        checkpoints.value = resOverview.data?.checkpoints || []
      }
      await loadChapters(true)
      if (selectedCheckpointId.value && checkpoints.value.some(item => item.checkpoint_id === selectedCheckpointId.value)) {
        await compareSelected()
      }
    } else {
      chaptersError.value = res?.error || t('novel.step4.deleteChapterFailed')
    }
  } catch (e) {
    chaptersError.value = e.message || t('novel.step4.deleteChapterFailed')
  } finally {
    deletingChapterId.value = ''
  }
}

const selectCheckpoint = async (item) => {
  if (!item?.checkpoint_id) return
  selectedCheckpointId.value = item.checkpoint_id
  activePane.value = 'diff'
  await compareSelected()
}

const compareSelected = async () => {
  if (!selectedCheckpointId.value) return
  diffLoading.value = true
  diffError.value = ''
  message.value = ''
  try {
    const res = await compareProjectCheckpointState(currentProjectId.value, {
      left_version: 'current',
      right_checkpoint: selectedCheckpointId.value,
      right_version: rightVersion.value,
    })
    if (res?.success) {
      compareData.value = res.data
      diffContent.value = res.data?.diff || ''
    } else {
      diffError.value = res?.error || t('novel.step4.loadDiffFailed')
    }
  } catch (e) {
    diffError.value = e.message || t('novel.step4.loadDiffFailed')
  } finally {
    diffLoading.value = false
  }
}

const loadSelectedRawDiff = async () => {
  if (!selectedCheckpointId.value) return
  diffLoading.value = true
  diffError.value = ''
  try {
    const res = await getProjectCheckpointDiff(currentProjectId.value, selectedCheckpointId.value)
    if (res?.success) {
      diffContent.value = res.data?.diff || ''
      compareData.value = null
    } else {
      diffError.value = res?.error || t('novel.step4.loadDiffFailed')
    }
  } catch (e) {
    diffError.value = e.message || t('novel.step4.loadDiffFailed')
  } finally {
    diffLoading.value = false
  }
}

const rollbackSelected = async () => {
  if (!selectedCheckpointId.value) return
  confirmDialog.value = {
    open: true,
    title: t('novel.step4.rollbackState'),
    message: t('novel.step4.rollbackConfirmAny', { version: rightVersion.value }),
    confirmText: t('common.confirm'),
    onConfirm: doRollbackSelected,
  }
}

const doRollbackSelected = async () => {
  rollingBack.value = true
  diffError.value = ''
  message.value = ''
  try {
    const res = await rollbackProjectCheckpoint(currentProjectId.value, selectedCheckpointId.value, {
      target_version: rightVersion.value,
      reason: 'rollback from project checkpoint overview',
    })
    if (res?.success) {
      message.value = t('novel.step4.rollbackSuccess')
      await loadData()
      await compareSelected()
    } else {
      diffError.value = res?.error || t('novel.step4.rollbackFailed')
    }
  } catch (e) {
    diffError.value = e.message || t('novel.step4.rollbackFailed')
  } finally {
    rollingBack.value = false
  }
}

const runConsistencyCheck = async () => {
  checkingConsistency.value = true
  diffError.value = ''
  try {
    const res = await checkProjectChapterConsistency(currentProjectId.value)
    if (res?.success) {
      consistencyResult.value = res.data
    } else {
      diffError.value = res?.error || 'Consistency check failed'
    }
  } catch (e) {
    diffError.value = e.message || 'Consistency check failed'
  } finally {
    checkingConsistency.value = false
  }
}

const summarizeState = (summary) => {
  if (!summary) return '-'
  return `C${summary.character_states || 0} · T${summary.timeline || 0} · F${summary.foreshadowing || 0}`
}

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleDateString([], { month: '2-digit', day: '2-digit' }) + ' ' + date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

const formatCharacters = (characters) => {
  if (Array.isArray(characters)) return characters.join('、') || '-'
  return characters || '-'
}

const chapterStatusClass = (status) => {
  if (status === 'failed') return 'danger'
  if (status === 'completed') return 'ok'
  return ''
}

const goToChapter = () => {
  router.push({ name: 'NovelChapter', params: { projectId: currentProjectId.value } })
}

const goToChapterReview = (chapter) => {
  if (!chapter?.chapter_id) return
  router.push({
    name: 'NovelReview',
    params: { projectId: currentProjectId.value, chapterId: chapter.chapter_id }
  })
}

const goToChapterInteraction = (chapter) => {
  if (!chapter?.chapter_id) return
  router.push({
    name: 'NovelInteraction',
    params: { projectId: currentProjectId.value, chapterId: chapter.chapter_id }
  })
}

onMounted(loadData)
</script>

<style scoped>
.main-view { height: 100vh; display: flex; flex-direction: column; background: #FFF; overflow: hidden; font-family: 'Space Grotesk', 'Noto Sans SC', system-ui, sans-serif; }
.app-header { height: 60px; border-bottom: 1px solid #EAEAEA; display: flex; align-items: center; justify-content: space-between; padding: 0 24px; background: #FFF; z-index: 100; position: relative; }
.header-center { position: absolute; left: 50%; transform: translateX(-50%); }
.brand { font-family: 'Noto Sans SC', 'Space Grotesk', system-ui, sans-serif; font-weight: 900; font-size: 18px; letter-spacing: 0.16em; cursor: pointer; }
.view-switcher { display: flex; background: #F5F5F5; padding: 4px; border-radius: 6px; gap: 4px; }
.switch-btn { border: none; background: transparent; padding: 6px 16px; font-size: 12px; font-weight: 600; color: #666; border-radius: 4px; cursor: pointer; transition: all 0.2s; }
.switch-btn.active { background: #FFF; color: #000; box-shadow: 0 2px 4px rgba(0,0,0,0.05); }
.header-right { display: flex; align-items: center; gap: 16px; }
.workflow-step { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.step-num { font-family: 'JetBrains Mono', monospace; font-weight: 700; color: #999; }
.step-name { font-weight: 700; color: #000; }
.step-divider { width: 1px; height: 14px; background-color: #E0E0E0; }
.status-indicator { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #666; font-weight: 500; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #CCC; }
.status-indicator.processing .dot { background: #FF5722; animation: pulse 1s infinite; }
.status-indicator.completed .dot { background: #4CAF50; }
.status-indicator.error .dot { background: #F44336; }
@keyframes pulse { 50% { opacity: 0.5; } }
.content-area { flex: 1; overflow: hidden; background: #FAFAFA; }
.checkpoint-panel { height: 100%; overflow-y: auto; padding: 24px; }
.empty-state, .error-state { min-height: 360px; display: flex; flex-direction: column; align-items: center; justify-content: center; color: #888; }
.spinner-lg { width: 40px; height: 40px; border: 3px solid #E0E0E0; border-top-color: #FF5722; border-radius: 50%; animation: spin 1s linear infinite; margin-bottom: 16px; }
@keyframes spin { to { transform: rotate(360deg); } }
.overview-header { display: flex; justify-content: space-between; gap: 24px; align-items: flex-start; background: #FFF; border: 1px solid #EAEAEA; border-radius: 10px; padding: 22px; margin-bottom: 16px; }
.eyebrow { font-size: 11px; font-weight: 800; color: #FF5722; letter-spacing: 1px; }
h1 { margin: 6px 0 8px; font-size: 26px; }
p { margin: 0; color: #666; line-height: 1.6; }
.header-actions, .diff-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 16px; }
.stat-card { background: #FFF; border: 1px solid #EAEAEA; border-radius: 10px; padding: 16px; }
.stat-button { width: 100%; text-align: left; cursor: pointer; transition: all .2s; font-family: inherit; }
.stat-button:hover, .stat-button.active { border-color: #1565C0; background: #F4F9FF; transform: translateY(-1px); }
.stat-value { display: block; font-size: 24px; font-weight: 800; color: #111; }
.stat-label { font-size: 12px; color: #777; }
.workspace-grid { display: grid; grid-template-columns: 0.9fr 1.1fr; gap: 16px; align-items: start; }
.list-panel, .diff-panel, .consistency-card, .longform-panel { background: #FFF; border: 1px solid #EAEAEA; border-radius: 10px; padding: 16px; }
.longform-grid { display: grid; grid-template-columns: 1.1fr .9fr; gap: 16px; margin-bottom: 16px; align-items: start; }
.section-title-row { display: flex; justify-content: space-between; gap: 12px; align-items: center; margin-bottom: 12px; }
.list-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; justify-content: flex-end; }
.tiny-btn.active { border-color: #1565C0; background: #F4F9FF; color: #1565C0; }
h2 { margin: 0; font-size: 16px; }
.section-subtitle { font-size: 12px; color: #888; }
.checkpoint-row { width: 100%; display: flex; justify-content: space-between; gap: 14px; text-align: left; padding: 12px; border: 1px solid #EAEAEA; border-radius: 8px; background: #FFF; cursor: pointer; margin-bottom: 10px; transition: all .2s; }
.checkpoint-row:hover, .checkpoint-row.active { border-color: #1565C0; background: #F4F9FF; }
.chapter-card { border: 1px solid #EAEAEA; border-radius: 10px; padding: 14px; background: #FFF; margin-bottom: 10px; cursor: pointer; transition: all .2s; }
.chapter-card:hover, .chapter-card.active { border-color: #1565C0; background: #F4F9FF; }
.chapter-card-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; margin-bottom: 8px; }
.chapter-card h3 { margin: 4px 0 0; font-size: 15px; line-height: 1.35; color: #111; }
.chapter-num { font-family: 'JetBrains Mono', monospace; font-size: 11px; color: #1565C0; font-weight: 800; }
.chapter-summary { font-size: 12px; color: #666; margin-bottom: 10px; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.chapter-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.row-main { min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.row-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.mono { font-family: 'JetBrains Mono', monospace; font-size: 11px; color: #1565C0; word-break: break-all; }
.row-meta { display: flex; gap: 12px; flex-wrap: wrap; font-size: 11px; color: #666; }
.row-action { align-self: center; flex-shrink: 0; color: #1565C0; font-weight: 700; font-size: 12px; }
.pill { font-size: 10px; font-weight: 800; padding: 2px 6px; border-radius: 999px; }
.pill.danger { background: #FFEBEE; color: #C62828; }
.pill.ok { background: #E8F5E9; color: #2E7D32; }
.version-select { border: 1px solid #DDD; border-radius: 4px; padding: 5px 8px; font-size: 12px; background: #FFF; }
.compare-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 12px; }
.compare-stats > div { background: #FAFAFA; border: 1px solid #EEE; border-radius: 8px; padding: 10px; }
.compare-stats span { display: block; font-size: 11px; color: #777; margin-bottom: 4px; }
.compare-stats strong { font-size: 12px; color: #111; }
.diff-content { margin: 0; padding: 12px; max-height: 560px; overflow: auto; background: #111; color: #F5F5F5; border-radius: 8px; font-family: 'JetBrains Mono', monospace; font-size: 11px; line-height: 1.5; white-space: pre; }
.empty-inline { padding: 14px; color: #999; background: #FAFAFA; border: 1px dashed #DDD; border-radius: 8px; font-size: 12px; }
.message { padding: 10px 12px; border-radius: 8px; font-size: 12px; margin-bottom: 10px; }
.ok-msg { background: #E8F5E9; color: #2E7D32; }
.err-msg { background: #FFEBEE; color: #C62828; }
.consistency-card { margin-bottom: 16px; border-left: 4px solid #4CAF50; }
.consistency-card.warning { border-left-color: #FF9800; }
.consistency-card.fail { border-left-color: #F44336; }
.consistency-head { display: flex; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.score-badge { height: fit-content; padding: 4px 10px; border-radius: 999px; background: #111; color: #FFF; font-size: 11px; font-weight: 800; }
.issue-list { display: flex; flex-direction: column; gap: 8px; }
.issue-item { display: flex; gap: 8px; align-items: center; padding: 8px 10px; background: #FAFAFA; border-radius: 6px; font-size: 12px; color: #444; }
.issue-level { font-weight: 800; text-transform: uppercase; color: #FF5722; }
.clean-text { color: #2E7D32; font-size: 13px; }
.timeline-list { display: flex; flex-direction: column; gap: 10px; max-height: 320px; overflow-y: auto; }
.timeline-event { display: grid; grid-template-columns: 18px 1fr; gap: 10px; padding: 10px; background: #FAFAFA; border: 1px solid #EEE; border-radius: 8px; }
.timeline-dot { width: 10px; height: 10px; border-radius: 50%; background: #1565C0; margin-top: 4px; box-shadow: 0 0 0 4px #E3F2FD; }
.timeline-title { font-size: 12px; font-weight: 800; color: #111; line-height: 1.4; }
.timeline-meta { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 4px; color: #777; font-size: 11px; }
.timeline-event p { margin-top: 5px; font-size: 12px; color: #555; }
.preference-tags { display: flex; flex-wrap: wrap; gap: 8px; }
.preference-tag { padding: 5px 8px; border-radius: 999px; background: #F4F9FF; color: #1565C0; border: 1px solid #E3F2FD; font-size: 11px; font-weight: 700; }
.muted { color: #999; font-size: 12px; }
.btn-primary { background: #000; color: #FFF; border: none; padding: 10px 20px; font-size: 13px; font-weight: 700; border-radius: 5px; cursor: pointer; }
.btn-primary:disabled { opacity: .5; cursor: not-allowed; }
.btn-secondary { background: #FFF; color: #000; border: 1px solid #DDD; padding: 10px 20px; font-size: 13px; font-weight: 700; border-radius: 5px; cursor: pointer; }
.tiny-btn { padding: 6px 10px; font-size: 11px; }
.danger-btn { background: #C62828; color: #FFF; border: 1px solid #C62828; border-radius: 4px; cursor: pointer; font-weight: 700; }
.danger-btn:disabled { opacity: .45; cursor: not-allowed; }
@media (max-width: 980px) { .workspace-grid, .stats-grid, .compare-stats, .longform-grid { grid-template-columns: 1fr; } .overview-header { flex-direction: column; } }
</style>
