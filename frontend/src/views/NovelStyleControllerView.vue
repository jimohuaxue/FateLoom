<template>
  <div class="style-view">
    <header class="app-header">
      <div class="header-left">
        <div class="brand" @click="router.push('/')">织命录</div>
      </div>
      <div class="header-center">
        <div class="view-switcher">
          <button class="switch-btn" @click="goProject">Project</button>
          <button class="switch-btn active">Style Controller</button>
          <button class="switch-btn" @click="goChapter">Chapter</button>
          <button class="switch-btn" @click="goCheckpoints">Checkpoints</button>
        </div>
      </div>
      <div class="header-right">
        <LanguageSwitcher />
        <div class="step-divider"></div>
        <div class="workflow-step">
          <span class="step-num">STYLE</span>
          <span class="step-name">文风控制器</span>
        </div>
        <div class="step-divider"></div>
        <span class="status-indicator" :class="busy ? 'processing' : 'completed'">
          <span class="dot"></span>{{ busy ? 'Processing' : 'Ready' }}
        </span>
      </div>
    </header>

    <main class="content-area">
      <section class="panel upload-panel">
        <div class="panel-head">
          <div>
            <p class="kicker">01 · References</p>
            <h1>拖拽上传喜欢的小说</h1>
            <p class="hint">支持 TXT / MD / EPUB / PDF；MOBI、AZW3、EQU 为 best-effort。系统只抽象文风，不复制原文。</p>
          </div>
          <button class="btn secondary" @click="loadAll" :disabled="busy">刷新</button>
        </div>

        <div
          class="dropzone"
          :class="{ dragging: isDragging }"
          @dragover.prevent="isDragging = true"
          @dragleave.prevent="isDragging = false"
          @drop.prevent="onDrop"
        >
          <input ref="fileInput" type="file" multiple class="hidden-input" accept=".txt,.md,.markdown,.epub,.pdf,.mobi,.azw3,.equ" @change="onFileInput" />
          <div class="drop-title">Drop files here</div>
          <p>或点击选择文件，上传后可逐本分析风格画像。</p>
          <button class="btn" @click="fileInput?.click()" :disabled="uploading">{{ uploading ? '上传中...' : '选择文件' }}</button>
        </div>

        <div v-if="parserCapabilities" class="capability-box" :class="{ fallback: parserCapabilities.mobi_quality !== 'high' }">
          <div class="capability-head">
            <strong>MOBI / AZW3 / EQU 解析能力</strong>
            <span class="badge" :class="parserCapabilities.mobi_quality === 'high' ? 'high' : 'low'">
              {{ parserCapabilities.mobi_quality === 'high' ? 'High' : 'Fallback' }}
            </span>
          </div>
          <p class="hint">
            {{ parserCapabilities.mobi_quality === 'high'
              ? '已检测到专业解析工具，电子书抽取质量较稳。'
              : '当前未检测到 Calibre / kindleunpack，会使用低置信度二进制兜底；建议安装工具后再上传 MOBI/AZW3。' }}
          </p>
          <div class="tool-grid">
            <span v-for="tool in parserToolRows" :key="tool.key" class="tool-pill" :class="{ ok: tool.available }">
              {{ tool.label }} · {{ tool.available ? 'OK' : 'Missing' }}
            </span>
          </div>
          <div v-if="installRecommendations.length" class="install-box">
            <strong>升级解析质量</strong>
            <p class="hint">安装任一专业工具后刷新页面，系统会自动从 Fallback 切换为 High。</p>
            <article v-for="item in installRecommendations" :key="item.name" class="install-card" :class="{ available: item.available }">
              <div class="install-head">
                <span>{{ item.name }}</span>
                <span class="badge" :class="item.available ? 'high' : 'low'">{{ item.available ? '已可用' : '待安装' }}</span>
              </div>
              <p class="meta">{{ item.purpose }}</p>
              <div v-for="cmd in item.commands || []" :key="cmd" class="command-row">
                <code>{{ cmd }}</code>
                <button class="tiny" @click="copyCommand(cmd)">复制</button>
              </div>
              <p v-if="item.verify" class="meta">验证：<code>{{ item.verify }}</code></p>
            </article>
          </div>
        </div>

        <div v-if="message" class="message">{{ message }}</div>
        <div v-if="error" class="message error">{{ error }}</div>

        <div v-if="analysisTaskId" class="task-box">
          <div class="task-row">
            <strong>{{ analysisTaskMessage || '文风分析任务运行中' }}</strong>
            <span>{{ analysisTaskProgress }}%</span>
          </div>
          <div class="mini-progress"><div :style="{ width: analysisTaskProgress + '%' }"></div></div>
          <p class="meta">Task ID: {{ analysisTaskId }}</p>
        </div>

        <div class="refs-list">
          <article v-for="ref in references" :key="ref.reference_id" class="ref-card" :class="ref.analysis_status">
            <div class="ref-top">
              <div>
                <h3>{{ ref.original_filename }}</h3>
                <p class="meta">{{ ref.extension?.toUpperCase() }} · {{ formatChars(ref.text_length) }} chars · {{ ref.parse_mode || '-' }}</p>
                <p class="meta">
                  解析质量：
                  <span class="badge tiny-badge" :class="ref.parse_quality || 'medium'">{{ parseQualityLabel(ref.parse_quality) }}</span>
                </p>
              </div>
              <span class="badge" :class="ref.analysis_status">{{ ref.analysis_status || 'uploaded' }}</span>
            </div>
            <p v-if="ref.profile?.style_name" class="style-name">{{ ref.profile.style_name }}</p>
            <p v-if="ref.profile?.abstract_profile" class="profile-text">{{ ref.profile.abstract_profile }}</p>
            <p v-if="ref.analysis_error" class="ref-error">{{ ref.analysis_error }}</p>
            <ul v-if="ref.parser_notes?.length" class="parser-notes">
              <li v-for="note in ref.parser_notes" :key="note">{{ note }}</li>
            </ul>
            <div class="ref-actions">
              <button class="tiny" @click="analyzeOne(ref)" :disabled="busy || ref.analysis_status === 'analyzed'">
                {{ ref.analysis_status === 'analyzed' ? '已分析' : '分析文风' }}
              </button>
              <button class="tiny danger" @click="removeOne(ref)" :disabled="busy">删除</button>
            </div>
          </article>
        </div>
      </section>

      <section class="panel control-panel">
        <div class="panel-head">
          <div>
            <p class="kicker">02 · Mix</p>
            <h2>多本文风混合调参</h2>
            <p class="hint">权重不必手动加到 100，后端会归一化。滑杆越高，对应倾向越强。</p>
          </div>
          <button class="btn secondary" @click="analyzeAll" :disabled="busy || !references.length">批量分析</button>
        </div>

        <div v-if="analyzedReferences.length" class="weights-box">
          <div v-for="ref in analyzedReferences" :key="ref.reference_id" class="slider-row">
            <label>{{ ref.original_filename }}</label>
            <input v-model.number="weights[ref.reference_id]" type="range" min="0" max="100" />
            <span>{{ weights[ref.reference_id] || 0 }}%</span>
          </div>
        </div>
        <div v-else class="empty-box">暂无已分析参考。先上传并分析至少一本。</div>

        <div class="controls-grid">
          <div v-for="item in controlItems" :key="item.key" class="control-item">
            <label>{{ item.label }}</label>
            <input v-model.number="controls[item.key]" type="range" min="0" max="100" />
            <span>{{ controls[item.key] }}</span>
          </div>
        </div>

        <textarea v-model="extraInstruction" class="textarea" rows="3" placeholder="补充风格要求：例如更通顺、少术语堆叠、对白更锋利、不要过度古风。"></textarea>

        <div class="action-row">
          <button class="btn primary" @click="mixStyle" :disabled="busy || !analyzedReferences.length">生成混合文风</button>
          <button class="btn" @click="applyStyle" :disabled="busy || !candidateStyle">应用到项目</button>
        </div>

        <div v-if="candidateStyle" class="style-output">
          <div class="output-head">
            <h3>候选文风配置</h3>
            <span>{{ candidateStyle.tone || 'Custom Style' }}</span>
          </div>
          <div class="style-grid">
            <div><b>句式</b><p>{{ candidateStyle.sentence_style || '-' }}</p></div>
            <div><b>节奏</b><p>{{ candidateStyle.pacing || '-' }}</p></div>
            <div><b>对白</b><p>{{ candidateStyle.dialogue_density || '-' }}</p></div>
            <div><b>描写</b><p>{{ candidateStyle.description_density || '-' }}</p></div>
          </div>
          <h4>文风圣经</h4>
          <p class="long-text">{{ candidateStyle.prose_style_bible }}</p>
          <h4>通顺度规则</h4>
          <ul><li v-for="rule in candidateStyle.fluency_rules || []" :key="rule">{{ rule }}</li></ul>
          <h4>参考边界</h4>
          <p class="long-text">{{ candidateStyle.imitation_policy }}</p>
        </div>
      </section>

      <section class="panel preview-panel">
        <div class="panel-head">
          <div>
            <p class="kicker">03 · Preview</p>
            <h2>预览文风效果</h2>
            <p class="hint">输入一段剧情，预览不会写入章节；满意后再应用到项目。</p>
          </div>
        </div>
        <textarea v-model="previewText" class="textarea preview-input" rows="9"></textarea>
        <div class="action-row">
          <button class="btn primary" @click="previewStyle" :disabled="busy">生成预览</button>
        </div>

        <div v-if="previewResult?.variants?.length" class="preview-list">
          <article v-for="(variant, index) in previewResult.variants" :key="index" class="preview-card">
            <div class="preview-card-head">
              <h3>{{ variant.name || `预览 ${index + 1}` }}</h3>
              <span class="badge" :class="variant.risk_level === '高' ? 'failed' : 'analyzed'">{{ variant.risk_level || '低' }}</span>
            </div>
            <p class="preview-text">{{ variant.preview_text }}</p>
            <ul v-if="variant.style_notes?.length">
              <li v-for="note in variant.style_notes" :key="note">{{ note }}</li>
            </ul>
          </article>
        </div>

        <div class="history-box">
          <div class="panel-head compact">
            <div>
              <p class="kicker">04 · History</p>
              <h2>文风版本历史</h2>
            </div>
            <button class="btn secondary" @click="loadHistory" :disabled="busy">刷新</button>
          </div>
          <div v-if="!styleHistory.length" class="empty-box">暂无文风应用历史。</div>
          <article v-for="item in styleHistory.slice(0, 8)" :key="item.version_id" class="history-item">
            <div>
              <strong>{{ item.operation || 'apply' }}</strong>
              <p class="meta">{{ formatTime(item.created_at) }} · {{ item.tone || '-' }}</p>
              <p class="meta">{{ item.version_id }}</p>
            </div>
            <div class="history-actions">
              <button class="tiny" @click="restoreHistory(item, 'after')" :disabled="busy">恢复 after</button>
              <button class="tiny danger" @click="restoreHistory(item, 'before')" :disabled="busy">恢复 before</button>
            </div>
          </article>
        </div>
      </section>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import { getTaskStatus } from '../api/graph'
import {
  getNovelProject,
  getStyleParserCapabilities,
  listStyleReferences,
  uploadStyleReferences,
  analyzeStyleReference,
  analyzeStyleReferences,
  deleteStyleReference,
  mixProjectStyle,
  previewProjectStyle,
  applyProjectStyle,
  listStyleHistory,
  rollbackStyleHistory,
} from '../api/novel'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => route.params.projectId)
const projectData = ref(null)
const references = ref([])
const styleHistory = ref([])
const parserCapabilities = ref(null)
const fileInput = ref(null)
const isDragging = ref(false)
const uploading = ref(false)
const analyzing = ref(false)
const mixing = ref(false)
const previewing = ref(false)
const applying = ref(false)
const rollingBack = ref(false)
const message = ref('')
const error = ref('')
const weights = ref({})
const candidateStyle = ref(null)
const previewResult = ref(null)
const extraInstruction = ref('')
const previewText = ref('林砚站在雨里，掌心还残着半分热意。执事堂的灯火隔着长街，像一排冷眼。他知道自己不能退。可他也知道，今夜之后，所有人都会重新估量他。')
const analysisTaskId = ref('')
const analysisTaskProgress = ref(0)
const analysisTaskMessage = ref('')
let analysisPollTimer = null

const controls = ref({
  fluency: 90,
  dialogue_sharpness: 65,
  blank_leaving: 60,
  classical_flavor: 40,
  youthful_heat: 55,
  commercial_pacing: 75,
  description_density: 50,
  pressure: 60,
})

const controlItems = [
  { key: 'fluency', label: '通顺度' },
  { key: 'dialogue_sharpness', label: '对白锋利度' },
  { key: 'blank_leaving', label: '留白感' },
  { key: 'classical_flavor', label: '古风浓度' },
  { key: 'youthful_heat', label: '少年热血感' },
  { key: 'commercial_pacing', label: '爽文节奏' },
  { key: 'description_density', label: '描写密度' },
  { key: 'pressure', label: '压迫感' },
]

const busy = computed(() => uploading.value || analyzing.value || mixing.value || previewing.value || applying.value || rollingBack.value)
const analyzedReferences = computed(() => references.value.filter(item => item.analysis_status === 'analyzed' && item.profile))
const parserToolRows = computed(() => {
  const tools = parserCapabilities.value?.tools || {}
  return [
    { key: 'ebook-convert', label: 'Calibre ebook-convert', available: Boolean(tools.calibre_ebook_convert) },
    { key: 'ebook-meta', label: 'Calibre ebook-meta', available: Boolean(tools.calibre_ebook_meta) },
    { key: 'kindleunpack', label: 'kindleunpack', available: Boolean(tools.kindleunpack) },
  ]
})
const installRecommendations = computed(() => parserCapabilities.value?.install_recommendations || [])

const formatChars = (value) => {
  const n = Number(value || 0)
  if (n >= 10000) return `${(n / 10000).toFixed(1)}w`
  return String(n)
}

const formatTime = (value) => {
  if (!value) return '-'
  try { return new Date(value).toLocaleString() } catch (_) { return value }
}

const parseQualityLabel = (value) => {
  const labels = {
    high: '高',
    medium: '中',
    low: '低',
    failed: '失败',
    rejected: '拒绝',
  }
  return labels[value] || value || '未知'
}

const setError = (e, fallback = '操作失败') => {
  error.value = e?.message || fallback
}

const copyCommand = async (command) => {
  try {
    await navigator.clipboard.writeText(command)
    message.value = '安装命令已复制'
  } catch (_) {
    message.value = command
  }
}

const syncDefaultWeights = () => {
  const next = { ...weights.value }
  const analyzed = analyzedReferences.value
  const defaultWeight = analyzed.length ? Math.round(100 / analyzed.length) : 0
  for (const ref of analyzed) {
    if (next[ref.reference_id] == null) next[ref.reference_id] = defaultWeight
  }
  weights.value = next
}

const loadHistory = async () => {
  try {
    const res = await listStyleHistory(projectId.value)
    if (res.success) styleHistory.value = res.data.history || []
  } catch (e) {
    // 历史加载失败不阻断主流程
    console.warn('load style history failed', e)
  }
}

const loadParserCapabilities = async () => {
  try {
    const res = await getStyleParserCapabilities()
    if (res.success) parserCapabilities.value = res.data
  } catch (e) {
    // 解析能力提示只影响 UI 提醒，不阻断文风控制器主流程
    console.warn('load style parser capabilities failed', e)
  }
}

const loadAll = async () => {
  error.value = ''
  try {
    const [projectRes, refRes, historyRes] = await Promise.all([
      getNovelProject(projectId.value),
      listStyleReferences(projectId.value),
      listStyleHistory(projectId.value),
    ])
    if (projectRes.success) projectData.value = projectRes.data
    if (refRes.success) references.value = refRes.data.references || []
    if (historyRes.success) styleHistory.value = historyRes.data.history || []
    syncDefaultWeights()
    await loadParserCapabilities()
  } catch (e) {
    setError(e, '加载文风控制器失败')
  }
}

const uploadFiles = async (files) => {
  if (!files?.length) return
  uploading.value = true
  error.value = ''
  message.value = ''
  try {
    const form = new FormData()
    Array.from(files).forEach(file => form.append('files', file))
    const res = await uploadStyleReferences(projectId.value, form)
    if (res.success) {
      message.value = `已上传 ${res.data.references?.length || 0} 个文风参考`
      await loadAll()
    }
  } catch (e) {
    setError(e, '上传失败')
  } finally {
    uploading.value = false
    isDragging.value = false
    if (fileInput.value) fileInput.value.value = ''
  }
}

const onDrop = (event) => uploadFiles(event.dataTransfer.files)
const onFileInput = (event) => uploadFiles(event.target.files)

const stopAnalysisPolling = () => {
  if (analysisPollTimer) clearInterval(analysisPollTimer)
  analysisPollTimer = null
}

const pollAnalysisTask = async () => {
  if (!analysisTaskId.value) return
  try {
    const res = await getTaskStatus(analysisTaskId.value)
    if (!res.success) return
    const task = res.data
    analysisTaskProgress.value = task.progress || 0
    analysisTaskMessage.value = task.message || analysisTaskMessage.value
    if (task.status === 'completed') {
      stopAnalysisPolling()
      analyzing.value = false
      message.value = '文风分析完成'
      await loadAll()
      analysisTaskId.value = ''
    } else if (task.status === 'failed') {
      stopAnalysisPolling()
      analyzing.value = false
      error.value = task.error || '文风分析失败'
      await loadAll()
      analysisTaskId.value = ''
    }
  } catch (e) {
    stopAnalysisPolling()
    analyzing.value = false
    setError(e, '文风分析任务查询失败')
  }
}

const startAnalysisTask = async (taskId, initialMessage = '文风分析任务已启动') => {
  analysisTaskId.value = taskId
  analysisTaskProgress.value = 0
  analysisTaskMessage.value = initialMessage
  analyzing.value = true
  stopAnalysisPolling()
  await pollAnalysisTask()
  if (analysisTaskId.value) analysisPollTimer = setInterval(pollAnalysisTask, 2000)
}

const analyzeOne = async (ref) => {
  error.value = ''
  message.value = `正在启动分析：${ref.original_filename}`
  try {
    const res = await analyzeStyleReference(projectId.value, ref.reference_id)
    if (res.data?.task_id) {
      await startAnalysisTask(res.data.task_id, `正在分析：${ref.original_filename}`)
    } else {
      message.value = `分析完成：${ref.original_filename}`
      await loadAll()
    }
  } catch (e) {
    analyzing.value = false
    setError(e, '分析失败')
  }
}

const analyzeAll = async () => {
  error.value = ''
  message.value = '正在启动批量文风分析...'
  try {
    const res = await analyzeStyleReferences(projectId.value, {})
    if (res.data?.task_id) {
      await startAnalysisTask(res.data.task_id, '正在批量分析文风参考...')
    } else {
      message.value = '批量分析完成'
      await loadAll()
    }
  } catch (e) {
    analyzing.value = false
    setError(e, '批量分析失败')
    await loadAll()
  }
}

const removeOne = async (ref) => {
  if (!window.confirm(`删除文风参考：${ref.original_filename}？`)) return
  error.value = ''
  try {
    await deleteStyleReference(projectId.value, ref.reference_id)
    message.value = '已删除文风参考'
    await loadAll()
  } catch (e) {
    setError(e, '删除失败')
  }
}

const buildMixPayload = () => ({
  weights: analyzedReferences.value.map(ref => ({
    reference_id: ref.reference_id,
    weight: Number(weights.value[ref.reference_id] || 0),
  })),
  controls: controls.value,
  extra_instruction: extraInstruction.value,
})

const mixStyle = async () => {
  mixing.value = true
  error.value = ''
  message.value = '正在生成混合文风...'
  try {
    const res = await mixProjectStyle(projectId.value, buildMixPayload())
    candidateStyle.value = res.data.style_config
    message.value = '候选文风已生成，可以预览或应用'
  } catch (e) {
    setError(e, '混合文风失败')
  } finally {
    mixing.value = false
  }
}

const previewStyle = async () => {
  previewing.value = true
  error.value = ''
  try {
    const res = await previewProjectStyle(projectId.value, {
      text: previewText.value,
      style_config: candidateStyle.value || projectData.value?.style || {},
      variant_count: 2,
    })
    previewResult.value = res.data
  } catch (e) {
    setError(e, '预览失败')
  } finally {
    previewing.value = false
  }
}

const applyStyle = async () => {
  if (!candidateStyle.value) return
  applying.value = true
  error.value = ''
  try {
    const res = await applyProjectStyle(projectId.value, {
      style_config: candidateStyle.value,
      merge: true,
      reason: 'apply mixed style from style controller',
    })
    projectData.value = res.data
    message.value = '文风配置已应用到项目，后续章节生成会自动使用'
    await loadHistory()
  } catch (e) {
    setError(e, '应用失败')
  } finally {
    applying.value = false
  }
}

const restoreHistory = async (item, targetVersion) => {
  if (!window.confirm(`确认恢复 ${item.version_id} 的 ${targetVersion} 文风？`)) return
  rollingBack.value = true
  error.value = ''
  try {
    const res = await rollbackStyleHistory(projectId.value, item.version_id, {
      target_version: targetVersion,
      reason: `manual rollback to ${targetVersion}`,
    })
    if (res.success) projectData.value = res.data
    message.value = `已恢复文风历史：${item.version_id}/${targetVersion}`
    await loadHistory()
  } catch (e) {
    setError(e, '回滚失败')
  } finally {
    rollingBack.value = false
  }
}

const goProject = () => router.push({ name: 'NovelProcess', params: { projectId: projectId.value } })
const goChapter = () => router.push({ name: 'NovelChapter', params: { projectId: projectId.value } })
const goCheckpoints = () => router.push({ name: 'NovelCheckpoints', params: { projectId: projectId.value } })

onMounted(loadAll)
onUnmounted(stopAnalysisPolling)
</script>

<style scoped>
.style-view { height: 100vh; display: flex; flex-direction: column; background: #fafafa; font-family: 'Space Grotesk', 'Noto Sans SC', system-ui, sans-serif; color: #111; }
.app-header { height: 60px; border-bottom: 1px solid #EAEAEA; display: flex; align-items: center; justify-content: space-between; padding: 0 24px; background: #FFF; z-index: 10; position: relative; }
.header-center { position: absolute; left: 50%; transform: translateX(-50%); }
.brand { font-weight: 900; font-size: 18px; letter-spacing: 0.16em; cursor: pointer; }
.view-switcher { display: flex; background: #F5F5F5; padding: 4px; border-radius: 6px; gap: 4px; }
.switch-btn { border: none; background: transparent; padding: 6px 14px; font-size: 12px; font-weight: 700; color: #666; border-radius: 4px; cursor: pointer; }
.switch-btn.active { background: #FFF; color: #000; box-shadow: 0 2px 4px rgba(0,0,0,0.05); }
.header-right { display: flex; align-items: center; gap: 16px; }
.workflow-step { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.step-num { font-family: 'JetBrains Mono', monospace; font-weight: 700; color: #999; }
.step-name { font-weight: 700; }
.step-divider { width: 1px; height: 14px; background-color: #E0E0E0; }
.status-indicator { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #666; font-weight: 600; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: #4CAF50; }
.status-indicator.processing .dot { background: #FF5722; animation: pulse 1s infinite; }
@keyframes pulse { 50% { opacity: .5; } }
.content-area { flex: 1; display: grid; grid-template-columns: 1fr 1.1fr 1fr; gap: 18px; padding: 18px; overflow: hidden; }
.panel { background: #fff; border: 1px solid #eaeaea; border-radius: 12px; padding: 18px; overflow-y: auto; box-shadow: 0 2px 10px rgba(0,0,0,.03); }
.panel-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 16px; }
.kicker { font-size: 11px; color: #FF5722; font-weight: 900; letter-spacing: .08em; margin: 0 0 6px; }
h1, h2, h3, h4 { margin: 0; }
h1 { font-size: 22px; }
h2 { font-size: 18px; }
h3 { font-size: 14px; }
h4 { font-size: 13px; margin-top: 14px; }
.hint { color: #777; font-size: 12px; line-height: 1.6; margin: 8px 0 0; }
.dropzone { border: 1.5px dashed #ddd; border-radius: 12px; padding: 24px; text-align: center; background: #fcfcfc; transition: .2s; }
.dropzone.dragging { border-color: #FF5722; background: #fff7f3; }
.drop-title { font-size: 18px; font-weight: 900; margin-bottom: 6px; }
.capability-box { border: 1px solid #dcebdc; border-radius: 12px; padding: 12px; background: #f7fbf7; margin-top: 12px; }
.capability-box.fallback { border-color: #ffe0d3; background: #fff7f3; }
.capability-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.tool-grid { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.tool-pill { border: 1px solid #ead4ca; color: #a94418; background: #fff; border-radius: 999px; padding: 5px 9px; font-size: 11px; font-weight: 800; }
.tool-pill.ok { border-color: #c8e6c9; color: #2E7D32; background: #f8fff8; }
.install-box { border-top: 1px dashed #ead4ca; margin-top: 12px; padding-top: 12px; }
.install-card { border: 1px solid #f0dfd6; border-radius: 10px; padding: 10px; background: #fff; margin-top: 10px; }
.install-card.available { border-color: #c8e6c9; background: #fbfffb; }
.install-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 13px; font-weight: 900; }
.command-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 8px; }
code { font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; background: #f5f5f5; border-radius: 6px; padding: 3px 6px; color: #333; word-break: break-all; }
.command-row code { flex: 1; }
.hidden-input { display: none; }
.btn { border: none; background: #111; color: #fff; border-radius: 8px; padding: 10px 14px; font-weight: 800; cursor: pointer; }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.btn.secondary { background: #fff; color: #111; border: 1px solid #ddd; }
.btn.primary { background: #FF5722; }
.message { margin-top: 12px; padding: 10px 12px; border-radius: 8px; background: #f2f8f2; color: #2E7D32; font-size: 12px; }
.message.error, .ref-error { background: #fff2f2; color: #c62828; }
.refs-list { display: flex; flex-direction: column; gap: 12px; margin-top: 16px; }
.ref-card { border: 1px solid #eee; border-radius: 10px; padding: 12px; background: #fff; }
.ref-card.analyzed { border-color: #d9ecd9; }
.ref-top, .preview-card-head, .output-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.meta { font-size: 11px; color: #888; margin: 4px 0 0; }
.badge { font-size: 10px; padding: 4px 8px; border-radius: 999px; background: #eee; color: #666; font-weight: 900; white-space: nowrap; }
.badge.analyzed { background: #E8F5E9; color: #2E7D32; }
.badge.failed, .badge.extract_failed, .badge.rejected { background: #FFEBEE; color: #C62828; }
.badge.uploaded { background: #FFF3E0; color: #E65100; }
.badge.high { background: #E8F5E9; color: #2E7D32; }
.badge.medium { background: #E3F2FD; color: #1565C0; }
.badge.low { background: #FFF3E0; color: #E65100; }
.badge.tiny-badge { font-size: 9px; padding: 2px 6px; vertical-align: 1px; }
.style-name { font-weight: 800; margin: 10px 0 6px; }
.profile-text, .long-text { color: #444; line-height: 1.7; font-size: 13px; white-space: pre-wrap; }
.parser-notes { margin: 8px 0 0; background: #fff8f4; border-radius: 8px; padding: 8px 8px 8px 24px; color: #9a3b13; font-size: 12px; }
.ref-actions, .action-row { display: flex; gap: 10px; margin-top: 12px; flex-wrap: wrap; }
.tiny { border: 1px solid #ddd; background: #fff; border-radius: 6px; padding: 6px 9px; cursor: pointer; font-size: 12px; font-weight: 700; }
.tiny.danger { color: #c62828; }
.weights-box, .empty-box { border: 1px solid #eee; border-radius: 10px; padding: 12px; background: #fafafa; margin-bottom: 14px; }
.empty-box { color: #888; font-size: 13px; }
.slider-row, .control-item { display: grid; grid-template-columns: minmax(120px, 1fr) 1.2fr 44px; gap: 10px; align-items: center; margin: 8px 0; font-size: 12px; }
.controls-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px 14px; margin: 14px 0; }
.control-item { grid-template-columns: 90px 1fr 34px; }
.textarea { width: 100%; box-sizing: border-box; resize: vertical; border: 1px solid #ddd; border-radius: 10px; padding: 12px; font-family: inherit; line-height: 1.6; }
.preview-input { min-height: 180px; }
.style-output, .preview-card { border: 1px solid #eee; border-radius: 12px; padding: 14px; background: #fff; margin-top: 16px; }
.style-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 14px 0; }
.style-grid > div { background: #fafafa; border: 1px solid #eee; border-radius: 8px; padding: 10px; }
.style-grid p { margin: 6px 0 0; font-size: 12px; color: #555; }
ul { padding-left: 18px; color: #444; font-size: 13px; line-height: 1.6; }
.preview-list { display: flex; flex-direction: column; gap: 14px; margin-top: 16px; }
.preview-text { white-space: pre-wrap; line-height: 1.9; color: #222; }
.task-box { border: 1px solid #ffe0d3; background: #fff7f3; border-radius: 10px; padding: 12px; margin-top: 12px; }
.task-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: 13px; }
.mini-progress { height: 8px; background: #f0e1dc; border-radius: 999px; overflow: hidden; margin-top: 10px; }
.mini-progress > div { height: 100%; background: #FF5722; transition: width .25s; }
.history-box { border-top: 1px solid #eee; margin-top: 22px; padding-top: 18px; }
.panel-head.compact { margin-bottom: 10px; }
.history-item { border: 1px solid #eee; border-radius: 10px; padding: 10px; margin-top: 10px; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.history-actions { display: flex; flex-direction: column; gap: 6px; min-width: 92px; }
@media (max-width: 1200px) { .content-area { grid-template-columns: 1fr; overflow-y: auto; } .panel { overflow-y: visible; } .header-center { display: none; } }
</style>
