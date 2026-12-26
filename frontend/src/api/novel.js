import service from './index'

// A lost response does not mean a model job failed to start. Only retry reads.

/**
 * 创建小说项目
 * @param {Object} data
 */
export const createNovelProject = (data) => {
  return service.post('/api/novel/project', data)
}

/**
 * 获取小说项目详情
 * @param {string} projectId
 */
export const getNovelProject = (projectId) => {
  return service.get(`/api/novel/project/${projectId}`)
}

/**
 * 更新小说项目
 * @param {string} projectId
 * @param {Object} data
 */
export const updateNovelProject = (projectId, data) => {
  return service.put(`/api/novel/project/${projectId}`, data)
}

/**
 * 列出小说项目
 * @param {Object} params
 */
export const listNovelProjects = (params = {}) => {
  return service.get('/api/novel/project/list', { params })
}

/**
 * 删除小说项目
 * @param {string} projectId
 */
export const deleteNovelProject = (projectId) => {
  return service.delete(`/api/novel/project/${projectId}`)
}

/**
 * 上传小说材料
 * @param {string} projectId
 * @param {FormData} formData
 */
export const uploadNovovelMaterials = (projectId, formData) => {
  return service.post(`/api/novel/project/${projectId}/upload`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data'
    }
  })
}

/**
 * 为小说项目构建知识图谱（本体+本地图谱）
 * @param {string} projectId
 */
export const buildNovelGraph = (projectId) => {
  return service.post(`/api/novel/project/${projectId}/build-graph`)
}

export const getGraphData = (graphId) => {
  return service.get(`/api/graph/data/${graphId}`)
}

/**
 * 获取叙事状态
 * @param {string} projectId
 */
export const getNarrativeState = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/narrative-state`) 
}

/**
 * 更新叙事状态
 * @param {string} projectId
 * @param {Object} data
 */
export const updateNarrativeState = (projectId, data) => {
  return service.put(`/api/novel/project/${projectId}/narrative-state`, data)
}

/**
 * 生成角色卡
 * @param {string} projectId
 * @param {Object} data
 */
export const generateCharacters = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/characters/generate`, data)
}

/**
 * 生成叙事配置
 * @param {string} projectId
 * @param {Object} data
 */
export const generateNarrativeConfig = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/narrative-config/generate`, data)
}

/**
 * 获取叙事配置（含生成状态）
 * @param {string} projectId
 */
export const getNarrativeConfig = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/narrative-config`)
}

/**
 * 生成章节
 * @param {Object} data
 */
export const generateChapter = (data) => {
  return service.post('/api/novel/chapter/generate', data)
}

/**
 * 原地重新生成章节
 * @param {string} chapterId
 * @param {Object} data
 */
export const regenerateChapter = (chapterId, data = {}) => {
  return service.post(`/api/novel/chapter/${chapterId}/regenerate`, data)
}

/**
 * 获取章节详情
 * @param {string} chapterId
 */
export const getChapter = (chapterId) => {
  return service.get(`/api/novel/chapter/${chapterId}`)
}

/**
 * 更新章节
 * @param {string} chapterId
 * @param {Object} data
 */
export const getRecoveryDraft = id => service.get(`/api/novel/chapter/${id}/draft`)
export const putRecoveryDraft = (id, data) => service.put(`/api/novel/chapter/${id}/draft`, data, {timeout: 15000})
export const deleteRecoveryDraft = (id, saved_at) => service.delete(`/api/novel/chapter/${id}/draft`, {data: {saved_at}, timeout: 15000})

export const updateChapter = (chapterId, data) => {
  return service.put(`/api/novel/chapter/${chapterId}`, data)
}

/**
 * 删除章节
 * @param {string} chapterId
 */
export const deleteChapter = (chapterId) => {
  return service.delete(`/api/novel/chapter/${chapterId}`)
}

/**
 * 获取章节正文版本列表
 * @param {string} chapterId
 */
export const listChapterVersions = (chapterId) => {
  return service.get(`/api/novel/chapter/${chapterId}/versions`)
}

/**
 * 获取章节正文版本 diff
 * @param {string} chapterId
 * @param {string} versionId
 */
export const getChapterVersionDiff = (chapterId, versionId) => {
  return service.get(`/api/novel/chapter/${chapterId}/version/${versionId}/diff`)
}

/**
 * 恢复章节正文到历史版本
 * @param {string} chapterId
 * @param {string} versionId
 */
export const restoreChapterVersion = (chapterId, versionId) => {
  return service.post(`/api/novel/chapter/${chapterId}/version/${versionId}/restore`)
}

/**
 * 确认叙事状态写回
 * @param {string} chapterId
 * @param {Object} data
 */
export const confirmNarrativeState = (chapterId, data) => {
  return service.post(`/api/novel/chapter/${chapterId}/confirm-state`, data)
}

/**
 * 获取项目章节列表
 * @param {string} projectId
 */
export const listChapters = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/chapters`)
}

/**
 * 获取章节 Agent 日志
 * @param {string} chapterId
 * @param {Object} params
 */
export const getChapterAgentLog = (chapterId, params = {}) => {
  return service.get(`/api/novel/chapter/${chapterId}/agent-log`, { params })
}

/**
 * 获取章节历史 checkpoint 列表
 * @param {string} chapterId
 */
export const listChapterCheckpoints = (chapterId) => {
  return service.get(`/api/novel/chapter/${chapterId}/checkpoints`)
}

/**
 * 获取章节状态写回 diff
 * @param {string} chapterId
 */
export const getChapterCheckpointDiff = (chapterId) => {
  return service.get(`/api/novel/chapter/${chapterId}/checkpoint-diff`)
}

/**
 * 按 checkpoint id 获取章节 diff
 * @param {string} chapterId
 * @param {string} checkpointId
 */
export const getChapterCheckpointDiffById = (chapterId, checkpointId) => {
  return service.get(`/api/novel/chapter/${chapterId}/checkpoint-diff/${checkpointId}`)
}

/**
 * 回滚章节叙事状态写回
 * @param {string} chapterId
 * @param {Object} data
 */
export const rollbackNarrativeState = (chapterId, data = {}) => {
  return service.post(`/api/novel/chapter/${chapterId}/rollback-state`, data)
}

/**
 * 下载章节 Markdown
 * @param {string} chapterId
 */
export const downloadChapter = (chapterId) => {
  return service.get(`/api/novel/chapter/${chapterId}/download`, { responseType: 'blob' })
}

/**
 * 与章节 Agent 对话
 * @param {Object} data
 */
export const chatWithChapterAgent = (data) => {
  return service.post('/api/novel/chapter/chat', data)
}

/**
 * 剧情分支推演
 * @param {Object} data
 */
export const simulateBranch = (data) => {
  return service.post('/api/novel/simulate', data)
}
/**
 * 项目级 checkpoint 总览
 * @param {string} projectId
 * @param {Object} params
 */
export const listProjectCheckpoints = (projectId, params = {}) => {
  return service.get(`/api/novel/project/${projectId}/checkpoints`, { params })
}

/**
 * 获取项目级 checkpoint 详情
 * @param {string} projectId
 * @param {string} checkpointId
 * @param {Object} params
 */
export const getProjectCheckpoint = (projectId, checkpointId, params = {}) => {
  return service.get(`/api/novel/project/${projectId}/checkpoint/${checkpointId}`, { params })
}

/**
 * 获取项目级 checkpoint diff
 * @param {string} projectId
 * @param {string} checkpointId
 */
export const getProjectCheckpointDiff = (projectId, checkpointId) => {
  return service.get(`/api/novel/project/${projectId}/checkpoint/${checkpointId}/diff`)
}

/**
 * 对比当前状态与任意历史状态，或两个历史 checkpoint 状态
 * @param {string} projectId
 * @param {Object} data
 */
export const compareProjectCheckpointState = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/checkpoint/compare`, data)
}

/**
 * 回滚项目叙事状态到指定 checkpoint 的 before/after 状态
 * @param {string} projectId
 * @param {string} checkpointId
 * @param {Object} data
 */
export const rollbackProjectCheckpoint = (projectId, checkpointId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/checkpoint/${checkpointId}/rollback`, data)
}

/**
 * 多章连续生成批量一致性校验
 * @param {string} projectId
 * @param {Object} data
 */
export const checkProjectChapterConsistency = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/chapters/consistency-check`, data)
}

/**
 * 获取作者长期偏好
 * @param {string} projectId
 */
export const getAuthorPreferences = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/author-preferences`)
}

/**
 * 更新作者长期偏好
 * @param {string} projectId
 * @param {Object} data
 */
export const updateAuthorPreferences = (projectId, data = {}) => {
  return service.put(`/api/novel/project/${projectId}/author-preferences`, data)
}

/**
 * 获取长篇级时间线数据库
 * @param {string} projectId
 */
export const getProjectTimeline = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/timeline`)
}

/**
 * 获取下一章推荐卡
 * @param {string} projectId
 */
export const getNextChapterRecommendation = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/next-chapter-recommendation`)
}

/**
 * 列出角色卡人工复核历史
 * @param {string} projectId
 */
export const listCharacterReviews = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/characters/reviews`)
}

/**
 * 获取角色卡复核 diff
 * @param {string} projectId
 * @param {string} reviewId
 */
export const getCharacterReviewDiff = (projectId, reviewId) => {
  return service.get(`/api/novel/project/${projectId}/characters/review/${reviewId}/diff`)
}

/**
 * 回滚角色卡到某次复核历史的 before/after 版本
 * @param {string} projectId
 * @param {string} reviewId
 * @param {Object} data
 */
export const rollbackCharacterReview = (projectId, reviewId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/characters/review/${reviewId}/rollback`, data)
}

/**
 * 获取文风参考解析能力
 */
export const getStyleParserCapabilities = () => {
  return service.get('/api/novel/style/parser-capabilities')
}

/**
 * 列出项目文风参考书
 * @param {string} projectId
 */
export const listStyleReferences = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/style-references`)
}

/**
 * 上传文风参考书
 * @param {string} projectId
 * @param {FormData} formData
 */
export const uploadStyleReferences = (projectId, formData) => {
  return service.post(`/api/novel/project/${projectId}/style-references/upload`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 300000
  })
}

/**
 * 分析单本文风参考书
 * @param {string} projectId
 * @param {string} referenceId
 */
export const analyzeStyleReference = (projectId, referenceId) => {
  return service.post(`/api/novel/project/${projectId}/style-references/${referenceId}/analyze`, {}, { timeout: 300000 })
}

/**
 * 批量分析文风参考书
 * @param {string} projectId
 * @param {Object} data
 */
export const analyzeStyleReferences = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/style-references/analyze`, data, { timeout: 600000 })
}

/**
 * 删除文风参考书
 * @param {string} projectId
 * @param {string} referenceId
 */
export const deleteStyleReference = (projectId, referenceId) => {
  return service.delete(`/api/novel/project/${projectId}/style-references/${referenceId}`)
}

/**
 * 混合生成项目级文风配置
 * @param {string} projectId
 * @param {Object} data
 */
export const mixProjectStyle = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/style/mix`, data, { timeout: 300000 })
}

/**
 * 预览文风效果
 * @param {string} projectId
 * @param {Object} data
 */
export const previewProjectStyle = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/style/preview`, data, { timeout: 300000 })
}

/**
 * 应用文风配置到项目
 * @param {string} projectId
 * @param {Object} data
 */
export const applyProjectStyle = (projectId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/style/apply`, data)
}

/**
 * 列出文风应用/回滚历史
 * @param {string} projectId
 */
export const listStyleHistory = (projectId) => {
  return service.get(`/api/novel/project/${projectId}/style/history`)
}

/**
 * 获取文风历史详情
 * @param {string} projectId
 * @param {string} versionId
 */
export const getStyleHistory = (projectId, versionId) => {
  return service.get(`/api/novel/project/${projectId}/style/history/${versionId}`)
}

/**
 * 回滚文风历史版本
 * @param {string} projectId
 * @param {string} versionId
 * @param {Object} data
 */
export const rollbackStyleHistory = (projectId, versionId, data = {}) => {
  return service.post(`/api/novel/project/${projectId}/style/history/${versionId}/rollback`, data)
}


export const getManuscript = (id, format) => service.get(`/api/novel/project/${id}/manuscript`, {
  responseType: 'blob', params: {format}
})
