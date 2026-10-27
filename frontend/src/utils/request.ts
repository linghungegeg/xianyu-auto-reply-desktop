import axios, { AxiosError, AxiosInstance, AxiosRequestConfig, AxiosResponse, InternalAxiosRequestConfig } from 'axios'
import { useAuthStore } from '@/store/authStore'
import { useUIStore } from '@/store/uiStore'
import { isLocalActivationRequiredError, LOCAL_ACTIVATION_REQUIRED_MESSAGE } from './apiError'

const LOCAL_CLIENT_MODE_KEY = 'runtime.is_exe_mode'
const DEFAULT_CLOUD_API_BASE_URL = 'https://xy.1yxku.com'
const CLOUD_AUTH_TOKEN_KEY = 'cloud_auth_token'
const CLOUD_REFRESH_TOKEN_KEY = 'cloud_refresh_token'
const LOCAL_ACTIVATION_TOAST_INTERVAL_MS = 5000
let lastLocalActivationToastAt = 0

const normalizeBaseURL = (value: string | undefined): string => {
  return (value || '').trim().replace(/\/+$/, '')
}

export const isLocalElectronClientRuntime = (): boolean => {
  if (typeof window === 'undefined') return false
  const electronFlag = Boolean(window.xianyuElectron?.isLocalClient)
  const searchFlag = new URLSearchParams(window.location.search).get('exe') === '1'
  const storedFlag = window.localStorage.getItem(LOCAL_CLIENT_MODE_KEY) === 'true'
  return electronFlag || searchFlag || storedFlag
}

export const getCloudApiBaseURL = (): string => {
  return normalizeBaseURL(import.meta.env.VITE_CLOUD_API_BASE_URL || DEFAULT_CLOUD_API_BASE_URL)
}

export const setCloudAuthTokens = (token: string, refreshToken: string): void => {
  localStorage.setItem(CLOUD_AUTH_TOKEN_KEY, token)
  localStorage.setItem(CLOUD_REFRESH_TOKEN_KEY, refreshToken)
}

const isCloudApiRequest = (baseURL: string | undefined): boolean => {
  return isLocalElectronClientRuntime() && normalizeBaseURL(baseURL) === getCloudApiBaseURL()
}

export const cloudApiConfig = (): AxiosRequestConfig | undefined => {
  const baseURL = getCloudApiBaseURL()
  if (!baseURL) return undefined
  const cloudToken = isLocalElectronClientRuntime() ? localStorage.getItem(CLOUD_AUTH_TOKEN_KEY) : ''
  return cloudToken
    ? { baseURL, headers: { Authorization: `Bearer ${cloudToken}` } }
    : { baseURL }
}

const notifyLocalActivationRequired = (error: AxiosError): void => {
  if (!isLocalElectronClientRuntime() || !isLocalActivationRequiredError(error)) return

  const now = Date.now()
  if (now - lastLocalActivationToastAt < LOCAL_ACTIVATION_TOAST_INTERVAL_MS) return
  lastLocalActivationToastAt = now
  useUIStore.getState().addToast({
    type: 'warning',
    message: LOCAL_ACTIVATION_REQUIRED_MESSAGE,
    duration: 5000,
  })
}

// 创建 axios 实例
const request: AxiosInstance = axios.create({
  baseURL: '',
  timeout: 90000,
  headers: {
    'Content-Type': 'application/json',
  },
})

type RefreshSubscriber = {
  resolve: (token: string) => void
  reject: (error: unknown) => void
}
type RefreshChannel = 'local' | 'cloud'

const refreshState: Record<RefreshChannel, { isRefreshing: boolean; subscribers: RefreshSubscriber[] }> = {
  local: { isRefreshing: false, subscribers: [] },
  cloud: { isRefreshing: false, subscribers: [] },
}

// 添加请求到队列
const subscribeTokenRefresh = (channel: RefreshChannel, subscriber: RefreshSubscriber) => {
  refreshState[channel].subscribers.push(subscriber)
}

// 通知所有等待的请求
const onRefreshed = (channel: RefreshChannel, token: string) => {
  refreshState[channel].subscribers.forEach((subscriber) => subscriber.resolve(token))
  refreshState[channel].subscribers = []
}

const onRefreshFailed = (channel: RefreshChannel, error: unknown) => {
  refreshState[channel].subscribers.forEach((subscriber) => subscriber.reject(error))
  refreshState[channel].subscribers = []
}

// 请求拦截器
request.interceptors.request.use(
  (config) => {
    if (isCloudApiRequest(config.baseURL)) {
      const cloudToken = localStorage.getItem(CLOUD_AUTH_TOKEN_KEY)
      if (cloudToken && !config.headers.Authorization) {
        config.headers.Authorization = `Bearer ${cloudToken}`
      }
    } else {
      const token = localStorage.getItem('auth_token')
      if (token && !config.headers.Authorization) {
        config.headers.Authorization = `Bearer ${token}`
      }
    }
    // FormData 需要让浏览器自动设置 multipart/form-data + boundary，不能强制指定 JSON
    if (config.data instanceof FormData) {
      delete config.headers['Content-Type']
    }
    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

// 响应拦截器
request.interceptors.response.use(
  (response: AxiosResponse) => {
    // 业务写操作（增删改）成功后触发 5 秒防抖的静默云端备份：
    // 数据一变就同步，避免用户新增卡券等数据后退出时 beforeunload 异步请求被中断而丢失。
    // 排除备份自身链路（/backup/ 导出导入、云端 settings 分片写入），防止递归触发。
    const method = (response.config.method || '').toUpperCase()
    const url = response.config.url || ''
    // 云端接口（备份分片/云端设置）本身不是本地业务数据变更，必须排除：
    // 否则每写一个分片又会触发一次同步，形成「同步→写分片→再同步」的死循环。
    const isCloudWrite = isCloudApiRequest(response.config.baseURL)
    if (
      method !== 'GET' &&
      !isCloudWrite &&
      !url.includes('/backup/') &&
      !url.includes('/settings/cloud')
    ) {
      void import('@/services/backupSync')
        .then((m) => m.scheduleDebouncedSync())
        .catch(() => undefined)
    }
    return response
  },
  async (error: AxiosError) => {
    notifyLocalActivationRequired(error)
    const originalRequest = error.config as InternalAxiosRequestConfig & { _retry?: boolean }

    // 如果是401错误且不是刷新Token接口
    if (error.response?.status === 401 && originalRequest && !originalRequest._retry) {
      const cloudRequest = isCloudApiRequest(originalRequest.baseURL)
      const refreshChannel: RefreshChannel = cloudRequest ? 'cloud' : 'local'
      const state = refreshState[refreshChannel]

      // 如果是刷新Token接口失败，直接退出登录
      if (originalRequest.url?.includes('/auth/refresh')) {
        if (!cloudRequest) {
          useAuthStore.getState().clearAuth()
        }
        return Promise.reject(error)
      }

      // 标记该请求已重试过
      originalRequest._retry = true

      if (!state.isRefreshing) {
        state.isRefreshing = true
        const refreshToken = cloudRequest
          ? localStorage.getItem(CLOUD_REFRESH_TOKEN_KEY)
          : localStorage.getItem('refresh_token')

        if (!refreshToken) {
          if (!cloudRequest) {
            useAuthStore.getState().clearAuth()
          }
          onRefreshFailed(refreshChannel, error)
          return Promise.reject(error)
        }

        try {
          // 调用刷新Token接口
          const refreshBaseURL = originalRequest.baseURL || undefined
          const response = await axios.post('/api/v1/auth/refresh', {}, {
            baseURL: refreshBaseURL,
            headers: {
              Authorization: `Bearer ${refreshToken}`
            }
          })

          const data = response.data
          if (data.success && data.token && data.refresh_token) {
            if (cloudRequest) {
              setCloudAuthTokens(data.token, data.refresh_token)
            } else {
              // 更新Token和用户信息
              const authStore = useAuthStore.getState()
              authStore.updateTokens(data.token, data.refresh_token)
              // 更新用户信息（如果返回了）
              if (data.user_id && data.username !== undefined && data.is_admin !== undefined) {
                authStore.updateUser({
                  user_id: data.user_id,
                  username: data.username,
                  is_admin: data.is_admin,
                  account_limit: data.account_limit,
                })
              }
            }
            // 通知所有等待的请求
            onRefreshed(refreshChannel, data.token)
            // 重试原请求
            if (originalRequest.headers) {
              originalRequest.headers.Authorization = `Bearer ${data.token}`
            }
            return request(originalRequest)
          } else {
            if (!cloudRequest) {
              useAuthStore.getState().clearAuth()
            }
            onRefreshFailed(refreshChannel, error)
            return Promise.reject(error)
          }
        } catch (refreshError) {
          if (!cloudRequest) {
            useAuthStore.getState().clearAuth()
          }
          onRefreshFailed(refreshChannel, refreshError)
          return Promise.reject(refreshError)
        } finally {
          state.isRefreshing = false
        }
      } else {
        // 正在刷新Token，将请求加入队列
        return new Promise((resolve, reject) => {
          subscribeTokenRefresh(refreshChannel, {
            resolve: (token: string) => {
              if (originalRequest.headers) {
                originalRequest.headers.Authorization = `Bearer ${token}`
              }
              resolve(request(originalRequest))
            },
            reject,
          })
        })
      }
    }

    return Promise.reject(error)
  }
)

// 封装 GET 请求
export const get = async <T = unknown>(
  url: string,
  config?: AxiosRequestConfig
): Promise<T> => {
  const response = await request.get<T>(url, config)
  return response.data
}

// 封装 POST 请求
export const post = async <T = unknown>(
  url: string,
  data?: unknown,
  config?: AxiosRequestConfig
): Promise<T> => {
  const response = await request.post<T>(url, data, config)
  return response.data
}

// 封装 PUT 请求
export const put = async <T = unknown>(
  url: string,
  data?: unknown,
  config?: AxiosRequestConfig
): Promise<T> => {
  const response = await request.put<T>(url, data, config)
  return response.data
}

// 封装 DELETE 请求
export const del = async <T = unknown>(
  url: string,
  config?: AxiosRequestConfig
): Promise<T> => {
  const response = await request.delete<T>(url, config)
  return response.data
}

// 封装 PATCH 请求
export const patch = async <T = unknown>(
  url: string,
  data?: unknown,
  config?: AxiosRequestConfig
): Promise<T> => {
  const response = await request.patch<T>(url, data, config)
  return response.data
}

// 复用 utils/apiError.ts 的实现，保留 re-export 以兼容 `import { getApiErrorMessage } from '@/utils/request'` 的旧调用点
export { getApiErrorMessage } from './apiError'

export default request
