import service from './index'

export const getCapabilities = () => service.get('/api/system/capabilities', { timeout: 5000 })
export const getSystemStatus = () => service.get('/api/system/status')
