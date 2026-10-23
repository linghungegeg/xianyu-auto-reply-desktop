import axios from 'axios'
import type { ApiResponse } from '@/types'

export const LOCAL_ACTIVATION_REQUIRED_MESSAGE = '请激活卡密以后使用'

function getResponseMessage(data: unknown): string {
  if (typeof data === 'string') return data
  if (!data || typeof data !== 'object') return ''
  const responseData = data as ApiResponse | { message?: unknown; msg?: unknown; detail?: unknown }
  const message = responseData.message || responseData.msg || responseData.detail
  return typeof message === 'string' ? message : ''
}

export function isLocalActivationRequiredError(error: unknown): boolean {
  if (!axios.isAxiosError(error) || error.response?.status !== 403) return false
  const message = getResponseMessage(error.response.data)
  return message.includes('请激活卡密') || message.includes('软件未激活') || message.includes('未激活或已到期')
}

export function getApiErrorMessage(error: unknown, fallback: string): string {
  if (isLocalActivationRequiredError(error)) {
    return LOCAL_ACTIVATION_REQUIRED_MESSAGE
  }

  if (axios.isAxiosError(error)) {
    const responseData = error.response?.data as ApiResponse | string | undefined

    const message = getResponseMessage(responseData)
    if (message.trim()) {
      return message
    }

    if (error.message?.trim()) {
      return error.message
    }
  }

  if (error instanceof Error && error.message.trim()) {
    return error.message
  }

  return fallback
}
