import service from './index'

export const getSettings = () => service.get('/api/settings')

export const saveSettings = (data) => service.post('/api/settings', data)

export const fetchModels = (data) => service.post('/api/settings/fetch-models', data)
