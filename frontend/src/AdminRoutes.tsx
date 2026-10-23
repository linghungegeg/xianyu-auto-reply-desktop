/**
 * 管理端路由段（App.tsx 条件懒加载：local 构建编译期剔除，不打包 admin 页面）
 *
 * 背景：admin 页面的 React.lazy 常量若放在 App.tsx 顶层，rollup 因 React.lazy()
 * 调用被视为有副作用而保留其动态 import，导致 local 构建仍产出 admin chunk。
 * 故将 admin 路由整体收敛到本模块，App.tsx 以「编译期常量折叠的条件懒加载」
 * 引用：IS_LOCAL_CLIENT_FRONTEND 为 true 时 import('./AdminRoutes') 被整体摇除。
 */
import React from 'react'
import { Navigate, Route } from 'react-router-dom'

const Users = React.lazy(() => import('@/pages/admin/Users').then(m => ({ default: m.Users })))
const Logs = React.lazy(() => import('@/pages/admin/Logs').then(m => ({ default: m.Logs })))
const AccountLoginLogs = React.lazy(() => import('@/pages/admin/AccountLoginLogs').then(m => ({ default: m.AccountLoginLogs })))
const DbBackupLogs = React.lazy(() => import('@/pages/admin/DbBackupLogs').then(m => ({ default: m.DbBackupLogs })))
const DataManagement = React.lazy(() => import('@/pages/admin/DataManagement').then(m => ({ default: m.DataManagement })))
const ActivationCards = React.lazy(() => import('@/pages/admin/ActivationCards').then(m => ({ default: m.ActivationCards })))
const WithdrawManagement = React.lazy(() => import('@/pages/admin/WithdrawManagement').then(m => ({ default: m.WithdrawManagement })))
const Announcements = React.lazy(() => import('@/pages/announcements/Announcements').then(m => ({ default: m.Announcements })))
const OfficialRecommendationsAdmin = React.lazy(() => import('@/pages/admin/OfficialRecommendationsAdmin').then(m => ({ default: m.OfficialRecommendationsAdmin })))
const PopupAnnouncements = React.lazy(() => import('@/pages/announcements/PopupAnnouncements').then(m => ({ default: m.PopupAnnouncements })))
const AdManage = React.lazy(() => import('@/pages/advertisements/AdManage'))

const Settings = React.lazy(() => import('@/pages/settings/Settings').then(m => ({ default: m.Settings })))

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

export function AdminRoutes() {
  return (
    <>
      <Route path="settings" element={<Settings />} />
      <Route path="admin/activation-cards" element={<ActivationCards />} />
      <Route path="admin/withdrawals" element={<WithdrawManagement />} />
      <Route path="admin/users" element={<Users />} />
      <Route path="admin/logs" element={<Logs />} />
      <Route path="admin/account-login-logs" element={<AccountLoginLogs />} />
      <Route path="admin/db-backup-logs" element={<DbBackupLogs />} />
      <Route path="admin/auto-reply-logs" element={<Navigate to="/message-logs" replace />} />
      <Route path="admin/risk-logs" element={<Navigate to="/risk-logs" replace />} />
      <Route path="admin/data" element={<DataManagement />} />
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
    </>
  )
}

export default AdminRoutes
