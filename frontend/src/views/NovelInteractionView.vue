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
          <span class="step-num">Step 5/5</span>
          <span class="step-name">{{ $t('novel.step5.chatWithChiefEditor') }}</span>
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
          :currentPhase="5"
          :isSimulating="false"
          @refresh="refreshGraph"
          @toggle-maximize="toggleMaximize('graph')"
        />
      </div>

      <div class="panel-wrapper right" :style="rightPanelStyle">
        <div class="interaction-panel">
          <div class="cycle-nav">
            <div>
              <div class="cycle-nav-title">{{ $t('novel.step5.loopTitle') }}</div>
              <div class="cycle-nav-desc">{{ $t('novel.step5.loopDesc') }}</div>
            </div>
            <div class="cycle-nav-actions">
              <button class="cycle-btn primary" @click="goToChapterGeneration">
                {{ $t('novel.step5.backToChapterGeneration') }}
              </button>
              <button class="cycle-btn" @click="goToReview" :disabled="!currentChapterId">
                {{ $t('novel.step5.backToReview') }}
              </button>
              <button class="cycle-btn" @click="goToCheckpointOverview">
                {{ $t('novel.step4.checkpointOverview') }}
              </button>
            </div>
          </div>

          <ChapterUsage :project-id="currentProjectId" :chapter-id="currentChapterId" :revision="usageRevision" />
          <div class="target-selector">
            <button class="target-tab" :class="{ active: activeTarget === 'chief_editor' }" @click="selectTarget('chief_editor')">
              {{ $t('novel.step5.chatWithChiefEditor') }}
            </button>

            <div class="character-dropdown" v-if="characterOptions.length">
              <button class="target-tab dropdown-trigger" :class="{ active: activeTarget.startsWith('character_') }" @click="toggleCharacterMenu">
                <span>{{ selectedCharacterLabel }}</span>
                <span class="dropdown-caret">▾</span>
              </button>
              <div v-if="showCharacterMenu" class="dropdown-menu">
                <button
                  v-for="character in characterOptions"
                  :key="character.value"
                  class="dropdown-item"
                  @click="selectCharacter(character)"
                >
                  {{ character.label }}
                </button>
              </div>
            </div>

            <button class="target-tab" :class="{ active: activeTarget === 'worldview_checker' }" @click="selectTarget('worldview_checker')">
              {{ $t('novel.step5.chatWithWorldviewChecker') }}
            </button>

            <button class="target-tab" :class="{ active: activeTarget === 'foreshadowing_checker' }" @click="selectTarget('foreshadowing_checker')">
              {{ $t('novel.step5.chatWithForeshadowingChecker') }}
            </button>
          </div>

          <div class="chat-messages" ref="messagesRef">
            <div v-if="messages.length === 0" class="chat-empty">
              <div class="empty-icon">✦</div>
              <p class="empty-text">{{ emptyPrompt }}</p>
            </div>

            <div v-for="(msg, idx) in messages" :key="idx" class="chat-message" :class="msg.role">
              <div class="message-avatar">
                <span>{{ msg.avatar }}</span>
              </div>
              <div class="message-content">
                <div class="message-header">
                  <span class="sender-name">{{ msg.sender }}</span>
                  <span class="message-time">{{ formatTime(msg.timestamp) }}</span>
                </div>
                <div class="message-text">{{ msg.content }}</div>
              </div>
            </div>

            <div v-if="isThinking" class="chat-message assistant">
              <div class="message-avatar"><span>{{ assistantAvatar }}</span></div>
              <div class="message-content">
                <div class="typing-indicator">
                  <span></span><span></span><span></span>
                </div>
              </div>
            </div>
          </div>

          <div class="quick-prompts">
            <button class="prompt-btn" @click="runQuickPrompt($t('novel.step5.askAboutPlot'))">{{ $t('novel.step5.askAboutPlot') }}</button>
            <button class="prompt-btn" @click="runQuickPrompt($t('novel.step5.askAboutCharacter'))">{{ $t('novel.step5.askAboutCharacter') }}</button>
            <button class="prompt-btn" @click="runQuickPrompt($t('novel.step5.askAboutForeshadowing'))">{{ $t('novel.step5.askAboutForeshadowing') }}</button>
            <button class="prompt-btn" @click="runQuickPrompt($t('novel.step5.askAboutWorldview'))">{{ $t('novel.step5.askAboutWorldview') }}</button>
          </div>

          <div class="chat-input-area">
            <textarea
              v-model="chatInput"
              class="chat-input"
              :placeholder="$t('novel.step5.chatInputPlaceholder')"
              @keydown.enter.exact.prevent="sendMessage"
              rows="1"
              ref="chatInputRef"
              :disabled="isThinking || loadingProject"
            ></textarea>
            <button class="send-btn" @click="sendMessage" :disabled="!chatInput.trim() || isThinking || loadingProject">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2">
                <line x1="22" y1="2" x2="11" y2="13"></line>
                <polygon points="22 2 15 22 11 13 2 9 22 2"></polygon>
              </svg>
            </button>
          </div>

          <div class="branch-section">
            <div class="branch-header" @click="showBranchSection = !showBranchSection">
              <div>
                <div class="branch-title">{{ $t('novel.step5.simulateBranch') }}</div>
                <div class="branch-subtitle">What-if scenario</div>
              </div>
              <span class="branch-toggle">{{ showBranchSection ? '−' : '+' }}</span>
            </div>

            <div v-show="showBranchSection" class="branch-body">
              <textarea
                v-model="branchScenario"
                class="branch-input"
                placeholder="Describe a branch scenario to simulate..."
                rows="4"
              ></textarea>
              <button class="branch-btn" @click="runBranchSimulation" :disabled="!branchScenario.trim() || isSimulatingBranch">
                <span v-if="isSimulatingBranch">...</span>
                <span v-else>{{ $t('novel.step5.simulateBranch') }}</span>
              </button>

              <div v-if="branchLoading || branchResult" class="branch-result">
                <div class="branch-result-title">{{ $t('novel.step5.branchResult') }}</div>
                <div v-if="branchLoading" class="branch-loading">
                  <span class="typing-dot"></span>
                  <span class="typing-dot"></span>
                  <span class="typing-dot"></span>
                </div>
                <div v-else-if="branchTree.branches.length" class="branch-tree">
                  <div class="branch-root">
                    <div class="branch-root-label">{{ branchTree.question || branchScenario }}</div>
                  </div>
                  <div class="branch-lines">
                    <article
                      v-for="(branch, index) in branchTree.branches"
                      :key="branch.name || index"
                      class="branch-node"
                      :class="{ recommended: branch.recommended || branch.name === branchTree.recommended }"
                    >
                      <div class="branch-node-head">
                        <span class="branch-index">{{ index + 1 }}</span>
                        <h4>{{ branch.name || `${$t('novel.step5.branchOption')} ${index + 1}` }}</h4>
                        <span v-if="branch.recommended || branch.name === branchTree.recommended" class="recommended-badge">
                          {{ $t('novel.step5.recommendedBranch') }}
                        </span>
                      </div>
                      <div class="branch-node-body">
                        <p><strong>{{ $t('novel.step5.shortTermResult') }}：</strong>{{ branch.short_term_result || '-' }}</p>
                        <p><strong>{{ $t('novel.step5.longTermResult') }}：</strong>{{ branch.long_term_result || '-' }}</p>
                        <p><strong>{{ $t('novel.step5.branchAdvantage') }}：</strong>{{ branch.advantage || '-' }}</p>
                        <p><strong>{{ $t('novel.step5.branchRisk') }}：</strong>{{ branch.risk || '-' }}</p>
                      </div>
                      <div class="score-row">
                        <span>{{ $t('novel.step5.dramaticScore') }}</span>
                        <div class="score-bar"><i :style="{ width: scorePercent(branch.dramatic_score) }"></i></div>
                        <b>{{ branch.dramatic_score ?? '-' }}</b>
                      </div>
                      <div class="score-row">
                        <span>{{ $t('novel.step5.plausibilityScore') }}</span>
                        <div class="score-bar"><i :style="{ width: scorePercent(branch.plausibility_score) }"></i></div>
                        <b>{{ branch.plausibility_score ?? '-' }}</b>
                      </div>
                      <div v-if="branch.reason" class="branch-reason">{{ branch.reason }}</div>
                    </article>
                  </div>
                  <div v-if="branchTree.recommendationReason" class="recommendation-reason">
                    <strong>{{ $t('novel.step5.recommendationReason') }}：</strong>{{ branchTree.recommendationReason }}
                  </div>
                </div>
                <pre v-else class="branch-result-content">{{ branchResultText }}</pre>
              </div>
            </div>
          </div>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import GraphPanel from '../components/GraphPanel.vue'
import ChapterUsage from '../components/ChapterUsage.vue'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import { chatWithChapterAgent, simulateBranch, getNovelProject, getChapter, getGraphData } from '../api/novel'
import { getTaskStatus } from '../api/graph'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const currentProjectId = ref(route.params.projectId)
const currentChapterId = ref(route.params.chapterId)
const usageRevision = ref(0)

const viewMode = ref('workbench')
const loadingProject = ref(false)
const projectData = ref(null)
const chapterData = ref(null)
const graphData = ref(null)
const graphLoading = ref(false)

const activeTarget = ref('chief_editor')
const showCharacterMenu = ref(false)
const chatInput = ref('')
const messages = ref([])
const isThinking = ref(false)
const branchScenario = ref('')
const showBranchSection = ref(true)
const branchLoading = ref(false)
const branchResult = ref(null)
const branchTaskId = ref(null)
const messagesRef = ref(null)
const chatInputRef = ref(null)

const statusClass = computed(() => {
  if (loadingProject.value || isThinking.value || branchLoading.value) return 'processing'
  if (messages.value.length > 0 || branchResult.value) return 'completed'
  return 'ready'
})

const statusText = computed(() => {
  if (loadingProject.value) return t('common.loading') || 'Loading'
  if (isThinking.value) return t('common.processing') || 'Processing'
  if (branchLoading.value) return t('novel.step5.simulateBranch')
  return t('common.ready') || 'Ready'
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

const characterOptions = computed(() => {
  const source = projectData.value || {}
  const raw = source.characters || source.agent_profiles || source.profiles || source.agents || []
  const mapped = Array.isArray(raw)
    ? raw.map((item, index) => {
        if (typeof item === 'string') return { label: item, value: item }
        const label = item.username || item.name || item.character_name || item.title || `Character ${index + 1}`
        const value = item.name || item.username || item.character_name || label
        return { label, value }
      })
    : []

  return mapped.filter(item => item.value)
})

const selectedCharacterLabel = computed(() => {
  if (!activeTarget.value.startsWith('character_')) return t('novel.step5.chatWithCharacter')
  const selected = characterOptions.value.find(item => `character_${item.value}` === activeTarget.value)
  return selected ? selected.label : t('novel.step5.chatWithCharacter')
})

const assistantAvatar = computed(() => {
  if (activeTarget.value === 'chief_editor') return 'E'
  if (activeTarget.value === 'worldview_checker') return 'W'
  if (activeTarget.value === 'foreshadowing_checker') return 'F'
  if (activeTarget.value.startsWith('character_')) return selectedCharacterLabel.value?.[0] || 'C'
  return 'A'
})

const emptyPrompt = computed(() => {
  if (activeTarget.value === 'chief_editor') return t('novel.step5.chatWithChiefEditor')
  if (activeTarget.value === 'worldview_checker') return t('novel.step5.chatWithWorldviewChecker')
  if (activeTarget.value === 'foreshadowing_checker') return t('novel.step5.chatWithForeshadowingChecker')
  return selectedCharacterLabel.value
})

const branchResultText = computed(() => {
  if (!branchResult.value) return ''
  if (typeof branchResult.value === 'string') return branchResult.value
  return JSON.stringify(branchResult.value, null, 2)
})

const branchTree = computed(() => {
  const raw = branchResult.value?.result || branchResult.value?.data || branchResult.value || {}
  const branches = Array.isArray(raw.branches) ? raw.branches : []
  return {
    question: raw.question || branchScenario.value,
    branches,
    recommended: raw.recommended_branch || raw.recommendedBranch || '',
    recommendationReason: raw.recommendation_reason || raw.recommendationReason || '',
  }
})

const scorePercent = (value) => {
  const number = Number(value)
  if (!Number.isFinite(number)) return '0%'
  return `${Math.max(0, Math.min(10, number)) * 10}%`
}

const refreshGraph = () => {
  if (projectData.value?.graph_id) loadGraph(projectData.value.graph_id)
}

const goToChapterGeneration = () => {
  router.push({
    name: 'NovelChapter',
    params: { projectId: currentProjectId.value }
  })
}

const goToReview = () => {
  if (!currentProjectId.value || !currentChapterId.value) return
  router.push({
    name: 'NovelReview',
    params: {
      projectId: currentProjectId.value,
      chapterId: currentChapterId.value
    }
  })
}

const goToCheckpointOverview = () => {
  router.push({
    name: 'NovelCheckpoints',
    params: { projectId: currentProjectId.value }
  })
}

const toggleMaximize = (target) => {
  viewMode.value = viewMode.value === target ? 'split' : target
}

const selectTarget = (target) => {
  activeTarget.value = target
  showCharacterMenu.value = false
}

const toggleCharacterMenu = () => {
  if (!characterOptions.value.length) return
  showCharacterMenu.value = !showCharacterMenu.value
}

const selectCharacter = (character) => {
  activeTarget.value = `character_${character.value}`
  showCharacterMenu.value = false
}

const formatTime = (value) => {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

const appendMessage = (role, sender, content) => {
  const avatar = role === 'user' ? 'U' : assistantAvatar.value
  messages.value.push({ role, sender, content, avatar, timestamp: new Date().toISOString() })
}

const clearBranchPolling = () => {
  if (branchPollTimer) clearInterval(branchPollTimer)
  branchPollTimer = null
}

const scrollMessages = async () => {
  await nextTick()
  if (messagesRef.value) messagesRef.value.scrollTop = messagesRef.value.scrollHeight
}

const sendMessage = async () => {
  const text = chatInput.value.trim()
  if (!text || isThinking.value) return

  const target = activeTarget.value
  appendMessage('user', 'You', text)
  chatInput.value = ''
  isThinking.value = true
  await scrollMessages()

  try {
    const res = await chatWithChapterAgent({
      project_id: currentProjectId.value,
      chapter_id: currentChapterId.value,
      message: text,
      agent_type: target
    })
    const reply = res?.data?.response || res?.data?.reply || res?.data?.message || res?.data?.content || res?.data?.answer || res?.data || t('common.unknownError')
    const sender = target === 'chief_editor'
      ? 'Chief Editor'
      : target === 'worldview_checker'
        ? 'Worldview Checker'
        : target === 'foreshadowing_checker'
          ? 'Foreshadowing Checker'
          : selectedCharacterLabel.value
    appendMessage('assistant', sender, typeof reply === 'string' ? reply : JSON.stringify(reply, null, 2))
  } catch (error) {
    appendMessage('assistant', 'System', error?.message || t('common.unknownError'))
  } finally {
    isThinking.value = false
    usageRevision.value++
    await scrollMessages()
  }
}

const runQuickPrompt = async (prompt) => {
  chatInput.value = prompt
  await nextTick()
  chatInputRef.value?.focus()
  await sendMessage()
}

const runBranchSimulation = async () => {
  if (!branchScenario.value.trim() || isSimulatingBranch.value) return
  branchLoading.value = true
  branchResult.value = null
  try {
    const res = await simulateBranch({
      project_id: currentProjectId.value,
      chapter_id: currentChapterId.value,
      question: branchScenario.value.trim(),
      current_state: chapterData.value?.confirmed_narrative_state || chapterData.value?.narrative_state_update || projectData.value?.narrative_state || {},
      simulation_rounds: 3,
      output_mode: 'branch_tree'
    })
    branchTaskId.value = res?.data?.task_id || null
    if (!branchTaskId.value) {
      branchResult.value = res?.data?.result || res?.data || res
      branchLoading.value = false
      return
    }

    clearBranchPolling()
    branchPollTimer = setInterval(async () => {
      try {
        const taskRes = await getTaskStatus(branchTaskId.value)
        if (!taskRes?.success) return

        const task = taskRes.data
        if (task.status === 'completed') {
          usageRevision.value++
          branchResult.value = task.result || task.data || {}
          branchLoading.value = false
          clearBranchPolling()
        } else if (task.status === 'failed') {
          usageRevision.value++
          branchResult.value = { error: task.error || task.message || t('common.unknownError') }
          branchLoading.value = false
          clearBranchPolling()
        }
      } catch (error) {
        branchResult.value = { error: error?.message || t('common.unknownError') }
        branchLoading.value = false
        clearBranchPolling()
      }
    }, 2000)
  } catch (error) {
    branchResult.value = { error: error?.message || t('common.unknownError') }
    branchTaskId.value = null
    clearBranchPolling()
  } finally {
    if (!branchTaskId.value) branchLoading.value = false
  }
}

const isSimulatingBranch = computed(() => branchLoading.value)

let branchPollTimer = null

const loadGraph = async (graphId) => {
  if (!graphId) return
  graphLoading.value = true
  try {
    const res = await getGraphData(graphId)
    if (res?.success) graphData.value = res.data
  } finally {
    graphLoading.value = false
  }
}

const loadProject = async () => {
  if (!currentProjectId.value) return
  loadingProject.value = true
  try {
    const projectRes = await getNovelProject(currentProjectId.value)
    if (projectRes?.success) {
      projectData.value = projectRes.data
      if (projectRes.data?.graph_id) await loadGraph(projectRes.data.graph_id)
    }
  } finally {
    loadingProject.value = false
  }
}

const loadChapter = async () => {
  if (!currentChapterId.value) return
  try {
    const chapterRes = await getChapter(currentChapterId.value)
    if (chapterRes?.success) chapterData.value = chapterRes.data
  } catch (_) {
    // keep the page usable even if chapter details are unavailable
  }
}

watch(() => route.params.projectId, async (nextProjectId) => {
  currentProjectId.value = nextProjectId
  await loadProject()
}, { immediate: true })

watch(() => route.params.chapterId, async (nextChapterId) => {
  currentChapterId.value = nextChapterId
  await loadChapter()
}, { immediate: true })

watch(messages, scrollMessages, { deep: true })

onUnmounted(() => {
  clearBranchPolling()
})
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

.status-indicator.ready .dot { background: #4CAF50; }
.status-indicator.processing .dot { background: #FF9800; animation: pulse 1s infinite; }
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

.interaction-panel {
  height: 100%;
  box-sizing: border-box;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  padding: 18px;
  gap: 14px;
  background: #FFF;
}

.cycle-nav {
  border: 1px solid #EAEAEA;
  background: #FAFAFA;
  border-radius: 12px;
  padding: 14px 16px;
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: center;
}

.cycle-nav-title {
  font-size: 13px;
  font-weight: 800;
  color: #111;
}

.cycle-nav-desc {
  margin-top: 4px;
  font-size: 12px;
  color: #777;
  line-height: 1.5;
}

.cycle-nav-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 8px;
}

.cycle-btn {
  border: 1px solid #DDD;
  background: #FFF;
  color: #111;
  border-radius: 999px;
  padding: 8px 13px;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.2s ease;
  white-space: nowrap;
}

.cycle-btn.primary {
  background: #111;
  border-color: #111;
  color: #FFF;
}

.cycle-btn:hover:not(:disabled) {
  transform: translateY(-1px);
  border-color: #111;
}

.cycle-btn.primary:hover:not(:disabled) {
  background: #FF5722;
  border-color: #FF5722;
}

.cycle-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.target-selector {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.target-tab {
  border: 1px solid #E5E5E5;
  background: #FAFAFA;
  color: #333;
  border-radius: 999px;
  padding: 8px 14px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
}

.target-tab.active {
  background: #111;
  color: #FFF;
  border-color: #111;
}

.character-dropdown {
  position: relative;
}

.dropdown-trigger {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.dropdown-caret {
  font-size: 10px;
}

.dropdown-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  min-width: 220px;
  background: #FFF;
  border: 1px solid #EAEAEA;
  box-shadow: 0 12px 32px rgba(0,0,0,0.08);
  border-radius: 12px;
  padding: 6px;
  z-index: 20;
}

.dropdown-item {
  width: 100%;
  text-align: left;
  border: none;
  background: transparent;
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
  color: #222;
}

.dropdown-item:hover {
  background: #F6F6F6;
}

.chat-messages {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
  display: flex;
  flex-direction: column;
  gap: 20px;
  min-height: 150px;
}

.chat-empty {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  color: #9CA3AF;
  gap: 16px;
}

.empty-icon {
  opacity: 0.3;
}

.chat-message {
  display: flex;
  gap: 12px;
}

.chat-message.user {
  flex-direction: row-reverse;
}

.message-avatar {
  width: 36px;
  height: 36px;
  min-width: 36px;
  min-height: 36px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 600;
  flex-shrink: 0;
}

.chat-message.user .message-avatar {
  background: #1F2937;
  color: #FFF;
}

.chat-message.assistant .message-avatar {
  background: #F3F4F6;
  color: #374151;
}

.message-content {
  flex: 1;
  min-width: 0;
  max-width: 70%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chat-message.user .message-content {
  align-items: flex-end;
}

.message-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.chat-message.user .message-header {
  flex-direction: row-reverse;
}

.sender-name {
  font-size: 12px;
  font-weight: 600;
  color: #374151;
}

.message-time {
  font-size: 11px;
  color: #9CA3AF;
}

.message-text {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.5;
  white-space: pre-wrap;
  counter-reset: list-counter;
}

.chat-message.user .message-text {
  background: #1F2937;
  color: #FFF;
  border-bottom-right-radius: 4px;
}

.chat-message.assistant .message-text {
  background: #F3F4F6;
  color: #374151;
  border-bottom-left-radius: 4px;
}

.typing-indicator,
.branch-loading {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  min-height: 36px;
  padding: 10px 14px;
  background: #F3F4F6;
  border-radius: 12px;
  border-bottom-left-radius: 4px;
}

.typing-indicator span,
.typing-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #9CA3AF;
  display: inline-block;
  animation: bounce 1.2s infinite ease-in-out;
}

.typing-indicator span:nth-child(2),
.typing-dot:nth-child(2) { animation-delay: 0.15s; }
.typing-indicator span:nth-child(3),
.typing-dot:nth-child(3) { animation-delay: 0.3s; }

@keyframes bounce {
  0%, 80%, 100% { transform: translateY(0); opacity: 0.45; }
  40% { transform: translateY(-5px); opacity: 1; }
}

.quick-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.prompt-btn,
.branch-btn {
  border: 1px solid #E5E5E5;
  background: #FFF;
  color: #222;
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
}

.prompt-btn:hover,
.branch-btn:hover {
  border-color: #BBB;
  background: #FAFAFA;
}

.chat-input-area {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  padding-top: 16px;
  border-top: 1px solid #E5E7EB;
}

.chat-input,
.branch-input {
  width: 100%;
  border: 1px solid #E5E7EB;
  border-radius: 8px;
  padding: 12px 16px;
  font-size: 14px;
  outline: none;
  resize: none;
  font-family: inherit;
  background: #FFF;
  line-height: 1.5;
  transition: border-color 0.2s ease;
}

.chat-input:focus,
.branch-input:focus {
  border-color: #1F2937;
}

.chat-input:disabled {
  background: #F9FAFB;
  cursor: not-allowed;
}

.send-btn {
  width: 44px;
  height: 44px;
  border: none;
  border-radius: 8px;
  background: #1F2937;
  color: #FFF;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.send-btn:hover:not(:disabled) {
  background: #374151;
}

.send-btn:disabled,
.branch-btn:disabled {
  background: #E5E7EB;
  color: #9CA3AF;
  cursor: not-allowed;
}

.branch-section {
  border-top: 1px solid #EAEAEA;
  padding-top: 14px;
}

.branch-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  cursor: pointer;
  margin-bottom: 10px;
}

.branch-title {
  font-size: 14px;
  font-weight: 700;
  color: #111;
}

.branch-subtitle {
  font-size: 12px;
  color: #888;
  margin-top: 2px;
}

.branch-toggle {
  font-size: 22px;
  line-height: 1;
  color: #666;
}

.branch-body {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.branch-result {
  border: 1px solid #EAEAEA;
  border-radius: 14px;
  padding: 12px;
  background: #FCFCFC;
}

.branch-result-title {
  font-size: 12px;
  font-weight: 700;
  color: #111;
  margin-bottom: 8px;
}

.branch-result-content {
  margin: 0;
  white-space: pre-wrap;
  font-family: 'JetBrains Mono', monospace;
  font-size: 12px;
  color: #333;
}

.branch-tree {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.branch-root {
  border: 1px dashed #D0D7DE;
  background: #FFF;
  border-radius: 10px;
  padding: 10px 12px;
}

.branch-root-label {
  font-size: 12px;
  color: #555;
  font-weight: 700;
}

.branch-lines {
  position: relative;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}

.branch-node {
  border: 1px solid #EAEAEA;
  border-radius: 12px;
  background: #FFF;
  padding: 12px;
  box-shadow: 0 8px 24px rgba(0,0,0,0.04);
}

.branch-node.recommended {
  border-color: #1565C0;
  background: #F7FBFF;
}

.branch-node-head {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
}

.branch-index {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #111;
  color: #FFF;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 800;
}

.branch-node h4 {
  margin: 0;
  font-size: 14px;
  flex: 1;
}

.recommended-badge {
  font-size: 10px;
  font-weight: 800;
  border-radius: 999px;
  padding: 3px 7px;
  background: #E3F2FD;
  color: #1565C0;
}

.branch-node-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 10px;
}

.branch-node-body p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: #444;
}

.score-row {
  display: grid;
  grid-template-columns: 82px 1fr 28px;
  align-items: center;
  gap: 8px;
  margin: 7px 0;
  font-size: 11px;
  color: #666;
}

.score-bar {
  height: 6px;
  background: #ECEFF1;
  border-radius: 999px;
  overflow: hidden;
}

.score-bar i {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #1565C0, #FF5722);
}

.branch-reason,
.recommendation-reason {
  margin-top: 10px;
  padding: 9px 10px;
  background: #FAFAFA;
  border-radius: 8px;
  font-size: 12px;
  color: #333;
  line-height: 1.5;
}
</style>
