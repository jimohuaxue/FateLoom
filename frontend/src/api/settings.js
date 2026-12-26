import service from './index'
import i18n from '../i18n'

// Inherit the normal base URL and timeout without the generic error interceptor.
// An Axios error contains config.data, which can include the submitted keys.
const settingsClient = service.create({ validateStatus: () => true })

async function settingsRequest(path, data) {
  let response
  try {
    response = await settingsClient.request({
      method: data === undefined ? 'get' : 'post',
      url: `/api/settings${path}`,
      headers: { 'Accept-Language': i18n.global.locale.value },
      data,
    })
  } catch {
    throw new Error(i18n.global.t('settings.connectionError'))
  }
  if (response.data?.success !== true) {
    const error = response.data?.error
    throw new Error(typeof error === 'string' ? error : i18n.global.t('settings.connectionError'))
  }
  return response.data
}

export const getSettings = () => settingsRequest('')
export const saveSettings = (data) => settingsRequest('', data)
export const fetchModels = (data) => settingsRequest('/fetch-models', data)
export const copyCredential = (key) => settingsRequest('/credentials/copy', { key })
export const cleanupCredential = (key) => settingsRequest('/credentials/cleanup', { key, confirm: true })
