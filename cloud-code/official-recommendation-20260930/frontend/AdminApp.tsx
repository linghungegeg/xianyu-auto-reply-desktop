import React, { Suspense, useEffect } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AdminMainLayout } from '@/components/layout/AdminMainLayout'
import { Toast } from '@/components/common/Toast'
import { ProtectedRouteGate } from '@/components/auth/ProtectedRouteGate'
import { getPublicSystemSettings } from '@/api/settings'
import { useMenuVisibilityStore } from '@/store/menuVisibilityStore'
import { applyThemeSettings, initializeThemeMode } from '@/utils/theme'

import { Login } from '@/pages/auth/Login'
import { Register } from '@/pages/auth/Register'
import { ForgotPassword } from '@/pages/auth/ForgotPassword'
import { GetActivation } from '@/pages/auth/GetActivation'
import { GetLocalVersion } from '@/pages/auth/GetLocalVersion'

const Settings = React.lazy(() => import('@/pages/settings/Settings').then(m => ({ default: m.Settings })))
const ActivationCards = React.lazy(() => import('@/pages/admin/ActivationCards').then(m => ({ default: m.ActivationCards })))
const Feedback = React.lazy(() => import('@/pages/feedback/Feedback'))
const Disclaimer = React.lazy(() => import('@/pages/disclaimer/Disclaimer').then(m => ({ default: m.Disclaimer })))
const Tutorial = React.lazy(() => import('@/pages/tutorial/Tutorial').then(m => ({ default: m.Tutorial })))
const AdApply = React.lazy(() => import('@/pages/advertisements/AdApply'))
const About = React.lazy(() => import('@/pages/about/About').then(m => ({ default: m.About })))
const Users = React.lazy(() => import('@/pages/admin/Users').then(m => ({ default: m.Users })))
const Logs = React.lazy(() => import('@/pages/admin/Logs').then(m => ({ default: m.Logs })))
const AccountLoginLogs = React.lazy(() => import('@/pages/admin/AccountLoginLogs').then(m => ({ default: m.AccountLoginLogs })))
const RiskLogs = React.lazy(() => import('@/pages/riskControlLogs/RiskLogs').then(m => ({ default: m.RiskLogs })))
const DbBackupLogs = React.lazy(() => import('@/pages/admin/DbBackupLogs').then(m => ({ default: m.DbBackupLogs })))
const FundFlows = React.lazy(() => import('@/pages/distribution/FundFlows').then(m => ({ default: m.FundFlows })))
const WithdrawManagement = React.lazy(() => import('@/pages/admin/WithdrawManagement').then(m => ({ default: m.WithdrawManagement })))
const RedeliveryBatches = React.lazy(() => import('@/pages/redeliveryLogs/RedeliveryBatches').then(m => ({ default: m.RedeliveryBatches })))
const RedeliveryBatchDetailPage = React.lazy(() => import('@/pages/redeliveryLogs/RedeliveryBatchDetail').then(m => ({ default: m.RedeliveryBatchDetailPage })))
const RateBatches = React.lazy(() => import('@/pages/rateLogs/RateBatches').then(m => ({ default: m.RateBatches })))
const RateBatchDetailPage = React.lazy(() => import('@/pages/rateLogs/RateBatchDetail').then(m => ({ default: m.RateBatchDetailPage })))
const PolishBatches = React.lazy(() => import('@/pages/polishLogs/PolishBatches').then(m => ({ default: m.PolishBatches })))
const PolishBatchDetailPage = React.lazy(() => import('@/pages/polishLogs/PolishBatchDetail').then(m => ({ default: m.PolishBatchDetailPage })))
const LoginRenewBatches = React.lazy(() => import('@/pages/loginRenewLogs/LoginRenewBatches').then(m => ({ default: m.LoginRenewBatches })))
const LoginRenewBatchDetailPage = React.lazy(() => import('@/pages/loginRenewLogs/LoginRenewBatchDetail').then(m => ({ default: m.LoginRenewBatchDetailPage })))
const TokenRenewalBatches = React.lazy(() => import('@/pages/tokenRenewalLogs/TokenRenewalBatches').then(m => ({ default: m.TokenRenewalBatches })))
const TokenRenewalBatchDetailPage = React.lazy(() => import('@/pages/tokenRenewalLogs/TokenRenewalBatchDetail').then(m => ({ default: m.TokenRenewalBatchDetailPage })))
const CookiesRefreshBatches = React.lazy(() => import('@/pages/cookiesRefreshLogs/CookiesRefreshBatches').then(m => ({ default: m.CookiesRefreshBatches })))
const CookiesRefreshBatchDetailPage = React.lazy(() => import('@/pages/cookiesRefreshLogs/CookiesRefreshBatchDetail').then(m => ({ default: m.CookiesRefreshBatchDetailPage })))
const ApiCookieRenewBatches = React.lazy(() => import('@/pages/apiCookieRenewLogs/ApiCookieRenewBatches').then(m => ({ default: m.ApiCookieRenewBatches })))
const ApiCookieRenewBatchDetailPage = React.lazy(() => import('@/pages/apiCookieRenewLogs/ApiCookieRenewBatchDetail').then(m => ({ default: m.ApiCookieRenewBatchDetailPage })))
const CloseNoticeBatches = React.lazy(() => import('@/pages/closeNoticeLogs/CloseNoticeBatches').then(m => ({ default: m.CloseNoticeBatches })))
const CloseNoticeBatchDetailPage = React.lazy(() => import('@/pages/closeNoticeLogs/CloseNoticeBatchDetail').then(m => ({ default: m.CloseNoticeBatchDetailPage })))
const RedFlowerBatches = React.lazy(() => import('@/pages/redFlowerLogs/RedFlowerBatches').then(m => ({ default: m.RedFlowerBatches })))
const RedFlowerBatchDetailPage = React.lazy(() => import('@/pages/redFlowerLogs/RedFlowerBatchDetail').then(m => ({ default: m.RedFlowerBatchDetailPage })))
const Announcements = React.lazy(() => import('@/pages/announcements/Announcements').then(m => ({ default: m.Announcements })))
const AdManage = React.lazy(() => import('@/pages/advertisements/AdManage'))
const OfficialRecommendationsAdmin = React.lazy(() => import('@/pages/admin/OfficialRecommendationsAdmin').then(m => ({ default: m.OfficialRecommendationsAdmin })))
const PopupAnnouncements = React.lazy(() => import('@/pages/announcements/PopupAnnouncements').then(m => ({ default: m.PopupAnnouncements })))

function PageLoading() {
  return (
    <div className="flex items-center justify-center h-full min-h-[200px]">
      <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500"></div>
    </div>
  )
}


function ProtectedAdminRoute({ children }: { children: React.ReactNode }) {
  return (
    <ProtectedRouteGate requireAdmin>
      {children}
    </ProtectedRouteGate>
  )
}
function AdminApp() {
  const { setIsExeMode } = useMenuVisibilityStore()

  useEffect(() => {
    let cancelled = false

    initializeThemeMode()
    applyThemeSettings()
    setIsExeMode(false)

    const bootstrapTheme = async () => {
      try {
        const result = await getPublicSystemSettings()
        if (!cancelled && result.success) {
          applyThemeSettings(result.data)
        }
      } catch {
        if (!cancelled) {
          applyThemeSettings()
        }
      }
    }

    bootstrapTheme()

    return () => {
      cancelled = true
    }
  }, [setIsExeMode])

  return (
    <BrowserRouter>
      <Toast />
      <Suspense fallback={<PageLoading />}>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/get-activation" element={<GetActivation />} />
          <Route path="/get-local-version" element={<GetLocalVersion />} />
          <Route path="/shared-scan-page" element={<Navigate to="/login" replace />} />

          <Route
            path="/"
            element={
              <ProtectedAdminRoute>
                <AdminMainLayout />
              </ProtectedAdminRoute>
            }
          >
            <Route index element={<Navigate to="/settings" replace />} />
            <Route path="settings" element={<Settings />} />
            <Route path="admin/activation-cards" element={<ActivationCards />} />
            <Route path="feedback" element={<Feedback />} />
            <Route path="disclaimer" element={<Disclaimer />} />
            <Route path="tutorial" element={<Tutorial />} />
            <Route path="ad-apply" element={<AdApply />} />
            <Route path="about" element={<About />} />
            <Route path="admin/users" element={<Users />} />
            <Route path="admin/logs" element={<Logs />} />
            <Route path="admin/account-login-logs" element={<AccountLoginLogs />} />
            <Route path="admin/risk-logs" element={<RiskLogs />} />
            <Route path="admin/db-backup-logs" element={<DbBackupLogs />} />
            <Route path="admin/redelivery-batches" element={<RedeliveryBatches />} />
            <Route path="admin/redelivery-batches/:batchId" element={<RedeliveryBatchDetailPage />} />
            <Route path="admin/rate-batches" element={<RateBatches />} />
            <Route path="admin/rate-batches/:batchId" element={<RateBatchDetailPage />} />
            <Route path="admin/polish-batches" element={<PolishBatches />} />
            <Route path="admin/polish-batches/:batchId" element={<PolishBatchDetailPage />} />
            <Route path="admin/login-renew-batches" element={<LoginRenewBatches />} />
            <Route path="admin/login-renew-batches/:batchId" element={<LoginRenewBatchDetailPage />} />
            <Route path="admin/token-renewal-batches" element={<TokenRenewalBatches />} />
            <Route path="admin/token-renewal-batches/:batchId" element={<TokenRenewalBatchDetailPage />} />
            <Route path="admin/cookies-refresh-batches" element={<CookiesRefreshBatches />} />
            <Route path="admin/cookies-refresh-batches/:batchId" element={<CookiesRefreshBatchDetailPage />} />
            <Route path="admin/api-cookie-renew-batches" element={<ApiCookieRenewBatches />} />
            <Route path="admin/api-cookie-renew-batches/:batchId" element={<ApiCookieRenewBatchDetailPage />} />
            <Route path="admin/close-notice-batches" element={<CloseNoticeBatches />} />
            <Route path="admin/close-notice-batches/:batchId" element={<CloseNoticeBatchDetailPage />} />
            <Route path="admin/red-flower-batches" element={<RedFlowerBatches />} />
            <Route path="admin/red-flower-batches/:batchId" element={<RedFlowerBatchDetailPage />} />
            <Route path="admin/announcements" element={<Announcements />} />
            <Route path="admin/official-recommendations" element={<OfficialRecommendationsAdmin />} />
            <Route path="admin/ad-manage" element={<AdManage />} />
            <Route path="admin/popup-announcements" element={<PopupAnnouncements />} />
            <Route path="admin/fund-flows" element={<FundFlows />} />
            <Route path="admin/withdrawals" element={<WithdrawManagement />} />
          </Route>

          <Route path="*" element={<Navigate to="/settings" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}

export default AdminApp
