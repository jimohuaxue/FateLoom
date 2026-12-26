<template>
  <div class="home-container">
    <!-- 顶部导航栏 -->
    <nav class="navbar">
      <div class="nav-brand">织命录</div>
      <div class="nav-links">
        <LanguageSwitcher />
        <button class="settings-btn" @click="openSettings">
          {{ $t('nav.settings') }} <span class="settings-icon">⚙</span>
        </button>
      </div>
    </nav>

    <!-- Settings Drawer Overlay -->
    <transition name="fade">
      <div v-if="settingsOpen" class="drawer-overlay" @click="closeSettings"></div>
    </transition>

    <!-- Settings Drawer -->
    <transition name="slide-drawer">
      <div v-if="settingsOpen" class="settings-drawer">
        <div class="drawer-header">
          <div class="drawer-title">
            <span class="drawer-title-icon">⚙</span>
            {{ $t('settings.title') }}
          </div>
          <button class="drawer-close" @click="closeSettings">×</button>
        </div>

        <div class="drawer-body">
          <!-- LLM Section -->
          <div class="settings-section">
            <div class="settings-section-header">
              <span class="section-badge">01</span>
              {{ $t('settings.llmSection') }}
            </div>
            <p class="settings-section-desc">{{ $t('settings.llmDesc') }}</p>

            <section v-if="credentials" class="key-storage" aria-live="polite">
              <h4>{{ $t('settings.credentialStorage') }}</h4>
              <p>{{ $t(credentials.desktop ? 'settings.credentialDesktop' : 'settings.credentialServer') }}</p>
              <div v-for="slot in credentialSlots" :key="slot.key" class="key-source">
                <strong>{{ $t(slot.label) }}</strong>
                <span :class="{ 'key-warning': slot.source.endsWith('_error') }">
                  {{ $t(`settings.credentialSources.${slot.source}`) }}
                </span>
                <template v-if="slot.legacy && slot.legacy !== 'none' && !slot.read_only">
                  <p class="key-warning">{{ $t(`settings.credentialLegacy.${slot.legacy}`) }}</p>
                  <button v-if="slot.legacy === 'copy'" class="fetch-btn" :disabled="settingsSaving || !!form[slot.key]"
                          @click="changeCredential(slot.key, false)">{{ $t('settings.copyCredential') }}</button>
                  <button v-else-if="slot.legacy === 'verified'" class="fetch-btn" :disabled="settingsSaving || !!form[slot.key]"
                          @click="confirmCleanup(slot)">{{ $t('settings.cleanupCredential') }}</button>
                </template>
              </div>
            </section>

            <div class="settings-field">
              <label class="settings-label">{{ $t('settings.llmApiKey') }}</label>
              <div class="settings-current" :class="{ 'not-set': !currentSettings.has_llm_key }">
                <span class="current-tag" :class="{ warn: !currentSettings.has_llm_key }">
                  {{ currentSettings.has_llm_key ? $t('settings.configured') : $t('settings.notSet') }}
                </span>
                <span class="current-val">
                  {{ currentSettings.has_llm_key ? $t('settings.apiKeyHidden') : $t('settings.apiKeyNotConfigured') }}
                </span>
              </div>
              <input
                v-model="form.llm_api_key"
                autocomplete="new-password"
                :disabled="settingsSaving || !credentials || credentials.llm_api_key.read_only"
                :aria-label="$t('settings.llmApiKey')"
                type="password"
                class="settings-input"
                :placeholder="keyPlaceholder('llm_api_key', 'settings.llmApiKeyPlaceholder')"
              />
            </div>

            <div class="settings-field">
              <label class="settings-label">{{ $t('settings.llmBaseUrl') }}</label>
              <input
                v-model="form.llm_base_url"
                type="text"
                class="settings-input"
                :placeholder="$t('settings.llmBaseUrlPlaceholder')"
              />
            </div>

            <div class="settings-section-divider"></div>

            <div v-if="currentSettings.storage_engine === 'files'" class="settings-field">
              <div class="settings-label-row">
                <label class="settings-label">{{ $t('settings.timelineDatabaseSection') }}</label>
                <span class="settings-inline-hint">{{ $t('settings.timelineDatabaseHint') }}</span>
              </div>
              <p class="settings-section-desc">{{ $t('settings.timelineDatabaseDesc') }}</p>
              <div class="settings-current" :class="{ 'not-set': !currentSettings.timeline_database_host }">
                <span class="current-tag" :class="{ warn: !currentSettings.timeline_database_host }">
                  {{ currentSettings.timeline_database_host ? $t('settings.configured') : $t('settings.notSet') }}
                </span>
                <span class="current-val">
                  {{
                    currentSettings.timeline_database_host
                      ? `${currentSettings.timeline_database_host}:${currentSettings.timeline_database_port || '5432'}`
                      : $t('settings.timelineDatabaseNotConfigured')
                  }}
                </span>
              </div>
              <div class="db-grid">
                <input
                  v-model="form.timeline_database_host"
                  type="text"
                  class="settings-input"
                  :placeholder="$t('settings.timelineDatabaseHostPlaceholder')"
                />
                <input
                  v-model="form.timeline_database_port"
                  type="text"
                  class="settings-input"
                  :placeholder="$t('settings.timelineDatabasePortPlaceholder')"
                />
              </div>
            </div>

            <!-- Models -->
            <div class="settings-field">
              <div class="settings-label-row">
                <label class="settings-label">{{ $t('settings.modelsSection') }}</label>
                <button class="fetch-btn" @click="handleFetchModels" :disabled="modelsFetching">
                  <span>{{ modelsFetching ? $t('settings.fetchingModels') : $t('settings.fetchModels') }}</span>
                  <span class="fetch-icon">{{ modelsFetching ? '…' : '↓' }}</span>
                </button>
              </div>
              <p class="settings-section-desc" style="margin-bottom:10px;">{{ $t('settings.fetchModelsHint') }}</p>

              <input
                v-model="form.llm_model_name"
                type="text"
                class="settings-input"
                :placeholder="$t('settings.llmModelNamePlaceholder')"
              />

              <!-- Model list (shown after fetch) -->
              <div v-if="modelsList.length > 0" class="models-panel">
                <div class="models-search-row">
                  <span class="models-search-icon">⌕</span>
                  <input
                    v-model="modelsSearch"
                    type="text"
                    class="models-search-input"
                    :placeholder="$t('settings.searchModels')"
                  />
                </div>
                <div class="models-count">
                  {{ $t('settings.showingModels', { count: filteredModels.length }) }}
                </div>
                <div class="models-list">
                  <div
                    v-for="m in filteredModels"
                    :key="m"
                    class="model-item"
                    :class="{ selected: form.llm_model_name === m }"
                    @click="form.llm_model_name = m"
                  >
                    <span class="model-name">{{ m }}</span>
                    <span v-if="form.llm_model_name === m" class="model-check">✓</span>
                  </div>
                </div>
              </div>
              <div v-if="modelsFetchError" class="models-error">{{ modelsFetchError }}</div>
            </div>
          </div>

          <!-- Runtime Tunables -->
          <div class="settings-section">
            <div class="settings-section-header">
              <span class="section-badge">02</span>
              {{ $t('settings.runtimeSection') }}
            </div>
            <p class="settings-section-desc">{{ $t('settings.runtimeDesc') }}</p>

            <div class="settings-subsection-title">{{ $t('settings.localGraphSection') }}</div>
            <div v-if="currentSettings.storage_engine === 'files'" class="settings-field">
              <label class="settings-label">{{ $t('settings.localGraphDir') }}</label>
              <input v-model="form.local_graph_dir" type="text" class="settings-input" :placeholder="$t('settings.localGraphDirPlaceholder')" />
            </div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.localGraphMaxLlmChunks') }}</label>
                <input v-model.number="form.local_graph_max_llm_chunks" type="number" min="0" max="10000" class="settings-input" />
                <p class="settings-help">{{ $t('settings.localGraphMaxLlmChunksHelp') }}</p>
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.localGraphExtractBatchChars') }}</label>
                <input v-model.number="form.local_graph_extract_batch_chars" type="number" min="500" max="200000" class="settings-input" />
                <p class="settings-help">{{ $t('settings.localGraphExtractBatchCharsHelp') }}</p>
              </div>
            </div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.defaultChunkSize') }}</label>
                <input v-model.number="form.default_chunk_size" type="number" min="100" max="20000" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.defaultChunkOverlap') }}</label>
                <input v-model.number="form.default_chunk_overlap" type="number" min="0" max="10000" class="settings-input" />
              </div>
            </div>

            <div class="settings-section-divider"></div>
            <div class="settings-subsection-title">{{ $t('settings.llmRuntimeSection') }}</div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.llmTimeoutSeconds') }}</label>
                <input v-model.number="form.llm_timeout_seconds" type="number" min="1" max="3600" step="1" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.llmMaxTokens') }}</label>
                <input v-model.number="form.llm_max_tokens" type="number" min="256" max="128000" step="256" class="settings-input" />
                <p class="settings-help">{{ $t('settings.llmMaxTokensHelp') }}</p>
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.oasisDefaultMaxRounds') }}</label>
                <input v-model.number="form.oasis_default_max_rounds" type="number" min="1" max="10000" class="settings-input" />
              </div>
            </div>

            <div class="settings-section-divider"></div>
            <div class="settings-subsection-title">{{ $t('settings.boostLlmSection') }}</div>
            <p class="settings-section-desc">{{ $t('settings.boostLlmDesc') }}</p>
            <div class="settings-current" :class="{ 'not-set': !currentSettings.has_llm_boost_key }">
              <span class="current-tag" :class="{ warn: !currentSettings.has_llm_boost_key }">
                {{ currentSettings.has_llm_boost_key ? $t('settings.configured') : $t('settings.notSet') }}
              </span>
              <span class="current-val">
                {{ currentSettings.has_llm_boost_key ? $t('settings.apiKeyHidden') : $t('settings.boostApiKeyNotConfigured') }}
              </span>
            </div>
            <div class="settings-field">
              <label class="settings-label">{{ $t('settings.boostApiKey') }}</label>
              <input v-model="form.llm_boost_api_key" type="password" class="settings-input" autocomplete="new-password"
                     :disabled="settingsSaving || !credentials || credentials.llm_boost_api_key.read_only"
                     :aria-label="$t('settings.boostApiKey')"
                     :placeholder="keyPlaceholder('llm_boost_api_key', 'settings.boostApiKeyPlaceholder')" />
            </div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.boostBaseUrl') }}</label>
                <input v-model="form.llm_boost_base_url" type="text" class="settings-input" :placeholder="$t('settings.llmBaseUrlPlaceholder')" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.boostModelName') }}</label>
                <input v-model="form.llm_boost_model_name" type="text" class="settings-input" :placeholder="$t('settings.llmModelNamePlaceholder')" />
              </div>
            </div>
          </div>

          <!-- Agent Tunables -->
          <div class="settings-section">
            <div class="settings-section-header">
              <span class="section-badge">03</span>
              {{ $t('settings.agentSection') }}
            </div>
            <p class="settings-section-desc">{{ $t('settings.agentDesc') }}</p>

            <div class="settings-subsection-title">{{ $t('settings.reportAgentSection') }}</div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.reportAgentMaxToolCalls') }}</label>
                <input v-model.number="form.report_agent_max_tool_calls" type="number" min="0" max="50" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.reportAgentMinToolCalls') }}</label>
                <input v-model.number="form.report_agent_min_tool_calls" type="number" min="0" max="50" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.reportAgentMaxReflectionRounds') }}</label>
                <input v-model.number="form.report_agent_max_reflection_rounds" type="number" min="1" max="50" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.reportAgentMaxChatToolCalls') }}</label>
                <input v-model.number="form.report_agent_max_chat_tool_calls" type="number" min="0" max="20" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.reportAgentTemperature') }}</label>
                <input v-model.number="form.report_agent_temperature" type="number" min="0" max="2" step="0.1" class="settings-input" />
              </div>
            </div>

            <div class="settings-section-divider"></div>
            <div class="settings-subsection-title">{{ $t('settings.novelAgentSection') }}</div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.novelChapterAgentTemperature') }}</label>
                <input v-model.number="form.novel_chapter_agent_temperature" type="number" min="0" max="2" step="0.1" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.novelChapterMaxToolCalls') }}</label>
                <input v-model.number="form.novel_chapter_max_tool_calls" type="number" min="0" max="50" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.novelChapterDraftMaxTokens') }}</label>
                <input v-model.number="form.novel_chapter_draft_max_tokens" type="number" min="0" max="128000" step="512" class="settings-input" />
                <p class="settings-help">{{ $t('settings.novelChapterDraftMaxTokensHelp') }}</p>
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.novelCharacterGeneratorTemperature') }}</label>
                <input v-model.number="form.novel_character_generator_temperature" type="number" min="0" max="2" step="0.1" class="settings-input" />
              </div>
            </div>

            <div class="settings-section-divider"></div>
            <div class="settings-subsection-title">{{ $t('settings.simulationConfigSection') }}</div>
            <div class="settings-grid two">
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.simulationConfigMaxContextLength') }}</label>
                <input v-model.number="form.simulation_config_max_context_length" type="number" min="1000" max="500000" class="settings-input" />
              </div>
              <div class="settings-field">
                <label class="settings-label">{{ $t('settings.simulationConfigAgentsPerBatch') }}</label>
                <input v-model.number="form.simulation_config_agents_per_batch" type="number" min="1" max="200" class="settings-input" />
              </div>
            </div>
          </div>

          <p class="leave-empty-hint">{{ $t('settings.leaveEmptyHint') }}</p>
        </div>

        <div class="drawer-footer">
          <div v-if="settingsMsg" class="settings-msg" role="status" :class="settingsMsgType">{{ settingsMsg }}</div>
          <button class="save-btn" @click="handleSaveSettings" :disabled="settingsSaving || !credentials">
            <span>{{ settingsSaving ? $t('settings.saving') : $t('settings.save') }}</span>
            <span class="btn-arrow">→</span>
          </button>
        </div>
      </div>
    </transition>

    <ConfirmModal
      v-model="confirmDialog.open"
      :title="confirmDialog.title"
      :message="confirmDialog.message"
      :confirm-text="confirmDialog.confirmText"
      :cancel-text="$t('common.cancel')"
      variant="danger"
      @confirm="confirmDialog.onConfirm"
    />

    <div class="main-content">
      <!-- 上半部分：Hero 区域 -->
      <section class="hero-section">
        <div class="hero-left">
          <div class="tag-row">
            <span class="orange-tag">{{ $t('home.tagline') }}</span>
            <span class="version-text">{{ $t('home.version', { version: appVersion }) }}</span>
          </div>

          <h1 class="main-title">
            {{ $t('home.heroTitle1') }}<br>
            <span class="gradient-text">{{ $t('home.heroTitle2') }}</span>
          </h1>

          <div class="hero-desc">
            <p>
              <i18n-t keypath="home.heroDesc" tag="span">
                <template #brand><span class="highlight-bold">{{ $t('home.heroDescBrand') }}</span></template>
                <template #agentScale><span class="highlight-orange">{{ $t('home.heroDescAgentScale') }}</span></template>
                <template #optimalSolution><span class="highlight-code">{{ $t('home.heroDescOptimalSolution') }}</span></template>
              </i18n-t>
            </p>
            <p class="slogan-text">
              {{ $t('home.slogan') }}<span class="blinking-cursor">_</span>
            </p>
          </div>

          <div class="hero-status-row">
            <span class="hero-status-item" :class="statusClass(systemStatus.database)">
              <span class="status-led"></span>
              {{ storageLabel }}
            </span>
            <button v-if="systemStatus.llm_api.label === 'missing_key'" class="configure-model" @click="openSettings">
              {{ $t('home.setupModel') }} →
            </button>
            <span v-else class="hero-status-item" :class="statusClass(systemStatus.llm_api)">
              <span class="status-led"></span>
              {{ $t('home.statusLlmApi') }}
            </span>
          </div>


        </div>
        
        <div class="hero-right">
          <!-- Logo 区域 -->
          <div class="logo-container">
            <img src="../assets/logo/fateloom-hero.svg" alt="FateLoom / 织命录" class="hero-logo" />
          </div>
          
          <button class="scroll-down-btn" @click="scrollToBottom">
            ↓
          </button>
        </div>
      </section>

      <!-- 下半部分：双栏布局 -->
      <section class="dashboard-section">
        <!-- 左栏：状态与步骤 -->
        <div class="left-panel">
          <div class="panel-header">
            <span class="status-dot">■</span> {{ $t('home.systemStatus') }}
          </div>
          
          <h2 class="section-title">{{ $t('home.systemReady') }}</h2>
          <p class="section-desc">
            {{ $t('home.systemReadyDesc') }}
          </p>


          <!-- 项目模拟步骤介绍 (新增区域) -->
          <div class="steps-container">
            <div class="steps-header">
               <span class="diamond-icon">◇</span> {{ $t('home.workflowSequence') }}
            </div>
            <div class="workflow-list">
              <div class="workflow-item">
                <span class="step-num">01</span>
                <div class="step-info">
                  <div class="step-title">{{ getWorkflowText('step01Title', 'home.step01Title') }}</div>
                  <div class="step-desc">{{ getWorkflowText('step01Desc', 'home.step01Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">02</span>
                <div class="step-info">
                  <div class="step-title">{{ getWorkflowText('step02Title', 'home.step02Title') }}</div>
                  <div class="step-desc">{{ getWorkflowText('step02Desc', 'home.step02Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">03</span>
                <div class="step-info">
                  <div class="step-title">{{ getWorkflowText('step03Title', 'home.step03Title') }}</div>
                  <div class="step-desc">{{ getWorkflowText('step03Desc', 'home.step03Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">04</span>
                <div class="step-info">
                  <div class="step-title">{{ getWorkflowText('step04Title', 'home.step04Title') }}</div>
                  <div class="step-desc">{{ getWorkflowText('step04Desc', 'home.step04Desc') }}</div>
                </div>
              </div>
              <div class="workflow-item">
                <span class="step-num">05</span>
                <div class="step-info">
                  <div class="step-title">{{ getWorkflowText('step05Title', 'home.step05Title') }}</div>
                  <div class="step-desc">{{ getWorkflowText('step05Desc', 'home.step05Desc') }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 右栏：交互控制台 -->
        <div class="right-panel">
          <div class="console-box">
            <div class="console-section mode-toggle-section">
              <div class="view-switcher">
                <button
                  class="switch-btn"
                  :class="{ active: mode === 'prediction' }"
                  @click="switchMode('prediction')"
                  :disabled="loading || socialSimulation !== true"
                >
                  {{ getModeLabel('prediction') }}
                </button>
                <button
                  class="switch-btn"
                  :class="{ active: mode === 'novel' }"
                  @click="switchMode('novel')"
                  :disabled="loading"
                >
                  {{ getModeLabel('novel') }}
                </button>
                <button
                  class="switch-btn"
                  :class="{ active: mode === 'predictionHistory' }"
                  @click="switchMode('predictionHistory')"
                  :disabled="loading"
                >
                  {{ getModeLabel('predictionHistory') }}
                </button>
                <button
                  class="switch-btn"
                  :class="{ active: mode === 'novelHistory' }"
                  @click="switchMode('novelHistory')"
                  :disabled="loading"
                >
                  {{ getModeLabel('novelHistory') }}
                </button>
              </div>
              <p class="mode-hint">{{ getModeHint() }}</p>
              <details v-if="socialSimulation === false" class="simulation-note">
                <summary>{{ $t('home.simulationOptional') }}</summary>
                {{ $t('home.simulationHelp') }}
              </details>
              <button v-else-if="capabilityError" class="simulation-note" @click="loadCapabilities">
                {{ $t('home.simulationRetry') }}
              </button>
            </div>

            <template v-if="mode === 'prediction' || mode === 'novel'">
              <!-- 上传区域 -->
              <div class="console-section">
                <div class="console-header">
                  <span class="console-label">{{ uploadLabel }}</span>
                  <span class="console-meta">{{ supportedFormatsLabel }}</span>
                </div>
                
                <div 
                  class="upload-zone"
                  :class="{ 'drag-over': isDragOver, 'has-files': files.length > 0 }"
                  @dragover.prevent="handleDragOver"
                  @dragleave.prevent="handleDragLeave"
                  @drop.prevent="handleDrop"
                  @click="triggerFileInput"
                >
                  <input
                    ref="fileInput"
                    type="file"
                    multiple
                    :accept="acceptedFileTypes"
                    @change="handleFileSelect"
                    style="display: none"
                    :disabled="loading"
                  />
                  
                  <div v-if="files.length === 0" class="upload-placeholder">
                    <div class="upload-icon">↑</div>
                    <div class="upload-title">{{ $t('home.dragToUpload') }}</div>
                    <div class="upload-hint">{{ $t('home.orBrowse') }}</div>
                  </div>
                  
                  <div v-else class="file-list">
                    <div class="upload-summary">
                      <span>{{ $t('home.selectedFilesSummary', { count: files.length, size: formatFileSize(totalFileSize) }) }}</span>
                      <button class="clear-files-btn" @click.stop="clearFiles">
                        {{ $t('home.clearFiles') }}
                      </button>
                    </div>
                    <div v-for="(file, index) in files" :key="index" class="file-item">
                      <span class="file-icon">📄</span>
                      <span class="file-name">{{ file.name }}</span>
                      <button @click.stop="removeFile(index)" class="remove-btn">×</button>
                    </div>
                  </div>
                </div>
                <div v-if="uploadFeedback" class="upload-feedback" :class="uploadFeedbackType">{{ uploadFeedback }}</div>
              </div>

              <!-- 分割线 -->
              <div class="console-divider">
                <span>{{ $t('home.inputParams') }}</span>
              </div>

              <!-- 输入区域 -->
              <div class="console-section">
                <template v-if="mode === 'novel'">
                  <div class="novel-form-grid">
                    <div class="novel-field-group">
                      <label class="novel-field-label">{{ getNovelText('novelNameLabel', '小说项目名') }}</label>
                      <input
                        v-model="novelFormData.name"
                        type="text"
                        class="novel-text-input"
                        :placeholder="getNovelText('novelNamePlaceholder', '例如：镜海回声')"
                        :disabled="loading"
                      />
                    </div>
                    <div class="novel-field-group">
                      <label class="novel-field-label">{{ getNovelText('genreLabel', '题材') }}</label>
                      <input
                        v-model="novelFormData.genre"
                        type="text"
                        class="novel-text-input"
                        :placeholder="getNovelText('genrePlaceholder', '例如：悬疑 / 科幻 / 历史奇幻')"
                        :disabled="loading"
                      />
                    </div>
                    <div class="novel-field-group">
                      <label class="novel-field-label">{{ getNovelText('hookLabel', '故事钩子') }}</label>
                      <input
                        v-model="novelFormData.hook"
                        type="text"
                        class="novel-text-input"
                        :placeholder="getNovelText('hookPlaceholder', '一句话写出最抓人的设定冲突')"
                        :disabled="loading"
                      />
                    </div>
                    <div class="novel-field-group">
                      <label class="novel-field-label">{{ getNovelText('themeLabel', '主题') }}</label>
                      <input
                        v-model="novelFormData.theme"
                        type="text"
                        class="novel-text-input"
                        :placeholder="getNovelText('themePlaceholder', '例如：记忆、命运、代价')"
                        :disabled="loading"
                      />
                    </div>
                  </div>
                </template>

                <div class="console-header">
                  <span class="console-label">{{ promptLabel }}</span>
                </div>
                <div class="input-wrapper">
                  <textarea
                    v-model="formData.simulationRequirement"
                    class="code-input"
                    :placeholder="promptPlaceholder"
                    rows="6"
                    :disabled="loading"
                  ></textarea>
                  <div class="model-badge">{{ $t('home.engineBadge') }}</div>
                </div>
              </div>

              <!-- 启动按钮 -->
              <div class="console-section btn-section">
                <button 
                  class="start-engine-btn"
                  @click="handleSubmit"
                  :disabled="!canSubmit || loading"
                >
                  <span v-if="!loading">{{ submitButtonText }}</span>
                  <span v-else>{{ $t('home.initializing') }}</span>
                  <span class="btn-arrow">→</span>
                </button>
                <div v-if="error" class="submit-error">{{ error }}</div>
              </div>
            </template>

            <div v-else-if="mode === 'novelHistory'" class="console-section history-console">
              <div class="history-console-header">
                <div>
                  <div class="history-console-title">{{ getNovelText('historyProjects', '历史小说项目') }}</div>
                  <p class="history-console-desc">{{ getNovelText('historyProjectsDesc', '从已经创建的小说项目继续生成下一章，或打开 checkpoint 回滚与对比。') }}</p>
                </div>
                <button class="history-refresh-btn" @click="loadNovelHistory(true)" :disabled="novelHistoryLoading">
                  {{ novelHistoryLoading ? '...' : getNovelText('reloadHistory', '刷新') }}
                </button>
              </div>

              <label class="library-search">
                <input type="search" v-model="bookSearch" :aria-label="t('novel.recovery.search')" :placeholder="t('novel.recovery.search')" @input="searchLibrary" @keyup.enter="loadNovelHistory(true)" />
                <small>{{ t('novel.recovery.lastEdited') }} · {{ bookTotal }}</small>
              </label>
              <p v-if="unreadable" class="library-warning" role="status">{{ t('novel.recovery.damaged', {n:unreadable}) }}</p>
              <div v-if="novelHistoryError" class="history-error">{{ novelHistoryError }}</div>
              <div v-else-if="novelHistoryLoading && !novelHistoryProjects.length" class="history-loading">
                <span class="loading-dot"></span>
                {{ $t('common.loading') }}
              </div>
              <div v-else-if="!novelHistoryProjects.length" class="history-empty">
                <div class="history-empty-icon">◇</div>
                <div>{{ bookSearch ? t('novel.recovery.noMatch') : getNovelText('noHistoryProjects', '暂无历史小说项目') }}</div>
              </div>
              <div v-else class="novel-history-list">
                <div
                  v-for="project in novelHistoryProjects"
                  :key="project.project_id"
                  class="novel-history-card"
                >
                  <div class="novel-history-main">
                    <div class="novel-history-title-row">
                      <h3 class="novel-history-title">{{ project.name || project.title || project.project_id }}</h3>
                      <span class="novel-history-status">{{ project.status || $t('common.unknown') }}</span>
                    </div>
                    <div class="novel-history-meta">
                      <span>{{ project.genre || '-' }}</span>
                      <span>{{ getNovelText('chaptersCount', '章节数') }}: {{ getProjectChapterCount(project) }}</span>
                      <span>{{ getNovelText('updatedAt', '更新') }}: {{ formatHistoryDate(project.updated_at || project.created_at) }}</span>
                    </div>
                    <p v-if="project.core_hook || project.hook || project.theme" class="novel-history-desc">
                      {{ project.core_hook || project.hook || project.theme }}
                    </p>
                  </div>
                  <div class="novel-history-actions">
                    <button class="history-primary-btn" @click="continueNovelProject(project)">
                      {{ getNovelText('continueWriting', '继续创作') }}
                    </button>
                    <button class="history-secondary-btn" @click="openNovelCheckpoints(project)">
                      {{ getNovelText('openCheckpointOverview', 'Checkpoint 总览') }}
                    </button>
                    <button
                      class="history-danger-btn"
                      @click="deleteNovelHistoryProject(project)"
                      :disabled="deletingNovelProjectId === project.project_id"
                    >
                      {{ deletingNovelProjectId === project.project_id ? '...' : getNovelText('deleteHistoryProject', '删除项目') }}
                    </button>
                  </div>
                </div>
                <button v-if="libraryMore" class="history-refresh-btn" :disabled="novelHistoryLoading" @click="loadNovelHistory(true, true)">{{ t('novel.recovery.more') }}</button>
              </div>
            </div>

            <div v-else class="console-section prediction-history-console">
              <HistoryDatabase />
            </div>
          </div>
        </div>
      </section>

    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import HistoryDatabase from '../components/HistoryDatabase.vue'
import LanguageSwitcher from '../components/LanguageSwitcher.vue'
import ConfirmModal from '../components/ConfirmModal.vue'
import { getSettings, saveSettings, fetchModels, copyCredential, cleanupCredential } from '../api/settings'
import { getCapabilities, getSystemStatus } from '../api/system'
import { deleteNovelProject, listNovelProjects } from '../api/novel'

import { version as frontendVersion } from '../../package.json'

const appVersion = import.meta.env.VITE_FATELOOM_VERSION || frontendVersion
const router = useRouter()
const { t, te } = useI18n()

// Settings drawer state
const settingsOpen = ref(false)
const settingsSaving = ref(false)
const settingsMsg = ref('')
const settingsMsgType = ref('success')
const defaultSettingsForm = () => ({
  llm_api_key: '',
  llm_base_url: '',
  llm_model_name: '',
  llm_timeout_seconds: 1800,
  llm_max_tokens: 24000,
  timeline_database_host: '',
  timeline_database_port: '',
  local_graph_dir: '',
  local_graph_max_llm_chunks: 5000,
  local_graph_extract_batch_chars: 24000,
  default_chunk_size: 1600,
  default_chunk_overlap: 240,
  oasis_default_max_rounds: 200,
  llm_boost_api_key: '',
  llm_boost_base_url: '',
  llm_boost_model_name: '',
  report_agent_max_tool_calls: 12,
  report_agent_min_tool_calls: 6,
  report_agent_max_reflection_rounds: 8,
  report_agent_max_chat_tool_calls: 5,
  report_agent_temperature: 0.35,
  novel_chapter_agent_temperature: 0.6,
  novel_chapter_max_tool_calls: 12,
  novel_chapter_draft_max_tokens: 24000,
  novel_character_generator_temperature: 0.72,
  simulation_config_max_context_length: 200000,
  simulation_config_agents_per_batch: 5,
})

const currentSettings = ref({
  ...defaultSettingsForm(),
  has_llm_key: false,
  has_llm_boost_key: false,
})
const systemStatus = ref({
  database: { connected: false, label: 'checking' },
  llm_api: { connected: false, label: 'checking' },
})
const storageLabel = computed(() => {
  const engine = systemStatus.value.database.label
  if (engine === 'sqlite') return 'SQLite'
  if (engine === 'postgres') return 'PostgreSQL'
  return t(engine === 'disabled' ? 'home.localFiles' : 'home.statusDatabase')
})
const form = ref(defaultSettingsForm())
const credentials = computed(() => currentSettings.value.credentials)
const credentialSlots = computed(() => [
  { key: 'llm_api_key', label: 'settings.credentialMain' },
  { key: 'llm_boost_api_key', label: 'settings.credentialBoost' },
].map(slot => ({ ...slot, ...credentials.value?.[slot.key] })))

const keyPlaceholder = (key, fallback) => {
  const status = credentials.value?.[key]
  return status?.read_only ? t(`settings.credentialSources.${status.source}`) : t(fallback)
}

// Models fetch state
const modelsList = ref([])
const modelsSearch = ref('')
const modelsFetching = ref(false)
const modelsFetchError = ref('')
const uploadFeedback = ref('')
const uploadFeedbackType = ref('info')
const MAX_UPLOAD_BYTES = 50 * 1024 * 1024
const filteredModels = computed(() =>
  modelsSearch.value
    ? modelsList.value.filter(m => m.toLowerCase().includes(modelsSearch.value.toLowerCase()))
    : modelsList.value
)
const totalFileSize = computed(() => files.value.reduce((sum, file) => sum + (file?.size || 0), 0))

const statusClass = (status) => {
  if (!status || status.label === 'checking') return 'checking'
  if (status.label === 'disabled') return 'local'
  return status.connected ? 'connected' : 'disconnected'
}

const loadSystemStatus = async () => {
  try {
    const res = await getSystemStatus()
    systemStatus.value = {
      database: res?.data?.database || { connected: false, label: 'unknown' },
      llm_api: res?.data?.llm_api || { connected: false, label: 'unknown' },
    }
  } catch {
    systemStatus.value = {
      database: { connected: false, label: 'unreachable' },
      llm_api: { connected: false, label: 'unreachable' },
    }
  }
}

const socialSimulation = ref(null)
const capabilityError = ref(false)
const loadCapabilities = async () => {
  capabilityError.value = false
  try {
    const res = await getCapabilities()
    const available = res?.data?.social_simulation
    if (typeof available !== 'boolean') throw new Error('Missing runtime capability')
    socialSimulation.value = available
  } catch {
    capabilityError.value = true
  }
}

onMounted(() => {
  loadCapabilities()
  loadSystemStatus()
})

const refreshSettings = async (resetForm = false) => {
  const { data } = await getSettings()
  currentSettings.value = data
  if (resetForm) {
    const next = defaultSettingsForm()
    for (const key of Object.keys(next)) {
      if (!key.endsWith('_api_key') && key in data) next[key] = data[key]
    }
    form.value = next
  }
}

const openSettings = async () => {
  settingsOpen.value = true
  settingsMsg.value = ''
  modelsList.value = []
  modelsSearch.value = ''
  modelsFetchError.value = ''
  form.value = defaultSettingsForm()
  currentSettings.value = {}
  try {
    await refreshSettings(true)
  } catch {
    settingsMsg.value = t('settings.loadError')
    settingsMsgType.value = 'error'
  }
}

const handleFetchModels = async () => {
  modelsFetching.value = true
  modelsFetchError.value = ''
  modelsList.value = []
  try {
    const res = await fetchModels({
      api_key: form.value.llm_api_key,
      base_url: form.value.llm_base_url,
    })
    modelsList.value = res.data.models
  } catch (e) {
    modelsFetchError.value = t('settings.fetchModelsError') + ': ' + (e.message || '')
  } finally {
    modelsFetching.value = false
  }
}

const closeSettings = () => {
  form.value.llm_api_key = ''
  form.value.llm_boost_api_key = ''
  settingsOpen.value = false
}

const changeCredential = async (key, cleanup) => {
  if (settingsSaving.value || form.value[key]) return
  settingsSaving.value = true
  settingsMsg.value = ''
  try {
    const result = await (cleanup ? cleanupCredential(key) : copyCredential(key))
    currentSettings.value.credentials = result.data
    settingsMsg.value = t(cleanup ? 'settings.credentialCleaned' : 'settings.credentialCopied')
    settingsMsgType.value = 'success'
  } catch (error) {
    settingsMsg.value = error.message || t('settings.saveError')
    settingsMsgType.value = 'error'
    await refreshSettings().catch(() => { currentSettings.value = {} })
  } finally {
    settingsSaving.value = false
  }
}

const confirmCleanup = (slot) => {
  confirmDialog.value = {
    open: true,
    title: t('settings.cleanupCredential'),
    message: t('settings.confirmCredentialCleanup', { model: t(slot.label) }),
    confirmText: t('settings.cleanupCredential'),
    onConfirm: () => changeCredential(slot.key, true),
  }
}

const handleSaveSettings = async () => {
  settingsSaving.value = true
  settingsMsg.value = ''
  try {
    await saveSettings(form.value)
    form.value.llm_api_key = ''
    form.value.llm_boost_api_key = ''
    settingsMsg.value = t('settings.saveSuccess')
    settingsMsgType.value = 'success'
    await refreshSettings(true)
    loadSystemStatus()
  } catch (e) {
    settingsMsg.value = e?.message || t('settings.saveError')
    settingsMsgType.value = 'error'
    form.value.llm_api_key = ''
    form.value.llm_boost_api_key = ''
    await refreshSettings().catch(() => { currentSettings.value = {} })
  } finally {
    settingsSaving.value = false
  }
}

const mode = ref('novel')
const novelHistoryProjects = ref([])
const novelHistoryLoading = ref(false)
const novelHistoryError = ref('')
const novelHistoryLoaded = ref(false)
const deletingNovelProjectId = ref('')
const confirmDialog = ref({
  open: false,
  title: '',
  message: '',
  confirmText: '',
  onConfirm: () => {}
})

// 表单数据
const formData = ref({
  simulationRequirement: ''
})

const novelFormData = ref({
  name: '',
  genre: '',
  hook: '',
  theme: ''
})

// 文件列表
const files = ref([])

// 状态
const loading = ref(false)
const error = ref('')
const isDragOver = ref(false)

// 文件输入引用
const fileInput = ref(null)

// 计算属性:是否可以提交
const canSubmit = computed(() => {
  if (mode.value === 'history') return false

  if (mode.value === 'novel') {
    return novelFormData.value.name.trim() !== '' && files.value.length > 0
  }

  return mode.value === 'prediction' && socialSimulation.value === true &&
    formData.value.simulationRequirement.trim() !== '' && files.value.length > 0
})

const acceptedFileTypes = computed(() => {
  return '.pdf,.md,.markdown,.txt'
})

const uploadLabel = computed(() => {
  return mode.value === 'novel'
    ? getNovelText('uploadMaterials', '上传小说材料')
    : t('home.realitySeed')
})

const supportedFormatsLabel = computed(() => {
  return mode.value === 'novel'
    ? getNovelText('supportedFormats', '支持格式：PDF / MD / MARKDOWN / TXT')
    : t('home.supportedFormats')
})

const promptLabel = computed(() => {
  return mode.value === 'novel'
    ? getNovelText('settingLabel', '小说设定')
    : t('home.simulationPrompt')
})

const promptPlaceholder = computed(() => {
  return mode.value === 'novel'
    ? getNovelText('settingPlaceholder', '输入故事背景、世界规则、人物关系、章节目标或你希望 AI 延展的设定。')
    : t('home.promptPlaceholder')
})

const submitButtonText = computed(() => {
  return mode.value === 'novel'
    ? getNovelText('createNovelProject', '创建小说项目')
    : t('home.startEngine')
})

const getModeLabel = (currentMode) => {
  if (currentMode === 'prediction') {
    return te('home.modePrediction') ? t('home.modePrediction') : 'PREDICTION'
  }

  if (currentMode === 'predictionHistory') {
    return te('home.modePredictionHistory') ? t('home.modePredictionHistory') : 'PREDICTION HISTORY'
  }

  if (currentMode === 'novelHistory') {
    return te('novel.home.modeNovelHistory') ? t('novel.home.modeNovelHistory') : 'NOVEL HISTORY'
  }

  return te('novel.home.modeNovel') ? t('novel.home.modeNovel') : 'NOVEL'
}

const getModeHint = () => {
  if (mode.value === 'novel') {
    return getNovelText('modeHint', '上传设定材料、角色参考与灵感片段，创建或继续小说项目。')
  }

  if (mode.value === 'predictionHistory') {
    return te('home.modePredictionHistoryHint')
      ? t('home.modePredictionHistoryHint')
      : '查看最近生成过的预测模拟项目。'
  }

  if (mode.value === 'novelHistory') {
    return getNovelText('novelHistoryModeHint', '继续已有小说项目，或回看 checkpoint 与历史变更。')
  }

  return te('home.modePredictionHint')
    ? t('home.modePredictionHint')
    : '上传现实材料与需求描述，快速创建预测项目。'
}

const getNovelText = (key, fallback) => {
  const fullKey = `novel.home.${key}`
  return te(fullKey) ? t(fullKey) : fallback
}

const getWorkflowText = (novelKey, homeKey) => {
  if (mode.value === 'novel') {
    return getNovelText(novelKey, t(homeKey))
  }

  return t(homeKey)
}

const switchMode = (nextMode) => {
  mode.value = nextMode
  error.value = ''
  uploadFeedback.value = ''
  if (nextMode === 'novelHistory') {
    loadNovelHistory()
  }
}

const bookSearch = ref('')
const libraryMore = ref(false)
const bookTotal = ref(0)
const unreadable = ref(0)
let searchTimer
let queryVersion = 0
function searchLibrary() {
  queryVersion++
  libraryMore.value = false
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => loadNovelHistory(true), 230)
}
onUnmounted(() => { clearTimeout(searchTimer); queryVersion++ })
const loadNovelHistory = async (force = false, more = false) => {
  clearTimeout(searchTimer)
  if (novelHistoryLoaded.value && !force) return
  const version = ++queryVersion
  novelHistoryLoading.value = true
  novelHistoryError.value = ''
  try {
    const offset = more ? novelHistoryProjects.value.length : 0
    const res = await listNovelProjects({limit: 20, offset, q:bookSearch.value.trim(), summary:1})
    if (version !== queryVersion) return
    const pages = more ? [...novelHistoryProjects.value, ...res.data] : res.data
    novelHistoryProjects.value = [...new Map(pages.map(p => [p.project_id, p])).values()]
    bookTotal.value = res.total ?? pages.length
    unreadable.value = res.unreadable || 0
    libraryMore.value = !!res.has_more
    novelHistoryLoaded.value = true
  } catch (err) {
    if (version === queryVersion) novelHistoryError.value = err?.message || t('common.error')
  } finally {
    if (version === queryVersion) novelHistoryLoading.value = false
  }
}

const getProjectChapterCount = (project) => {
  if (Array.isArray(project?.chapters)) return project.chapters.length
  if (typeof project?.chapters_count === 'number') return project.chapters_count
  return 0
}

const formatHistoryDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleDateString([], { month: '2-digit', day: '2-digit' }) + ' ' + date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

const hasNarrativeConfig = (project) => {
  return !!(project?.narrative_config && Object.keys(project.narrative_config).length)
}

const getFileKey = (file) => `${file?.name || ''}::${file?.size || 0}::${file?.lastModified || 0}`

const formatFileSize = (bytes) => {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let size = bytes
  let unitIndex = 0
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024
    unitIndex += 1
  }
  return `${size >= 10 || unitIndex === 0 ? Math.round(size) : size.toFixed(1)} ${units[unitIndex]}`
}

const setUploadFeedback = (message, type = 'info') => {
  uploadFeedback.value = message
  uploadFeedbackType.value = type
}

const continueNovelProject = (project) => {
  if (!project?.project_id) return
  router.push({
    name: (project.can_continue ?? hasNarrativeConfig(project)) ? 'NovelChapter' : 'NovelProcess',
    params: { projectId: project.project_id }
  })
}

const openNovelCheckpoints = (project) => {
  if (!project?.project_id) return
  router.push({
    name: 'NovelCheckpoints',
    params: { projectId: project.project_id }
  })
}

const deleteNovelHistoryProject = async (project) => {
  if (!project?.project_id || deletingNovelProjectId.value) return

  const projectName = project.name || project.title || project.project_id
  confirmDialog.value = {
    open: true,
    title: getNovelText('deleteHistoryProject', '删除项目'),
    message: getNovelText('deleteHistoryConfirm', `确认删除历史项目「${projectName}」？此操作不可恢复。`).replace('{name}', projectName),
    confirmText: getNovelText('deleteHistoryProject', '删除项目'),
    onConfirm: () => doDeleteNovelHistoryProject(project),
  }
}

const doDeleteNovelHistoryProject = async (project) => {
  deletingNovelProjectId.value = project.project_id
  novelHistoryError.value = ''
  try {
    await deleteNovelProject(project.project_id)
    await loadNovelHistory(true)
  } catch (err) {
    novelHistoryError.value = err?.message || getNovelText('deleteHistoryFailed', '删除历史项目失败')
  } finally {
    deletingNovelProjectId.value = ''
  }
}

// 触发文件选择
const triggerFileInput = () => {
  if (!loading.value) {
    fileInput.value?.click()
  }
}

// 处理文件选择
const handleFileSelect = (event) => {
  const selectedFiles = Array.from(event.target.files)
  addFiles(selectedFiles)
  event.target.value = ''
}

// 处理拖拽相关
const handleDragOver = (e) => {
  if (!loading.value) {
    isDragOver.value = true
  }
}

const handleDragLeave = (e) => {
  isDragOver.value = false
}

const handleDrop = (e) => {
  isDragOver.value = false
  if (loading.value) return
  
  const droppedFiles = Array.from(e.dataTransfer.files)
  addFiles(droppedFiles)
}

// 添加文件
const addFiles = (newFiles) => {
  if (!newFiles?.length) return

  const allowedExtensions = new Set(['pdf', 'md', 'markdown', 'txt'])
  const currentKeys = new Set(files.value.map(getFileKey))
  const uniqueNewFiles = []
  let skippedType = 0
  let skippedLarge = 0
  let skippedDuplicate = 0
  let runningSize = totalFileSize.value

  for (const file of newFiles) {
    if (!file?.name) continue

    const ext = file.name.includes('.') ? file.name.split('.').pop().toLowerCase() : ''
    if (!allowedExtensions.has(ext)) {
      skippedType += 1
      continue
    }

    if (file.size > MAX_UPLOAD_BYTES || runningSize + file.size > MAX_UPLOAD_BYTES) {
      skippedLarge += 1
      continue
    }

    const key = getFileKey(file)
    if (currentKeys.has(key) || uniqueNewFiles.some(item => getFileKey(item) === key)) {
      skippedDuplicate += 1
      continue
    }

    uniqueNewFiles.push(file)
    currentKeys.add(key)
    runningSize += file.size
  }

  if (uniqueNewFiles.length) {
    files.value.push(...uniqueNewFiles)
  }

  if (uniqueNewFiles.length && (skippedType || skippedLarge || skippedDuplicate)) {
    const parts = [t('home.filesAdded', { count: uniqueNewFiles.length })]
    if (skippedDuplicate) parts.push(t('home.filesDuplicateSkipped', { count: skippedDuplicate }))
    if (skippedLarge) parts.push(t('home.filesTooLargeSkipped', { count: skippedLarge }))
    if (skippedType) parts.push(t('home.filesUnsupportedSkipped', { count: skippedType }))
    setUploadFeedback(parts.join('，'), 'warning')
    return
  }

  if (uniqueNewFiles.length) {
    setUploadFeedback(t('home.filesAdded', { count: uniqueNewFiles.length }), 'success')
    return
  }

  if (skippedType || skippedLarge || skippedDuplicate) {
    const parts = []
    if (skippedDuplicate) parts.push(t('home.filesDuplicateSkipped', { count: skippedDuplicate }))
    if (skippedLarge) parts.push(t('home.filesTooLargeSkipped', { count: skippedLarge }))
    if (skippedType) parts.push(t('home.filesUnsupportedSkipped', { count: skippedType }))
    setUploadFeedback(parts.join('，'), 'warning')
  }
}

// 移除文件
const removeFile = (index) => {
  files.value.splice(index, 1)
}

const clearFiles = () => {
  if (loading.value) return
  files.value = []
  if (fileInput.value) fileInput.value.value = ''
  setUploadFeedback(t('home.filesCleared'), 'info')
}

// 滚动到底部
const scrollToBottom = () => {
  window.scrollTo({
    top: document.body.scrollHeight,
    behavior: 'smooth'
  })
}

// 开始模拟 - 立即跳转，API调用在Process页面进行
const startSimulation = () => {
  if (!canSubmit.value || loading.value) return

  loading.value = true
  error.value = ''
  uploadFeedback.value = ''

  import('../store/pendingUpload.js').then(({ setPendingUpload }) => {
    setPendingUpload(files.value, formData.value.simulationRequirement)

    return router.push({
      name: 'Process',
      params: { projectId: 'new' }
    })
  }).catch((err) => {
    error.value = err?.message || t('home.createProjectFailed')
  }).finally(() => {
    loading.value = false
  })
}

const startNovelProject = async () => {
  if (!canSubmit.value || loading.value) return

  try {
    loading.value = true
    error.value = ''
    uploadFeedback.value = ''

    const { setPendingUpload } = await import('../store/pendingUpload.js')
    setPendingUpload(files.value, formData.value.simulationRequirement, {
      mode: 'novel',
      novelFormData: {
        name: novelFormData.value.name,
        genre: novelFormData.value.genre,
        hook: novelFormData.value.hook,
        theme: novelFormData.value.theme,
      },
    })

    router.push({
      name: 'NovelProcess',
      params: { projectId: 'new' }
    })
  } catch (err) {
    error.value = err.message || '创建小说项目失败'
  } finally {
    loading.value = false
  }
}

const handleSubmit = () => {
  if (mode.value === 'novel') {
    startNovelProject()
    return
  }

  startSimulation()
}
</script>

<style scoped>
.library-search { display:flex; align-items:center; gap:10px; margin-bottom:14px; }
.library-search input { min-width:0; flex:1; padding:10px 12px; color:#202124; background:white; border:1px solid #c8ccd0; border-radius:7px; font:inherit; font-size:14px; }
.library-search small { white-space:nowrap; color:inherit; }
.library-warning { font-size:13px; line-height:1.6; padding:10px; background:#fff5df; color:#734515; }

/* 全局变量与重置 */
.home-container {
  --black: #000000;
  --white: #FFFFFF;
  --orange: #FF4500;
  --gray-light: #F5F5F5;
  --gray-text: #666666;
  --border: #E5E5E5;
  /* 
    使用 Space Grotesk 作为主要标题字体，JetBrains Mono 作为代码/标签字体
    确保已在 index.html 引入这些 Google Fonts 
  */
  --font-mono: 'JetBrains Mono', monospace;
  --font-sans: 'Space Grotesk', 'Noto Sans SC', system-ui, sans-serif;
  --font-cn: 'Noto Sans SC', system-ui, sans-serif;
}

.home-container {
  min-height: 100vh;
  background: var(--white);
  font-family: var(--font-sans);
  color: var(--black);
}

/* 顶部导航 */
.navbar {
  height: 60px;
  background: var(--black);
  color: var(--white);
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 40px;
  position: sticky;
  top: 0;
  z-index: 1000;
}

.nav-brand {
  font-family: var(--font-mono);
  font-weight: 800;
  letter-spacing: 1px;
  font-size: 1.2rem;
}

.nav-links {
  display: flex;
  align-items: center;
  gap: 16px;
}

.navbar :deep(.switcher-trigger) {
  color: #fff;
  border-color: rgba(255, 255, 255, .4);
  padding: 6px 12px;
}
.settings-btn {
  color: var(--white);
  background: transparent;
  border: 1px solid rgba(255,255,255,0.25);
  font-family: var(--font-mono);
  font-size: 0.85rem;
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 14px;
  cursor: pointer;
  transition: border-color 0.2s, color 0.2s;
  letter-spacing: 0.5px;
}

.settings-btn:hover {
  border-color: var(--orange);
  color: var(--orange);
}

.settings-icon {
  font-size: 1rem;
  line-height: 1;
}

/* Overlay — transparent, only used for click-outside-to-close */
.drawer-overlay {
  position: fixed;
  inset: 0;
  background: rgba(255, 255, 255, 0.9);
  -webkit-backdrop-filter: blur(2px);
  backdrop-filter: blur(2px);
  z-index: 2998;
}

/* Drawer */
.settings-drawer {
  position: fixed;
  top: 0;
  right: 0;
  width: 420px;
  height: 100vh;
  background: var(--white);
  z-index: 2999; /* Keep the teleported confirmation above the drawer. */
  display: flex;
  flex-direction: column;
  border-left: 1px solid #DDD;
  box-shadow: -4px 0 24px rgba(0,0,0,0.12);
}

.drawer-header {
  height: 60px;
  background: var(--black);
  color: var(--white);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  flex-shrink: 0;
}

.drawer-title {
  font-family: var(--font-mono);
  font-size: 0.95rem;
  font-weight: 700;
  letter-spacing: 1px;
  display: flex;
  align-items: center;
  gap: 10px;
}

.drawer-title-icon {
  font-size: 1.1rem;
}

.drawer-close {
  background: transparent;
  border: none;
  color: var(--white);
  font-size: 1.6rem;
  cursor: pointer;
  line-height: 1;
  opacity: 0.7;
  transition: opacity 0.2s;
  padding: 0;
}

.drawer-close:hover {
  opacity: 1;
}

.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 28px 24px;
}

.settings-section {
  margin-bottom: 32px;
  padding-bottom: 32px;
  border-bottom: 1px solid #EBEBEB;
}

.settings-section:last-of-type {
  border-bottom: none;
  margin-bottom: 0;
  padding-bottom: 0;
}

.settings-section-header {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  font-weight: 700;
  letter-spacing: 1px;
  color: var(--black);
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}

.section-badge {
  background: var(--black);
  color: var(--white);
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 700;
  padding: 2px 7px;
}

.settings-section-desc {
  font-size: 0.8rem;
  color: #888;
  margin-bottom: 18px;
  line-height: 1.5;
}

.settings-field {
  margin-bottom: 16px;
}

.settings-field:last-child {
  margin-bottom: 0;
}

.settings-label {
  display: block;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: #555;
  letter-spacing: 0.05em;
  margin-bottom: 6px;
}

.key-storage {
  padding: 14px;
  margin-bottom: 20px;
  background: #f7f8f9;
  border: 1px solid #e5e7eb;
  color: #43484f;
  font-size: 13px;
  line-height: 1.55;
}
.key-storage h4, .key-storage p { margin: 0 0 6px; }
.key-source { border-top: 1px solid #e5e7eb; margin-top: 10px; padding-top: 9px; }
.key-source strong { margin-right: 10px; color: #212529; }
.key-source p { margin-top: 5px; }
.key-warning { color: #914800; }
.key-source .fetch-btn { white-space: normal; line-height: 1.4; }
.settings-input:disabled { background: #f4f4f4; color: #666; cursor: not-allowed; }

.settings-current {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-family: var(--font-mono);
  font-size: 0.78rem;
}

.current-tag {
  background: #F0F0F0;
  color: #555;
  padding: 1px 6px;
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.5px;
}

.current-tag.warn {
  background: var(--orange);
  color: var(--white);
}

.current-val {
  color: #888;
  letter-spacing: 0.05em;
}

.settings-current.not-set .current-val {
  color: #BBB;
}

.settings-input {
  width: 100%;
  border: 1px solid #DDD;
  background: #FAFAFA;
  padding: 12px 14px;
  font-family: var(--font-mono);
  font-size: 0.88rem;
  color: var(--black);
  outline: none;
  transition: border-color 0.2s ease, background 0.2s ease;
  box-sizing: border-box;
}

.settings-input:focus {
  border-color: var(--orange);
  background: var(--white);
}

.settings-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.settings-label-row .settings-label {
  margin-bottom: 0;
}

.settings-section-divider {
  height: 1px;
  background: #EEE;
  margin: 20px 0;
}

.settings-subsection-title {
  font-family: var(--font-mono);
  font-size: 0.74rem;
  font-weight: 800;
  color: var(--black);
  letter-spacing: 0.08em;
  text-transform: uppercase;
  margin: 18px 0 12px;
}

.settings-grid {
  display: grid;
  gap: 12px;
}

.settings-grid.two {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.settings-grid .settings-field {
  margin-bottom: 0;
}

.settings-help {
  margin-top: 5px;
  font-family: var(--font-mono);
  font-size: 0.68rem;
  color: #999;
  line-height: 1.35;
}

@media (max-width: 720px) {
  .settings-grid.two {
    grid-template-columns: 1fr;
  }
}

.fetch-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  background: var(--black);
  color: var(--white);
  border: none;
  padding: 5px 12px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.5px;
  cursor: pointer;
  transition: background 0.2s;
}

.fetch-btn:hover:not(:disabled) {
  background: var(--orange);
}

.fetch-btn:disabled {
  background: #AAA;
  cursor: not-allowed;
}

.fetch-icon {
  font-size: 0.9rem;
}

.models-panel {
  margin-top: 10px;
  border: 1px solid #DDD;
}

.models-search-row {
  display: flex;
  align-items: center;
  border-bottom: 1px solid #EEE;
  padding: 0 10px;
  background: #FAFAFA;
}

.models-search-icon {
  color: #AAA;
  font-size: 1.1rem;
  margin-right: 6px;
}

.models-search-input {
  flex: 1;
  border: none;
  background: transparent;
  padding: 9px 0;
  font-family: var(--font-mono);
  font-size: 0.82rem;
  outline: none;
  color: var(--black);
}

.models-count {
  font-family: var(--font-mono);
  font-size: 0.68rem;
  color: #999;
  padding: 5px 12px;
  border-bottom: 1px solid #EEE;
  background: #F8F8F8;
}

.models-list {
  max-height: 220px;
  overflow-y: auto;
}

.model-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 9px 12px;
  cursor: pointer;
  border-bottom: 1px solid #F2F2F2;
  transition: background 0.15s;
}

.model-item:last-child {
  border-bottom: none;
}

.model-item:hover {
  background: #F5F5F5;
}

.model-item.selected {
  background: var(--black);
}

.model-item.selected .model-name {
  color: var(--white);
}

.model-name {
  font-family: var(--font-mono);
  font-size: 0.82rem;
  color: var(--black);
}

.model-check {
  color: var(--orange);
  font-size: 0.9rem;
  font-weight: 700;
}

.model-item.selected .model-check {
  color: var(--white);
}

.models-error {
  margin-top: 8px;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: #C0392B;
  background: #FFF5F5;
  border-left: 3px solid var(--orange);
  padding: 7px 10px;
}

.leave-empty-hint {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: #BBB;
  margin-top: 20px;
  letter-spacing: 0.03em;
}

.drawer-footer {
  padding: 20px 24px;
  border-top: 1px solid #EBEBEB;
  flex-shrink: 0;
}

.settings-msg {
  font-family: var(--font-mono);
  font-size: 0.78rem;
  margin-bottom: 12px;
  padding: 8px 12px;
}

.settings-msg.success {
  background: #F0FFF0;
  color: #2D7D2D;
  border-left: 3px solid #2D7D2D;
}

.settings-msg.error {
  background: #FFF5F5;
  color: #C0392B;
  border-left: 3px solid var(--orange);
}

.save-btn {
  width: 100%;
  background: var(--black);
  color: var(--white);
  border: none;
  padding: 16px 20px;
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 0.95rem;
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
  transition: background 0.2s ease;
  letter-spacing: 1px;
}

.save-btn:hover:not(:disabled) {
  background: var(--orange);
}

.save-btn:disabled {
  background: #CCC;
  cursor: not-allowed;
}

.save-btn .btn-arrow {
  font-size: 1.1rem;
}

/* Drawer transition */
.slide-drawer-enter-active,
.slide-drawer-leave-active {
  transition: transform 0.28s cubic-bezier(0.4, 0, 0.2, 1);
}

.slide-drawer-enter-from,
.slide-drawer-leave-to {
  transform: translateX(100%);
}

/* Overlay transition */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.25s ease;
}

.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

/* 主要内容区 */
.main-content {
  max-width: 1400px;
  margin: 0 auto;
  padding: 60px 40px;
}

/* Hero 区域 */
.hero-section {
  display: flex;
  justify-content: space-between;
  margin-bottom: 80px;
  position: relative;
}

.hero-left {
  flex: 1;
  padding-right: 60px;
}

.tag-row {
  display: flex;
  align-items: center;
  gap: 15px;
  margin-bottom: 25px;
  font-family: var(--font-mono);
  font-size: 0.8rem;
}

.orange-tag {
  background: var(--orange);
  color: var(--white);
  padding: 4px 10px;
  font-weight: 700;
  letter-spacing: 1px;
  font-size: 0.75rem;
}

.version-text {
  color: #999;
  font-weight: 500;
  letter-spacing: 0.5px;
}





.main-title {
  font-size: 4.5rem;
  line-height: 1.12;
  font-weight: 800;
  margin: 0 0 40px 0;
  letter-spacing: -2px;
  color: var(--black);
}

.gradient-text {
  background: linear-gradient(90deg, #000000 0%, #444444 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  display: inline-block;
  font-size: 0.45em;
  font-weight: 500;
  line-height: 1.35;
  letter-spacing: -0.5px;
}

.hero-desc {
  font-size: 1.05rem;
  line-height: 1.8;
  color: var(--gray-text);
  max-width: 640px;
  margin-bottom: 50px;
  font-weight: 400;
  text-align: justify;
}

.hero-desc p {
  margin-bottom: 1.5rem;
}

.highlight-bold {
  color: var(--black);
  font-weight: 700;
}

.highlight-orange {
  color: var(--orange);
  font-weight: 700;
  font-family: var(--font-mono);
}

.highlight-code {
  background: rgba(0, 0, 0, 0.05);
  padding: 2px 6px;
  border-radius: 2px;
  font-family: var(--font-mono);
  font-size: 0.9em;
  color: var(--black);
  font-weight: 600;
}

.slogan-text {
  font-size: 1.2rem;
  font-weight: 520;
  color: var(--black);
  letter-spacing: 1px;
  border-left: 3px solid var(--orange);
  padding-left: 15px;
  margin-top: 20px;
}

.blinking-cursor {
  color: var(--orange);
  animation: blink 1s step-end infinite;
  font-weight: 700;
}

.hero-status-row {
  display: flex;
  align-items: center;
  gap: 18px;
  margin: -26px 0 34px;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  color: #666;
}

.hero-status-item {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.status-led {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #FF3B30;
}

.configure-model {
  font: inherit;
  font-size: 0.86rem;
  font-weight: 600;
  color: #8a420d;
  background: #fff6e7;
  border: 1px solid #e9c78c;
  border-radius: 6px;
  padding: 6px 12px;
  cursor: pointer;
}
.configure-model:hover { background: #ffedce; }
.hero-status-item.local .status-led { background: #497b98; }
.hero-status-item.connected .status-led {
  background: #19C37D;
}

.hero-status-item.disconnected .status-led {
  background: #FF3B30;
}

.hero-status-item.checking .status-led {
  background: #FFB020;
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}





















.hero-right {
  flex: 0.8;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: flex-end;
}

.logo-container {
  width: 100%;
  display: flex;
  justify-content: flex-end;
  padding-right: 40px;
}



.hero-logo {
  max-width: 500px; /* FateLoom hero logo */
  width: 100%;
}

.scroll-down-btn {
  width: 40px;
  height: 40px;
  border: 1px solid var(--border);
  background: transparent;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  color: var(--orange);
  font-size: 1.2rem;
  transition: all 0.2s;
}

.scroll-down-btn:hover {
  border-color: var(--orange);
}

/* Dashboard 双栏布局 */
.dashboard-section {
  display: flex;
  gap: 60px;
  border-top: 1px solid var(--border);
  padding-top: 60px;
  align-items: flex-start;
}

.dashboard-section .left-panel,
.dashboard-section .right-panel {
  display: flex;
  flex-direction: column;
}

/* 左侧面板 */
.left-panel {
  flex: 0.8;
}

.panel-header {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: #999;
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 20px;
}

.status-dot {
  color: var(--orange);
  font-size: 0.8rem;
}

.section-title {
  font-size: 2rem;
  font-weight: 520;
  margin: 0 0 15px 0;
}

.section-desc {
  color: var(--gray-text);
  margin-bottom: 25px;
  line-height: 1.6;
}

.metrics-row {
  display: flex;
  gap: 20px;
  margin-bottom: 15px;
}

.metric-card {
  border: 1px solid var(--border);
  padding: 20px 30px;
  min-width: 150px;
}

.metric-value {
  font-family: var(--font-mono);
  font-size: 1.8rem;
  font-weight: 520;
  margin-bottom: 5px;
}

.metric-label {
  font-size: 0.85rem;
  color: #999;
}

/* 项目模拟步骤介绍 */
.steps-container {
  border: 1px solid var(--border);
  padding: 30px;
  position: relative;
}

.steps-header {
  font-family: var(--font-mono);
  font-size: 0.8rem;
  color: #999;
  margin-bottom: 25px;
  display: flex;
  align-items: center;
  gap: 8px;
}

.diamond-icon {
  font-size: 1.2rem;
  line-height: 1;
}

.workflow-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.workflow-item {
  display: flex;
  align-items: flex-start;
  gap: 20px;
}

.workflow-item:last-child {
  border-bottom: 0;
}

.step-num {
  font-family: var(--font-mono);
  font-weight: 700;
  color: var(--black);
  opacity: 0.3;
}

.step-info {
  flex: 1;
}

.step-title {
  font-weight: 520;
  font-size: 1rem;
  margin-bottom: 4px;
}

.step-desc {
  font-size: 0.85rem;
  color: var(--gray-text);
}

/* 右侧交互控制台 */
.right-panel {
  flex: 1.2;
}

.console-box {
  border: 1px solid #CCC; /* 外部实线 */
  padding: 8px; /* 内边距形成双重边框感 */
}

.console-section {
  padding: 20px;
}

.console-section.btn-section {
  padding-top: 0;
}

.mode-toggle-section {
  padding-bottom: 8px;
}

.mode-hint {
  margin: 10px 2px 0;
  font-size: 0.78rem;
  line-height: 1.5;
  color: #777;
  font-family: var(--font-mono);
}

.simulation-note {
  background: transparent;
  border: 0;
  display: block;
  color: #53504b;
  padding: 0;
  margin: 8px 2px 0;
  font-size: 0.8rem;
  line-height: 1.65;
  overflow-wrap: anywhere;
  text-align: left;
}
.simulation-note summary, button.simulation-note {
  color: #834412;
  cursor: pointer;
}
.simulation-note summary:focus-visible, button.simulation-note:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}

.view-switcher {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  background: #F0EFEB;
  padding: 4px;
  border-radius: 999px;
  gap: 4px;
}

.switch-btn {
  border: none;
  background: transparent;
  min-height: 40px;
  padding: 6px;
  font-size: 12px;
  font-weight: 800;
  color: #666;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.2s;
}

@media (max-width: 600px) {
  .view-switcher { grid-template-columns: repeat(2, minmax(0, 1fr)); border-radius: 20px; }
  .switch-btn { min-height: 44px; }
}

.switch-btn.active {
  background: #111;
  color: #000;
  color: #FFF;
  box-shadow: 0 10px 22px rgba(0,0,0,0.14);
}

.switch-btn:disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.console-header {
  display: flex;
  justify-content: space-between;
  margin-bottom: 15px;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: #666;
}

.novel-form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}

.novel-field-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.novel-field-label {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: #666;
  letter-spacing: 0.06em;
}

.novel-text-input {
  width: 100%;
  border: 1px solid rgba(0, 0, 0, 0.1);
  background: rgba(255, 255, 255, 0.72);
  padding: 14px 16px;
  font-family: var(--font-mono);
  font-size: 0.88rem;
  color: var(--black);
  outline: none;
  transition: border-color 0.2s ease, background 0.2s ease;
}

.novel-text-input:focus {
  border-color: var(--orange);
  background: var(--white);
}

.novel-text-input:disabled {
  cursor: not-allowed;
  opacity: 0.7;
}

.upload-feedback {
  margin-top: 8px;
  font-family: var(--font-mono);
  font-size: 0.75rem;
  padding: 8px 10px;
  border-left: 3px solid #DDD;
  background: #FAFAFA;
  color: #666;
}

.upload-feedback.success {
  background: #F0FFF0;
  color: #2D7D2D;
  border-left-color: #2D7D2D;
}

.upload-feedback.warning {
  background: #FFF8F0;
  color: #B45309;
  border-left-color: #FFB347;
}

.upload-feedback.info {
  background: #F5F7FA;
  color: #526071;
  border-left-color: #6B7280;
}

.history-console {
  padding-top: 16px;
}

.history-console-header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  border-bottom: 1px solid #EEE;
  padding-bottom: 16px;
  margin-bottom: 16px;
}

.history-console-title {
  font-family: var(--font-mono);
  font-weight: 800;
  font-size: 0.95rem;
  letter-spacing: 0.08em;
}

.history-console-desc {
  margin: 8px 0 0;
  color: #777;
  font-size: 0.82rem;
  line-height: 1.6;
}

.history-refresh-btn,
.history-primary-btn,
.history-secondary-btn,
.history-danger-btn {
  border: 1px solid #DDD;
  background: #FFF;
  color: #111;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 800;
  letter-spacing: 0.04em;
  cursor: pointer;
  transition: all 0.2s ease;
}

.history-refresh-btn {
  padding: 8px 12px;
  white-space: nowrap;
}

.history-refresh-btn:hover:not(:disabled),
.history-secondary-btn:hover {
  border-color: #111;
  background: #F7F7F7;
}

.history-refresh-btn:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.history-loading,
.history-empty,
.history-error {
  border: 1px dashed #DDD;
  background: #FAFAFA;
  padding: 28px 18px;
  color: #777;
  font-size: 0.86rem;
  text-align: center;
}

.history-error {
  border-color: #FFB4A2;
  color: #C0392B;
  background: #FFF8F6;
}

.loading-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--orange);
  margin-right: 8px;
  animation: pulse-border 1.2s infinite;
}

.history-empty-icon {
  font-size: 1.4rem;
  margin-bottom: 8px;
  color: #BBB;
}

.novel-history-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 560px;
  overflow-y: auto;
}

.novel-history-card {
  border: 1px solid #E5E5E5;
  background: #FFF;
  padding: 16px;
  display: flex;
  justify-content: space-between;
  gap: 16px;
}

.novel-history-title-row {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}

.novel-history-title {
  margin: 0;
  font-size: 1rem;
  font-weight: 800;
}

.novel-history-status {
  border: 1px solid #EEE;
  background: #F7F7F7;
  color: #666;
  padding: 2px 8px;
  font-family: var(--font-mono);
  font-size: 0.68rem;
  border-radius: 999px;
}

.novel-history-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 8px;
  color: #777;
  font-family: var(--font-mono);
  font-size: 0.72rem;
}

.novel-history-desc {
  margin: 10px 0 0;
  color: #555;
  font-size: 0.82rem;
  line-height: 1.5;
}

.novel-history-main {
  min-width: 0;
  flex: 1;
}

.novel-history-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 148px;
}

.history-primary-btn,
.history-secondary-btn,
.history-danger-btn {
  padding: 10px 12px;
}

.history-primary-btn {
  background: #111;
  border-color: #111;
  color: #FFF;
}

.history-primary-btn:hover {
  background: var(--orange);
  border-color: var(--orange);
}

.history-danger-btn {
  color: #B42318;
  border-color: #F2B8B5;
  background: #FFF8F6;
}

.history-danger-btn:hover:not(:disabled) {
  background: #B42318;
  border-color: #B42318;
  color: #FFF;
}

.history-danger-btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.upload-zone {
  border: 1px dashed #CCC;
  height: 200px;
  overflow-y: auto;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.3s;
  background: #FAFAFA;
}

.upload-zone.has-files {
  align-items: flex-start;
}

.upload-zone:hover {
  background: #F0F0F0;
  border-color: #999;
}

.upload-placeholder {
  text-align: center;
}

.upload-icon {
  width: 40px;
  height: 40px;
  border: 1px solid #DDD;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 0 auto 15px;
  color: #999;
}

.upload-title {
  font-weight: 500;
  font-size: 0.9rem;
  margin-bottom: 5px;
}

.upload-hint {
  font-family: var(--font-mono);
  font-size: 0.75rem;
  color: #999;
}

.file-list {
  width: 100%;
  padding: 15px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.upload-summary {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  font-family: var(--font-mono);
  font-size: 0.74rem;
  color: #666;
  padding-bottom: 2px;
}

.clear-files-btn {
  border: 1px solid #DDD;
  background: #FFF;
  color: #666;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  cursor: pointer;
  padding: 4px 8px;
}

.clear-files-btn:hover {
  border-color: #111;
  color: #111;
}

.file-item {
  display: flex;
  align-items: center;
  background: var(--white);
  padding: 8px 12px;
  border: 1px solid #EEE;
  font-family: var(--font-mono);
  font-size: 0.85rem;
}

.file-name {
  flex: 1;
  margin: 0 10px;
}

.remove-btn {
  background: none;
  border: none;
  cursor: pointer;
  font-size: 1.2rem;
  color: #999;
}

.submit-error {
  margin-top: 10px;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  color: #B42318;
  background: #FFF8F6;
  border-left: 3px solid #B42318;
  padding: 8px 10px;
}

.console-divider {
  display: flex;
  align-items: center;
  margin: 10px 0;
}

.console-divider::before,
.console-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: #EEE;
}

.console-divider span {
  padding: 0 15px;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  color: #BBB;
  letter-spacing: 1px;
}

.input-wrapper {
  position: relative;
  border: 1px solid #DDD;
  background: #FAFAFA;
}

.code-input {
  width: 100%;
  border: none;
  background: transparent;
  padding: 20px;
  font-family: var(--font-mono);
  font-size: 0.9rem;
  line-height: 1.6;
  resize: vertical;
  outline: none;
  min-height: 150px;
}

.model-badge {
  position: absolute;
  bottom: 10px;
  right: 15px;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  color: #AAA;
}

.start-engine-btn {
  width: 100%;
  background: var(--black);
  color: var(--white);
  border: none;
  padding: 20px;
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 1.1rem;
  display: flex;
  justify-content: space-between;
  align-items: center;
  cursor: pointer;
  transition: all 0.3s ease;
  letter-spacing: 1px;
  position: relative;
  overflow: hidden;
}

/* 可点击状态（非禁用） */
.start-engine-btn:not(:disabled) {
  background: var(--black);
  border: 1px solid var(--black);
  animation: pulse-border 2s infinite;
}

.start-engine-btn:hover:not(:disabled) {
  background: var(--orange);
  border-color: var(--orange);
  transform: translateY(-2px);
}

.start-engine-btn:active:not(:disabled) {
  transform: translateY(0);
}

.start-engine-btn:disabled {
  background: #E5E5E5;
  color: #999;
  cursor: not-allowed;
  transform: none;
  border: 1px solid #E5E5E5;
}

.history-archive-section {
  margin-top: 60px;
}

.history-archive-card,
.history-archive-toolbar {
  border: 1px solid var(--border);
  padding: 22px 24px;
  display: flex;
  justify-content: space-between;
  gap: 18px;
  align-items: center;
  background: var(--white);
}

.history-archive-card {
  margin-bottom: 16px;
}

.history-archive-kicker {
  font-family: var(--font-mono);
  font-size: 0.72rem;
  color: #999;
  margin-bottom: 8px;
}

.history-archive-title {
  margin: 0 0 8px;
  font-size: 1.4rem;
  font-weight: 600;
}

.history-archive-desc,
.history-archive-toolbar-text {
  margin: 0;
  color: #666;
  font-size: 0.92rem;
  line-height: 1.6;
}

.history-archive-toggle {
  border: 1px solid #111;
  background: #111;
  color: #FFF;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  padding: 10px 14px;
  cursor: pointer;
  white-space: nowrap;
}

.history-archive-toggle.secondary {
  background: #FFF;
  color: #111;
}

.history-archive-toggle:hover {
  background: var(--orange);
  border-color: var(--orange);
  color: #FFF;
}

/* 引导动画：微妙的边框脉冲 */
@keyframes pulse-border {
  0% { box-shadow: 0 0 0 0 rgba(0, 0, 0, 0.2); }
  70% { box-shadow: 0 0 0 6px rgba(0, 0, 0, 0); }
  100% { box-shadow: 0 0 0 0 rgba(0, 0, 0, 0); }
}

/* 响应式适配 */
@media (max-width: 1024px) {
  .dashboard-section {
    flex-direction: column;
  }
  
  .hero-section {
    flex-direction: column;
  }
  
  .hero-left {
    padding-right: 0;
    margin-bottom: 40px;
  }
  
  .hero-logo {
    max-width: 240px;
    margin-bottom: 20px;
  }

  .novel-form-grid {
    grid-template-columns: 1fr;
  }

  .novel-history-card,
  .history-console-header {
    flex-direction: column;
  }

  .novel-history-actions {
    width: 100%;
    min-width: 0;
  }

  .history-archive-card,
  .history-archive-toolbar {
    flex-direction: column;
    align-items: flex-start;
  }

  .history-archive-toggle {
    width: 100%;
  }
}

@media (max-width: 768px) {
  .main-content {
    padding: 32px 18px;
  }

  .navbar {
    padding: 0 18px;
  }

  .hero-section {
    margin-bottom: 48px;
  }

  .main-title {
    font-size: 3rem;
    letter-spacing: -1px;
  }

  .hero-desc {
    text-align: left;
    font-size: 0.98rem;
  }

  .metrics-row {
    flex-direction: column;
  }

  .console-box {
    padding: 4px;
  }

  .console-section {
    padding: 16px;
  }

  .history-archive-card,
  .history-archive-toolbar {
    padding: 18px;
  }

  .history-archive-title {
    font-size: 1.2rem;
  }

  .upload-summary {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>

<style>
/* English locale adjustments (unscoped to target html[lang]) */
html[lang="en"] .main-title {
  font-size: 3.5rem;
  font-family: 'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  letter-spacing: -1px;
}

html[lang="en"] .hero-desc {
  text-align: left;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  letter-spacing: 0;
}

html[lang="en"] .slogan-text {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  letter-spacing: 0;
}

html[lang="en"] .tag-row {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

html[lang="en"] .navbar .nav-links {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

/* Left pane: system status + workflow */
html[lang="en"] .status-section {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

html[lang="en"] .status-section .status-ready {
  font-size: 1.6rem;
}

html[lang="en"] .status-section .metric-value {
  font-family: 'Space Grotesk', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  font-size: 1.4rem;
}

html[lang="en"] .workflow-list .step-title {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

html[lang="en"] .workflow-list .step-desc {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
  font-size: 0.72rem !important;
  line-height: 1.4 !important;
}

html[lang="en"] .workflow-list {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}
</style>
