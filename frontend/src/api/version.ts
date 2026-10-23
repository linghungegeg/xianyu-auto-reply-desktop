/**
 * 版本检测 API
 *
 * 功能：
 * 1. 获取系统当前版本号
 * 2. 向后端请求检查更新（后端再向远程更新服务器代理请求）
 */
import { cloudApiConfig, get, post } from '@/utils/request'
import type { ApiResponse } from '@/types'

const PREFIX = '/api/v1/version'

/** 当前版本信息 */
export interface CurrentVersion {
  version: string
}

/** 更新检查结果 */
export interface VersionCheckResult {
  /** 是否有新版本 */
  has_update: boolean
  /** 当前版本号 */
  current_version: string
  /** 远程版本号 */
  remote_version: string
  /** 更新说明（可能包含 \n） */
  description: string
  /** 远程下载文件名 */
  filename: string
  /** 完整下载地址 */
  download_url: string
  /** 是否强制更新 */
  force_update?: boolean
}

/** 获取当前版本号 */
export const getCurrentVersion = async (): Promise<
  ApiResponse & { data?: CurrentVersion }
> => {
  return get(`${PREFIX}/current`)
}

/** 检查是否有新版本 */
export const checkUpdate = async (): Promise<
  ApiResponse & { data?: VersionCheckResult }
> => {
  return get(`${PREFIX}/check`, cloudApiConfig())
}

// ==================== 客户端热更 ====================
//
// 两类调用，目标不同，**不能混**：
//
// 1. 检查（checkHotfix）走 **云端**：版本清单发布在云端，客户端只从那里读。
// 2. 下载/进度/应用走 **本地**（不带 cloudApiConfig，即相对路径打到本机后端）：
//    这些操作要写本机磁盘、重启本机服务，云端做不到——云端根本没有客户端的
//    文件系统。若误走云端，会拿到云端自己进程的状态（永远 idle），
//    下载/应用更是打在错误的机器上。

/** 热更包可用性 */
export interface HotfixAvailability {
  /** 服务器是否提供了可用于当前版本的热更包 */
  available: boolean
  /** 当前客户端版本 */
  current_version: string
  /** 热更包对应的版本号 */
  remote_version: string
  /** 热更包文件名 */
  filename: string
  /** 下载地址 */
  download_url: string
  /** 包大小（字节），0 表示服务器未提供 */
  size: number
  /** 热更包的 MD5（客户端下载后校验用） */
  md5?: string
  /** 更新说明（可能包含 \n） */
  description?: string
  /** 失败原因 */
  error: string
}

/** 热更阶段 */
export type HotfixStage =
  | 'idle'
  | 'downloading'
  | 'verifying'
  | 'ready'
  | 'applying'
  | 'restarting'
  | 'done'
  | 'failed'

/** 热更进度状态 */
export interface HotfixStatus {
  stage: HotfixStage
  version: string
  downloaded: number
  total: number
  percent: number
  message: string
  error: string
  updated_at: number
  restarted: string[]
}

/**
 * 检查云端是否提供热更包（**走云端**）。
 *
 * @param clientVersion 客户端自身版本号。云端读不到客户端版本，不传会用云端
 *   自己的版本比对，导致热更范围校验永远不匹配。
 */
export const checkHotfix = async (clientVersion?: string): Promise<
  ApiResponse & { data?: HotfixAvailability }
> => {
  const query = clientVersion ? `?version=${encodeURIComponent(clientVersion)}` : ''
  return get(`${PREFIX}/hotfix/check${query}`)
}

/** 开始下载热更包到**本机**（本地调用，后台进行，用 getHotfixStatus 查进度）
 *
 * @param clientVersion 客户端自身版本号，供后端校验是否在可热更范围内
 */
export const downloadHotfix = async (clientVersion?: string): Promise<ApiResponse> => {
  const query = clientVersion ? `?version=${encodeURIComponent(clientVersion)}` : ''
  return post(`${PREFIX}/hotfix/download${query}`, {})
}

/** 查询**本机**热更进度 */
export const getHotfixStatus = async (): Promise<
  ApiResponse & { data?: HotfixStatus }
> => {
  return get(`${PREFIX}/hotfix/status`)
}

/** 应用已下载的更新包并重启**本机**服务 */
export const applyHotfix = async (): Promise<ApiResponse> => {
  return post(`${PREFIX}/hotfix/apply`, {})
}

/**
 * 上传热更包（管理员在云端后台发布，**走云端**）。
 *
 * 上传后服务端会自动：校验包内 manifest 自洽 → 落盘到持久化目录 →
 * 重写 version.json。客户端下次启动即可收到更新弹窗。
 */
export const publishHotfix = async (
  file: File,
  meta: { version?: string; description?: string; fromVersions?: string },
): Promise<ApiResponse & { data?: { filename?: string; version?: string; size?: number; md5?: string } }> => {
  const formData = new FormData()
  formData.append('file', file)
  formData.append('filename', file.name)
  formData.append('version', meta.version || '')
  formData.append('description', meta.description || '')
  formData.append('from_versions', meta.fromVersions || '')
  return post(`${PREFIX}/hotfix/publish`, formData, {
    ...cloudApiConfig(),
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}
