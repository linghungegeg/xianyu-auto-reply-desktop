import React, { Suspense, useEffect, useState } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { MainLayout } from '@/components/layout/MainLayout'
import { Toast } from '@/components/common/Toast'
import { ProtectedRouteGate } from '@/components/auth/ProtectedRouteGate'
import { createLocalSession, type VerifyTokenResult } from '@/api/auth'
import { getHiddenMenuKeysFromSettings, getPublicSystemSettings } from '@/api/settings'
import { checkHotfix, getCurrentVersion, getHotfixStatus, type HotfixStage } from '@/api/version'
import { IS_CLOUD_ADMIN_FRONTEND } from '@/config/navigation'
import { HotfixUpdateModal } from '@/pages/about/HotfixUpdateModal'
import { useMenuVisibilityStore } from '@/store/menuVisibilityStore'
import { applyThemeSettings, initializeThemeMode } from '@/utils/theme'
import { cloudApiConfig, setCloudAuthTokens } from '@/utils/request'
import type { SystemSettings } from '@/types'

// 本地客户端前端构建模式：纯用户端，不打包 admin 路由（编译期常量，摇树生效）
const IS_LOCAL_CLIENT_FRONTEND = import.meta.env.VITE_APP_RUNTIME_MODE === 'local'
// admin 路由独立模块 + 条件懒加载：local 构建下 import('./AdminRoutes') 被整体摇除
const AdminRoutesLazy = IS_LOCAL_CLIENT_FRONTEND ? null : React.lazy(() => import('./AdminRoutes'))

// 登录/注册/激活码页面保持同步导入（首屏必需）
import { Login } from '@/pages/auth/Login'
import { Register } from '@/pages/auth/Register'
import { ForgotPassword } from '@/pages/auth/ForgotPassword'
import { GetActivation } from '@/pages/auth/GetActivation'
import { RenewActivation } from '@/pages/auth/RenewActivation'
import { GetLocalVersion } from '@/pages/auth/GetLocalVersion'

// 页面组件懒加载，按需加载提升首屏速度
const Dashboard = React.lazy(() => import('@/pages/dashboard/Dashboard').then(m => ({ default: m.Dashboard })))
const DataOverview = React.lazy(() => import('@/pages/data_analysis/DataOverview').then(m => ({ default: m.DataOverview })))
const Accounts = React.lazy(() => import('@/pages/accounts/Accounts').then(m => ({ default: m.Accounts })))
const Items = React.lazy(() => import('@/pages/items/Items').then(m => ({ default: m.Items })))
const Orders = React.lazy(() => import('@/pages/orders/Orders').then(m => ({ default: m.Orders })))
const AfterSalesTools = React.lazy(() => import('@/pages/orders/AfterSalesTools').then(m => ({ default: m.AfterSalesTools })))
const Keywords = React.lazy(() => import('@/pages/keywords/Keywords').then(m => ({ default: m.Keywords })))
const About = React.lazy(() => import('@/pages/about/About').then(m => ({ default: m.About })))
const Disclaimer = React.lazy(() => import('@/pages/disclaimer/Disclaimer').then(m => ({ default: m.Disclaimer })))
const NotificationChannels = React.lazy(() => import('@/pages/notifications/NotificationChannels').then(m => ({ default: m.NotificationChannels })))
const MessageNotifications = React.lazy(() => import('@/pages/notifications/MessageNotifications').then(m => ({ default: m.MessageNotifications })))
const Settings = React.lazy(() => import('@/pages/settings/Settings').then(m => ({ default: m.Settings })))
const MessageFilters = React.lazy(() => import('@/pages/messageFilters/MessageFilters').then(m => ({ default: m.MessageFilters })))
const Feedback = React.lazy(() => import('@/pages/feedback/Feedback'))
const AdApply = React.lazy(() => import('@/pages/advertisements/AdApply'))
const Tutorial = React.lazy(() => import('@/pages/tutorial/Tutorial').then(m => ({ default: m.Tutorial })))
const ItemSearch = React.lazy(() => import('@/pages/search/ItemSearch').then(m => ({ default: m.ItemSearch })))
const Cards = React.lazy(() => import('@/pages/cards/Cards').then(m => ({ default: m.Cards })))
// 闲鱼监控
const MonitorTasks = React.lazy(() => import('@/pages/monitor/MonitorTasks').then(m => ({ default: m.MonitorTasks })))
const MonitorItems = React.lazy(() => import('@/pages/monitor/MonitorItems').then(m => ({ default: m.MonitorItems })))
const MonitorAnalysis = React.lazy(() => import('@/pages/monitor/MonitorAnalysis').then(m => ({ default: m.MonitorAnalysis })))
const MonitorLogs = React.lazy(() => import('@/pages/monitor/MonitorLogs').then(m => ({ default: m.MonitorLogs })))
// 商品搬家
const ItemMove = React.lazy(() => import('@/pages/itemMove/ItemMove').then(m => ({ default: m.ItemMove })))
// 官方推荐
const OfficialRecommendations = React.lazy(() => import('@/pages/officialRecommendations/OfficialRecommendations').then(m => ({ default: m.OfficialRecommendations })))
const PersonalSettings = React.lazy(() => import('@/pages/personalSettings/PersonalSettings').then(m => ({ default: m.PersonalSettings })))
const Blacklist = React.lazy(() => import('@/pages/blacklist/Blacklist'))
const SupplyManagement = React.lazy(() => import('@/pages/distribution/SupplyManagement').then(m => ({ default: m.SupplyManagement })))
const DockedProducts = React.lazy(() => import('@/pages/distribution/DockedProducts').then(m => ({ default: m.DockedProducts })))
const DealerManagement = React.lazy(() => import('@/pages/distribution/DealerManagement').then(m => ({ default: m.DealerManagement })))
const SubDealerManagement = React.lazy(() => import('@/pages/distribution/SubDealerManagement').then(m => ({ default: m.SubDealerManagement })))
const SourceManagement = React.lazy(() => import('@/pages/distribution/SourceManagement').then(m => ({ default: m.SourceManagement })))
const AgentOrders = React.lazy(() => import('@/pages/distribution/AgentOrders').then(m => ({ default: m.AgentOrders })))
const CardPickup = React.lazy(() => import('@/pages/distribution/CardPickup').then(m => ({ default: m.CardPickup })))

// 共享多人扫码登录
const SharedScanManager = React.lazy(() => import('@/pages/shared-scan/SharedScanManager').then(m => ({ default: m.SharedScanManager })))
const SharedScanPage = React.lazy(() => import('@/pages/shared-scan/SharedScanPage').then(m => ({ default: m.SharedScanPage })))

// 商品发布页面懒加载
const ProductMaterials = React.lazy(() => import('@/pages/product-publish/ProductMaterials').then(m => ({ default: m.ProductMaterials })))
const ProductPublish = React.lazy(() => import('@/pages/product-publish/ProductPublish').then(m => ({ default: m.ProductPublish })))
const BatchPublish = React.lazy(() => import('@/pages/product-publish/BatchPublish').then(m => ({ default: m.BatchPublish })))
const PublishAddresses = React.lazy(() => import('@/pages/product-publish/PublishAddresses').then(m => ({ default: m.PublishAddresses })))
const PublishLogs = React.lazy(() => import('@/pages/product-publish/PublishLogs').then(m => ({ default: m.PublishLogs })))

// 管理员页面懒加载
const AutoReplyLogs = React.lazy(() => import('@/pages/autoReplyLogs/AutoReplyLogs').then(m => ({ default: m.AutoReplyLogs })))
const RiskLogs = React.lazy(() => import('@/pages/riskControlLogs/RiskLogs').then(m => ({ default: m.RiskLogs })))
const ScheduledTasks = React.lazy(() => import('@/pages/localExecution/ScheduledTasks').then(m => ({ default: m.ScheduledTasks })))

// 懒加载页面的加载遮罩
function PageLoading() {
  return (
    <div className="flex items-center justify-center h-full min-h-[200px]">
      <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500"></div>
    </div>
  )
}

// 免责声明同意状态的 key
const LOCAL_CLIENT_MODE_KEY = 'runtime.is_exe_mode'
const MENU_HIDDEN_SETTING_KEY = 'navigation.hidden_menu_keys'

function isLocalClientRuntime(): boolean {
  const electronFlag = Boolean(window.xianyuElectron?.isLocalClient)
  const searchFlag = new URLSearchParams(window.location.search).get('exe') === '1'
  const storedFlag = localStorage.getItem(LOCAL_CLIENT_MODE_KEY) === 'true'
  if (electronFlag || searchFlag) {
    localStorage.setItem(LOCAL_CLIENT_MODE_KEY, 'true')
  }
  return electronFlag || searchFlag || storedFlag
}

async function mergeLocalClientMenuSettings(settings?: SystemSettings | null): Promise<SystemSettings | null> {
  const merged: SystemSettings = settings ? { ...settings } : {}
  try {
    const publicResult = await getPublicSystemSettings(cloudApiConfig())
    const publicSettings = publicResult.success ? publicResult.data : null
    if (publicSettings && Object.prototype.hasOwnProperty.call(publicSettings, MENU_HIDDEN_SETTING_KEY)) {
      merged[MENU_HIDDEN_SETTING_KEY] = publicSettings[MENU_HIDDEN_SETTING_KEY]
    }
  } catch {
    // 云端公共设置失败时保留本地设置，避免影响桌面端启动。
  }
  return Object.keys(merged).length > 0 ? merged : null
}

// Protected route wrapper（共享守卫组件 + 本地客户端定制回调）
function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const localClientRuntime = isLocalClientRuntime()

  // useCallback 稳定引用：ProtectedRouteGate 的认证 effect 依赖 onSessionReady，
  // 若每次渲染传入新函数，effect 会因 setHiddenMenuKeys 等状态更新触发的 App
  // 重渲染而反复重跑，形成 verify/disclaimer_agreed 无限请求循环（卡顿+闪屏）。
  const handleSessionReady = React.useCallback(
    async (result: VerifyTokenResult, token: string, refreshToken: string) => {
      if (!localClientRuntime || result.token_source !== 'cloud') {
        return null
      }
      setCloudAuthTokens(token, refreshToken)
      const localSession = await createLocalSession(token)
      if (!localSession.success || !localSession.token || !localSession.refresh_token || !localSession.user_id) {
        throw new Error(localSession.message || '本地登录初始化失败')
      }
      return {
        token: localSession.token,
        refreshToken: localSession.refresh_token,
        user: {
          user_id: localSession.user_id,
          username: localSession.username || '',
          is_admin: localSession.is_admin || false,
          account_limit: localSession.account_limit,
        },
      }
    },
    [localClientRuntime]
  )

  return (
    <ProtectedRouteGate
      isExeRuntime={localClientRuntime}
      onSessionReady={handleSessionReady}
      mergeSettings={localClientRuntime ? mergeLocalClientMenuSettings : undefined}
    >
      {children}
    </ProtectedRouteGate>
  )
}
function App() {
  const { setHiddenMenuKeys, setIsExeMode } = useMenuVisibilityStore()
  // 强制更新状态：本地客户端启动时检查，有热更包就弹不可关闭的弹窗
  const [hotfixRequired, setHotfixRequired] = useState(false)
  const [hotfixDescription, setHotfixDescription] = useState('')

  useEffect(() => {
    // 热更检查只在本地客户端跑：云端 admin 前端没有 hotfix 路由，检查只会报错。
    if (!IS_LOCAL_CLIENT_FRONTEND) return
    let cancelled = false
    const runHotfixCheck = async () => {
      // 本机是否已有「下载好待应用」的包——有则优先提示应用，即使云端没新版本。
      // 这一步走本地后端；老版本客户端还没有这些路由，失败不能影响下面的云端检查。
      try {
        const status = await getHotfixStatus()
        const stage = (status.data?.stage || 'idle') as HotfixStage
        if (!cancelled && ['ready', 'restarting'].includes(stage)) {
          setHotfixRequired(true)
          return
        }
      } catch {
        // 本地无热更路由（老包）或本机服务未就绪，继续走云端检查
      }

      try {
        // 上报本机版本号：云端服务端读不到客户端版本，不传会用服务端自己的版本
        // 去比对热更范围，导致永远不匹配。
        let clientVersion = ''
        try {
          const current = await getCurrentVersion()
          clientVersion = current.data?.version || ''
        } catch {
          // 取不到版本号就交给服务端兜底，不阻断更新检查
        }
        const res = await checkHotfix(clientVersion)
        if (cancelled) return
        if (res.data?.available) {
          setHotfixRequired(true)
          setHotfixDescription(res.data.description || res.message || '')
        }
      } catch {
        // 检查失败不打扰用户：网络问题不该挡住客户端启动
      }
    }
    void runHotfixCheck()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    const localClientRuntime = isLocalClientRuntime()

    initializeThemeMode()
    applyThemeSettings()
    if (localClientRuntime) {
      setIsExeMode(true)
    }

    const bootstrapTheme = async () => {
      try {
        const result = await getPublicSystemSettings()
        if (!cancelled && result.success) {
          applyThemeSettings(result.data)
          setIsExeMode(localClientRuntime || Boolean(result.data?.['runtime.is_exe_mode']))
          setHiddenMenuKeys(getHiddenMenuKeysFromSettings(result.data))
        }
      } catch {
        if (!cancelled) {
          applyThemeSettings()
          setIsExeMode(localClientRuntime)
          setHiddenMenuKeys([])
        }
      }
    }

    bootstrapTheme()

    return () => {
      cancelled = true
    }
  }, [setHiddenMenuKeys, setIsExeMode])

  return (
    <BrowserRouter>
      <Toast />
      {hotfixRequired && (
        <HotfixUpdateModal
          description={hotfixDescription}
          onClose={() => setHotfixRequired(false)}
          force
        />
      )}
      <Suspense fallback={<PageLoading />}>
        <Routes>
          {/* Public routes */}
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/get-activation" element={<GetActivation />} />
          <Route path="/renew-activation" element={<RenewActivation />} />
          <Route path="/get-local-version" element={<GetLocalVersion />} />
          {/* 兼职端扫码页面：无需登录，公开访问 */}
          <Route path="/shared-scan-page" element={IS_CLOUD_ADMIN_FRONTEND ? <Navigate to="/login" replace /> : <SharedScanPage />} />

          {/* Protected routes */}
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <MainLayout />
              </ProtectedRoute>
            }
          >
            <Route index element={<Navigate to={IS_CLOUD_ADMIN_FRONTEND ? '/settings' : '/dashboard'} replace />} />
            <Route path="dashboard" element={<Dashboard />} />
            <Route path="data-analysis/overview" element={<DataOverview />} />
            <Route path="accounts" element={<Accounts />} />
            <Route path="accounts/shared-scan" element={<SharedScanManager />} />
            <Route path="items" element={<Items />} />
            <Route path="orders" element={<Orders />} />
            <Route path="after-sales-tools" element={<AfterSalesTools />} />
            <Route path="keywords" element={<Keywords />} />
            <Route path="message-logs" element={<AutoReplyLogs />} />
            <Route path="account-login-logs" element={<Navigate to="/admin/account-login-logs" replace />} />
            <Route path="risk-logs" element={<RiskLogs />} />
            <Route path="message-filters" element={<MessageFilters />} />
            {/* 在线聊天由 MainLayout 直接渲染以实现 KeepAlive，此处仅保留路由占位 */}
            <Route path="online-chat-new" element={<></>} />
            <Route path="notification-channels" element={<NotificationChannels />} />
            <Route path="message-notifications" element={<MessageNotifications />} />
            <Route path="feedback" element={<Feedback />} />
            <Route path="ad-apply" element={<AdApply />} />
            <Route path="item-search" element={<ItemSearch />} />
            <Route path="cards" element={<Cards />} />
            <Route path="distribution/supply" element={<SupplyManagement />} />
            <Route path="distribution/card-pickup" element={<CardPickup />} />
            <Route path="distribution/docked" element={<DockedProducts />} />
            <Route path="distribution/dealers" element={<DealerManagement />} />
            <Route path="distribution/sub-dealers" element={<SubDealerManagement />} />
            <Route path="distribution/sources" element={<SourceManagement />} />
            <Route path="distribution/agent-orders" element={<AgentOrders />} />
            {/* 商品发布 */}
            <Route path="product-publish/materials" element={<ProductMaterials />} />
            <Route path="product-publish/single" element={<ProductPublish />} />
            <Route path="product-publish/batch" element={<BatchPublish />} />
            <Route path="product-publish/addresses" element={<PublishAddresses />} />
            <Route path="product-publish/logs" element={<PublishLogs />} />
            {/* 闲鱼监控 */}
            <Route path="monitor/tasks" element={<MonitorTasks />} />
            <Route path="monitor/items" element={<MonitorItems />} />
            <Route path="monitor/analysis" element={<MonitorAnalysis />} />
            <Route path="monitor/logs" element={<MonitorLogs />} />
            <Route path="item-move" element={<ItemMove />} />
            <Route path="official-recommendations" element={<OfficialRecommendations />} />
            <Route path="personal-settings" element={<PersonalSettings />} />
            <Route path="blacklist" element={<Blacklist />} />
            <Route path="local-settings" element={<Settings />} />
            <Route path="local-scheduled-tasks" element={<ScheduledTasks />} />
            {/* 共享多人扫码登录管理端 */}
            <Route path="shared-scan" element={<Navigate to="/accounts/shared-scan" replace />} />
            <Route path="disclaimer" element={<Disclaimer />} />
            <Route path="about" element={<About />} />
            <Route path="tutorial" element={<Tutorial />} />

            {/* Admin routes：local 构建下 AdminRoutesLazy 为 null（编译期折叠），admin 页面 chunk 整体摇出。
                （EXE 运行时本就经 isExeMode 门禁隐藏/拦截这些页面，行为不变；
                 云端 navigation.hidden_menu_keys 开关只作用于用户菜单，不受影响。） */}
            {AdminRoutesLazy && <AdminRoutesLazy />}
          </Route>

          {/* Catch all */}
          <Route path="*" element={<Navigate to={IS_CLOUD_ADMIN_FRONTEND ? '/settings' : '/dashboard'} replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}

export default App
