/**
 * 受保护路由守卫（合并 App.tsx ProtectedRoute 与 AdminApp.tsx ProtectedAdminRoute）
 *
 * 统一流程：token 校验 → 会话定制（可选）→ setAuth → 免责声明 → 系统设置/菜单 → 路径拦截。
 * 两处的差异通过参数表达：
 * - requireAdmin：云端管理端要求 is_admin（AdminApp 用）
 * - isExeRuntime：本地客户端模式（App 用，影响 isExeMode 与本地会话迁移）
 * - onSessionReady：认证成功后的会话定制回调（App 用它做云端 token → 本地会话迁移）
 * - mergeSettings：系统设置合并回调（App 用它合并云端隐藏菜单设置）
 */
import React, { useEffect, useRef, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { useAuthStore } from '@/store/authStore'
import { useMenuVisibilityStore } from '@/store/menuVisibilityStore'
import { DisclaimerModal } from '@/components/common/DisclaimerModal'
import { verifyToken, type VerifyTokenResult } from '@/api/auth'
import {
  getHiddenMenuKeysFromSettings,
  getSystemSettings,
  getUserSetting,
  normalizeDisclaimerSettings,
  updateUserSetting,
} from '@/api/settings'
import { getMenuAccessFallbackPath, isPathBlockedForUser } from '@/config/navigation'
import { applyThemeSettings } from '@/utils/theme'
import type { DisclaimerSettings, SystemSettings } from '@/types'

const DISCLAIMER_AGREED_KEY = 'disclaimer_agreed'

export interface AuthenticatedSession {
  token: string
  refreshToken: string
  user: {
    user_id: number
    username: string
    is_admin: boolean
    account_limit?: number | null
  }
}

export interface ProtectedRouteGateProps {
  children: React.ReactNode
  /** 要求 is_admin（云端管理端） */
  requireAdmin?: boolean
  /** 本地客户端（EXE）运行时 */
  isExeRuntime?: boolean
  /** 认证成功后的会话定制回调；返回 null 表示沿用默认会话 */
  onSessionReady?: (
    result: VerifyTokenResult,
    token: string,
    refreshToken: string
  ) => Promise<AuthenticatedSession | null>
  /** 系统设置合并回调（本地客户端合并云端设置） */
  mergeSettings?: (settings: SystemSettings | null | undefined) => Promise<SystemSettings | null>
}

function LoadingScreen() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-slate-900">
      <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500" />
    </div>
  )
}

export function ProtectedRouteGate({
  children,
  requireAdmin = false,
  isExeRuntime = false,
  onSessionReady,
  mergeSettings,
}: ProtectedRouteGateProps) {
  const { user, isAuthenticated, setAuth, clearAuth, token: storeToken, _hasHydrated } = useAuthStore()
  const { hiddenMenuKeys, isExeMode, setHiddenMenuKeys, setIsExeMode } = useMenuVisibilityStore()
  const location = useLocation()
  const [authState, setAuthState] = useState<'checking' | 'authenticated' | 'unauthenticated'>('checking')
  const [disclaimerState, setDisclaimerState] = useState<'checking' | 'agreed' | 'pending'>('checking')
  const [menuState, setMenuState] = useState<'checking' | 'ready'>('checking')
  const [showDisclaimer, setShowDisclaimer] = useState(false)
  const [disclaimerSettings, setDisclaimerSettings] = useState<DisclaimerSettings>(() => normalizeDisclaimerSettings())
  const checkingRef = useRef(false)
  // 回调 props 走 ref 而不进认证 effect 依赖：调用方若传入非稳定引用，
  // 认证流程内部的 setState（如 setHiddenMenuKeys 新数组）会触发父组件重渲染
  // → 新函数身份 → effect 重跑 → 无限 verify/disclaimer_agreed 请求循环。
  const onSessionReadyRef = useRef(onSessionReady)
  const mergeSettingsRef = useRef(mergeSettings)
  useEffect(() => {
    onSessionReadyRef.current = onSessionReady
    mergeSettingsRef.current = mergeSettings
  }, [onSessionReady, mergeSettings])

  useEffect(() => {
    if (!_hasHydrated || checkingRef.current) {
      return
    }

    const checkAuth = async () => {
      checkingRef.current = true
      const token = storeToken || localStorage.getItem('auth_token')

      if (!token) {
        setAuthState('unauthenticated')
        setMenuState('ready')
        checkingRef.current = false
        return
      }

      try {
        const result = await verifyToken()
        if (result.authenticated && result.user_id) {
          if (requireAdmin && !result.is_admin) {
            clearAuth()
            setAuthState('unauthenticated')
            setMenuState('ready')
            return
          }

          const refreshToken = localStorage.getItem('refresh_token') || ''
          let activeToken = token
          let activeRefreshToken = refreshToken
          let activeUser: AuthenticatedSession['user'] = {
            user_id: result.user_id,
            username: result.username || '',
            is_admin: result.is_admin || false,
            account_limit: result.account_limit,
          }

          if (onSessionReadyRef.current) {
            const custom = await onSessionReadyRef.current(result, token, refreshToken)
            if (custom) {
              activeToken = custom.token
              activeRefreshToken = custom.refreshToken
              activeUser = custom.user
            }
          }

          setAuth(activeToken, activeRefreshToken, activeUser)
          setAuthState('authenticated')

          try {
            const settingResult = await getUserSetting(DISCLAIMER_AGREED_KEY)
            if (settingResult.success && settingResult.value === 'true') {
              setDisclaimerState('agreed')
            } else {
              setDisclaimerState('pending')
              setShowDisclaimer(true)
            }
          } catch {
            setDisclaimerState('pending')
            setShowDisclaimer(true)
          }

          try {
            const settingsResult = await getSystemSettings()
            const localSettings = settingsResult.success ? settingsResult.data : null
            const effectiveSettings = mergeSettingsRef.current ? await mergeSettingsRef.current(localSettings) : localSettings
            if (effectiveSettings) {
              applyThemeSettings(effectiveSettings)
              setDisclaimerSettings(normalizeDisclaimerSettings(effectiveSettings))
              setIsExeMode(isExeRuntime || Boolean(effectiveSettings['runtime.is_exe_mode']))
              setHiddenMenuKeys(getHiddenMenuKeysFromSettings(effectiveSettings))
            } else {
              setDisclaimerSettings(normalizeDisclaimerSettings())
              setIsExeMode(isExeRuntime)
              setHiddenMenuKeys([])
            }
          } catch {
            setDisclaimerSettings(normalizeDisclaimerSettings())
            setIsExeMode(isExeRuntime)
            setHiddenMenuKeys([])
          } finally {
            setMenuState('ready')
          }
        } else {
          clearAuth()
          setAuthState('unauthenticated')
          setMenuState('ready')
        }
      } catch {
        clearAuth()
        setAuthState('unauthenticated')
        setMenuState('ready')
      } finally {
        checkingRef.current = false
      }
    }

    checkAuth()
  }, [_hasHydrated, isAuthenticated, storeToken, setAuth, clearAuth, setHiddenMenuKeys, setIsExeMode, requireAdmin, isExeRuntime])

  const handleAgreeDisclaimer = async () => {
    try {
      await updateUserSetting(DISCLAIMER_AGREED_KEY, 'true', '用户已同意免责声明')
    } finally {
      setDisclaimerState('agreed')
      setShowDisclaimer(false)
    }
  }

  const handleDisagreeDisclaimer = () => {
    clearAuth()
    setAuthState('unauthenticated')
    setShowDisclaimer(false)
  }

  if (!_hasHydrated || authState === 'checking' || menuState === 'checking') {
    return <LoadingScreen />
  }

  if (authState === 'unauthenticated') {
    return <Navigate to="/login" replace />
  }

  if (disclaimerState === 'pending' || showDisclaimer) {
    return (
      <>
        <DisclaimerModal
          isOpen={showDisclaimer}
          settings={disclaimerSettings}
          onAgree={handleAgreeDisclaimer}
          onDisagree={handleDisagreeDisclaimer}
        />
        <div className="min-h-screen bg-slate-50 dark:bg-slate-900" />
      </>
    )
  }

  if (disclaimerState === 'checking') {
    return <LoadingScreen />
  }

  if (isPathBlockedForUser(location.pathname, hiddenMenuKeys, Boolean(user?.is_admin), isExeMode)) {
    return <Navigate to={getMenuAccessFallbackPath(hiddenMenuKeys, Boolean(user?.is_admin), isExeMode)} replace />
  }

  return <>{children}</>
}
