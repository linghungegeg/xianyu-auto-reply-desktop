import type React from 'react'
import {
  AlertTriangle,
  Ban,
  BarChart3,
  Bell,
  BellOff,
  BookOpen,
  CalendarClock,
  CreditCard,
  Database,
  FileText,
  Filter,
  Flower2,
  Image,
  Info,
  Key,
  Layers,
  LayoutDashboard,
  LineChart,
  Link2,
  LogIn,
  MapPin,
  Megaphone,
  MessageCircle,
  MessageSquare,
  MessageSquarePlus,
  Package,
  PackageCheck,
  PackageSearch,
  Radar,
  Repeat,
  ScrollText,
  Send,
  Settings,
  Shield,
  ShoppingCart,
  Star,
  Store,
  Tags,
  Ticket,
  UserCog,
  Users,
  Wallet,
  CircleDollarSign,
} from 'lucide-react'

export interface NavItem {
  key: string
  icon: React.ElementType
  label: string
  path: string
  adminOnly?: boolean
  localOnly?: boolean
}

export interface NavGroup {
  key: string
  icon: React.ElementType
  label: string
  adminOnly?: boolean
  localOnly?: boolean
  children: NavItem[]
}

export type NavEntry = NavItem | NavGroup

export interface FirstLevelMenuOption {
  key: string
  label: string
}

export const HIDDEN_MENU_SETTING_KEY = 'navigation.hidden_menu_keys'
export const EXE_FORCED_HIDDEN_MENU_KEYS = [
  'product-monitor',
  'goofish-scheduled-crawler',
] as const
export const APP_RUNTIME_MODE = import.meta.env.VITE_APP_RUNTIME_MODE || 'full'
export const IS_CLOUD_ADMIN_FRONTEND = APP_RUNTIME_MODE === 'cloud-admin'

const EXE_BLOCKED_PATH_PREFIXES = ['/accounts/shared-scan', '/shared-scan']
const CLOUD_ADMIN_FALLBACK_PATH = '/settings'
const CLOUD_ADMIN_NON_ADMIN_FALLBACK_PATH = '/login'
const CLOUD_ADMIN_ALLOWED_MENU_KEYS = new Set([
  'settings',
  'admin-users',
  'admin-activation-cards',
  'admin-logs',
  'admin-system-logs',
  'admin-account-login-logs',
  'admin-risk-logs',
  'admin-redelivery-batches',
  'admin-rate-batches',
  'admin-polish-batches',
  'admin-login-renew-batches',
  'admin-token-renewal-batches',
  'admin-cookies-refresh-batches',
  'admin-api-cookie-renew-batches',
  'admin-close-notice-batches',
  'admin-red-flower-batches',
  'admin-db-backup-logs',
  'admin-announcements',
  'admin-official-recommendations',
  'admin-advertising',
  'admin-ad-manage',
  'admin-popup-announcements',
  'admin-fund-flows',
  'admin-withdrawals',
])
const CLOUD_ADMIN_ALLOWED_BOTTOM_MENU_KEYS = new Set<string>(['tutorial', 'feedback', 'ad-apply', 'disclaimer', 'about'])
const CLOUD_ADMIN_ALLOWED_PATH_PREFIXES = [
  '/settings',
  '/admin/users',
  '/admin/activation-cards',
  '/admin/logs',
  '/admin/redelivery-batches',
  '/admin/account-login-logs',
  '/admin/risk-logs',
  '/admin/rate-batches',
  '/admin/polish-batches',
  '/admin/login-renew-batches',
  '/admin/token-renewal-batches',
  '/admin/cookies-refresh-batches',
  '/admin/api-cookie-renew-batches',
  '/admin/close-notice-batches',
  '/admin/red-flower-batches',
  '/admin/db-backup-logs',
  '/admin/announcements',
  '/admin/official-recommendations',
  '/admin/ad-manage',
  '/admin/popup-announcements',
  '/admin/fund-flows',
  '/admin/withdrawals',
  '/feedback',
  '/disclaimer',
  '/tutorial',
  '/ad-apply',
  '/about',
]

export function isNavGroup(entry: NavEntry): entry is NavGroup {
  return 'children' in entry
}

export const mainNavItems: NavEntry[] = [
  { key: 'dashboard', icon: LayoutDashboard, label: '仪表盘', path: '/dashboard' },
  {
    key: 'data-analysis',
    icon: BarChart3,
    label: '数据分析',
    children: [
      { key: 'data-overview', icon: LineChart, label: '数据总览', path: '/data-analysis/overview' },
    ],
  },
  { key: 'accounts', icon: Users, label: '账号管理', path: '/accounts' },
  { key: 'online-chat-new', icon: MessageSquare, label: '在线聊天', path: '/online-chat-new' },
  { key: 'items', icon: Package, label: '商品管理', path: '/items' },
  { key: 'cards', icon: Ticket, label: '卡券管理', path: '/cards' },
  { key: 'orders', icon: ShoppingCart, label: '订单管理', path: '/orders' },
  {
    key: 'distribution',
    icon: PackageSearch,
    label: '分销管理',
    children: [
      { key: 'distribution-sources', icon: Link2, label: '货源管理', path: '/distribution/sources' },
      { key: 'distribution-supply', icon: PackageSearch, label: '货源广场', path: '/distribution/supply' },
      { key: 'distribution-card-pickup', icon: Ticket, label: '分销卡券', path: '/distribution/card-pickup' },
      { key: 'distribution-docked', icon: PackageCheck, label: '对接的商品', path: '/distribution/docked' },
      { key: 'distribution-agent-orders', icon: ShoppingCart, label: '代理订单', path: '/distribution/agent-orders' },
      { key: 'distribution-dealers', icon: Users, label: '分销商管理', path: '/distribution/dealers' },
      { key: 'distribution-sub-dealers', icon: Users, label: '下级分销商', path: '/distribution/sub-dealers' },
    ],
  },
  {
    key: 'product-publish',
    icon: Store,
    label: '商品发布',
    children: [
      { key: 'product-publish-materials', icon: Image, label: '素材库', path: '/product-publish/materials' },
      { key: 'product-publish-single', icon: Send, label: '单品发布', path: '/product-publish/single' },
      { key: 'product-publish-batch', icon: Layers, label: '批量发布', path: '/product-publish/batch' },
      { key: 'product-publish-addresses', icon: MapPin, label: '地址库', path: '/product-publish/addresses' },
      { key: 'product-publish-logs', icon: ScrollText, label: '发布日志', path: '/product-publish/logs' },
    ],
  },
  {
    key: 'product-monitor',
    icon: Radar,
    label: '商品监控',
    children: [
      { key: 'product-monitor-overview', icon: LayoutDashboard, label: '监控总览', path: '/product-monitor/overview' },
      { key: 'product-monitor-categories', icon: Tags, label: '监控分类', path: '/product-monitor/categories' },
      { key: 'product-monitor-listing', icon: PackageSearch, label: '商品监控', path: '/product-monitor/listing' },
      { key: 'product-monitor-logs', icon: ScrollText, label: '监控日志', path: '/product-monitor/logs' },
      { key: 'product-monitor-items', icon: Package, label: '采集商品', path: '/product-monitor/items' },
      { key: 'product-monitor-order-fallback', icon: ShoppingCart, label: '下单账号', path: '/product-monitor/order-fallback-accounts' },
      { key: 'product-monitor-collect-fallback', icon: Users, label: '采集账号', path: '/product-monitor/collect-fallback-accounts' },
    ],
  },
  { key: 'goofish-scheduled-crawler', icon: Radar, label: '闲鱼采集监控', path: '/goofish-scheduled-crawler' },
  { key: 'keywords', icon: MessageSquare, label: '自动回复', path: '/keywords' },
  { key: 'message-logs', icon: ScrollText, label: '消息日志', path: '/message-logs' },
  { key: 'risk-logs', icon: Shield, label: '风控日志', path: '/risk-logs' },
  { key: 'message-filters', icon: Filter, label: '消息过滤', path: '/message-filters' },
  { key: 'notification-channels', icon: Bell, label: '通知渠道', path: '/notification-channels' },
  { key: 'message-notifications', icon: MessageCircle, label: '消息通知', path: '/message-notifications' },
  { key: 'blacklist', icon: Ban, label: '黑名单管理', path: '/blacklist' },
  { key: 'local-settings', icon: Settings, label: '运行设置', path: '/local-settings', localOnly: true },
  { key: 'local-scheduled-tasks', icon: CalendarClock, label: '执行任务', path: '/local-scheduled-tasks', localOnly: true },
  { key: 'personal-settings', icon: UserCog, label: '个人设置', path: '/personal-settings' },
]

export const adminNavItems: NavEntry[] = [
  { key: 'admin-users', icon: UserCog, label: '用户管理', path: '/admin/users', adminOnly: true },
  { key: 'admin-activation-cards', icon: CreditCard, label: '卡密激活', path: '/admin/activation-cards', adminOnly: true },
  { key: 'admin-announcements', icon: Megaphone, label: '公告管理', path: '/admin/announcements', adminOnly: true },
  { key: 'admin-official-recommendations', icon: Star, label: '官方推荐', path: '/admin/official-recommendations', adminOnly: true },
  {
    key: 'admin-advertising',
    icon: Image,
    label: '广告',
    adminOnly: true,
    children: [
      { key: 'admin-ad-manage', icon: Image, label: '广告管理', path: '/admin/ad-manage', adminOnly: true },
      { key: 'admin-popup-announcements', icon: Megaphone, label: '弹窗公告', path: '/admin/popup-announcements', adminOnly: true },
    ],
  },
  { key: 'admin-fund-flows', icon: Wallet, label: '资金流水', path: '/admin/fund-flows', adminOnly: true },
  { key: 'admin-withdrawals', icon: CircleDollarSign, label: '提现管理', path: '/admin/withdrawals', adminOnly: true },
  {
    key: 'admin-logs',
    icon: ScrollText,
    label: '日志管理',
    adminOnly: true,
    children: [
      { key: 'admin-system-logs', icon: FileText, label: '系统日志', path: '/admin/logs', adminOnly: true },
      { key: 'admin-redelivery-batches', icon: Repeat, label: '补发货日志', path: '/admin/redelivery-batches', adminOnly: true },
      { key: 'admin-account-login-logs', icon: LogIn, label: '账号登录日志', path: '/admin/account-login-logs', adminOnly: true },
      { key: 'admin-risk-logs', icon: Shield, label: '风控日志', path: '/admin/risk-logs', adminOnly: true },
      { key: 'admin-rate-batches', icon: Star, label: '补评价日志', path: '/admin/rate-batches', adminOnly: true },
      { key: 'admin-polish-batches', icon: Star, label: '擦亮日志', path: '/admin/polish-batches', adminOnly: true },
      { key: 'admin-login-renew-batches', icon: Key, label: '登录续期日志', path: '/admin/login-renew-batches', adminOnly: true },
      { key: 'admin-token-renewal-batches', icon: Key, label: 'Token续期日志', path: '/admin/token-renewal-batches', adminOnly: true },
      { key: 'admin-cookies-refresh-batches', icon: Key, label: 'COOKIES刷新日志', path: '/admin/cookies-refresh-batches', adminOnly: true },
      { key: 'admin-api-cookie-renew-batches', icon: Key, label: '接口续期Cookies日志', path: '/admin/api-cookie-renew-batches', adminOnly: true },
      { key: 'admin-close-notice-batches', icon: BellOff, label: '消息通知关闭日志', path: '/admin/close-notice-batches', adminOnly: true },
      { key: 'admin-red-flower-batches', icon: Flower2, label: '求小红花日志', path: '/admin/red-flower-batches', adminOnly: true },
      { key: 'admin-db-backup-logs', icon: Database, label: '数据库备份日志', path: '/admin/db-backup-logs', adminOnly: true },
    ],
  },
  { key: 'settings', icon: Settings, label: '系统设置', path: '/settings', adminOnly: true },
]

export const bottomNavItems: NavItem[] = [
  { key: 'tutorial', icon: BookOpen, label: '使用教程', path: '/tutorial' },
  { key: 'feedback', icon: MessageSquarePlus, label: '意见反馈', path: '/feedback' },
  { key: 'ad-apply', icon: Image, label: '广告申请', path: '/ad-apply' },
  { key: 'disclaimer', icon: AlertTriangle, label: '免责声明', path: '/disclaimer' },
  { key: 'about', icon: Info, label: '关于', path: '/about' },
]

const hideableFirstLevelMenuOptions: FirstLevelMenuOption[] = [...mainNavItems, ...bottomNavItems]
  .filter((entry) => !('adminOnly' in entry && entry.adminOnly))
  .map((entry) => ({ key: entry.key, label: entry.label }))

function matchesPath(currentPath: string, targetPath: string): boolean {
  return currentPath === targetPath || currentPath.startsWith(`${targetPath}/`)
}

export function getExeForcedHiddenMenuKeys(isExeMode: boolean): string[] {
  return isExeMode ? Array.from(EXE_FORCED_HIDDEN_MENU_KEYS) : []
}

function isExeBlockedPath(path: string, isExeMode: boolean): boolean {
  if (!isExeMode) {
    return false
  }
  return EXE_BLOCKED_PATH_PREFIXES.some((targetPath) => matchesPath(path, targetPath))
}

export function getHideableFirstLevelMenuOptions(excludedMenuKeys: string[] = []): FirstLevelMenuOption[] {
  return hideableFirstLevelMenuOptions.filter((option) => (
    !excludedMenuKeys.includes(option.key)
    && !EXE_FORCED_HIDDEN_MENU_KEYS.includes(option.key as typeof EXE_FORCED_HIDDEN_MENU_KEYS[number])
  ))
}

export function getVisibleNavEntries(entries: NavEntry[], hiddenMenuKeys: string[], isAdmin: boolean, isExeMode: boolean = false): NavEntry[] {
  const forcedHiddenMenuKeys = getExeForcedHiddenMenuKeys(isExeMode)
  const visibleEntries: NavEntry[] = []

  for (const entry of entries) {
    if (IS_CLOUD_ADMIN_FRONTEND && !CLOUD_ADMIN_ALLOWED_MENU_KEYS.has(entry.key)) {
      continue
    }
    if (entry.localOnly && !isExeMode) {
      continue
    }
    if (forcedHiddenMenuKeys.includes(entry.key)) {
      continue
    }
    if (entry.adminOnly && (isExeMode || !isAdmin)) {
      continue
    }
    // 云端 hidden_menu_keys 开关对管理员同样生效（admin 设置的隐藏菜单在 admin 端与客户端一致）
    if (hiddenMenuKeys.includes(entry.key)) {
      continue
    }

    if (IS_CLOUD_ADMIN_FRONTEND && isNavGroup(entry)) {
      const children = entry.children.filter((child) => CLOUD_ADMIN_ALLOWED_MENU_KEYS.has(child.key))
      if (children.length === 0) {
        continue
      }
      visibleEntries.push({ ...entry, children })
      continue
    }

    visibleEntries.push(entry)
  }

  return visibleEntries
}

export function getVisibleBottomNavItems(items: NavItem[], hiddenMenuKeys: string[], _isAdmin: boolean, isExeMode: boolean = false): NavItem[] {
  // 「其他」分区菜单无论激活前后/是否管理员，一律以云端 navigation.hidden_menu_keys 开关为准
  const forcedHiddenMenuKeys = getExeForcedHiddenMenuKeys(isExeMode)
  const modeFilteredItems = IS_CLOUD_ADMIN_FRONTEND
    ? items.filter((item) => CLOUD_ADMIN_ALLOWED_BOTTOM_MENU_KEYS.has(item.key))
    : items
  return modeFilteredItems.filter((item) => !hiddenMenuKeys.includes(item.key) && !forcedHiddenMenuKeys.includes(item.key))
}

const routeParentKeyMap: Record<string, string> = {
  '/accounts/shared-scan': 'accounts',
  '/shared-scan': 'accounts',
}

function getRouteParentEntry(path: string): NavEntry | NavItem | null {
  const parentKey = Object.entries(routeParentKeyMap).find(([routePath]) => matchesPath(path, routePath))?.[1]
  if (!parentKey) {
    return null
  }

  const allEntries: Array<NavEntry | NavItem> = [...mainNavItems, ...adminNavItems, ...bottomNavItems]
  return allEntries.find((entry) => entry.key === parentKey) || null
}

export function getTopLevelMenuEntryByPath(path: string): NavEntry | NavItem | null {
  const routeParentEntry = getRouteParentEntry(path)
  if (routeParentEntry) {
    return routeParentEntry
  }

  const allEntries: NavEntry[] = [...mainNavItems, ...adminNavItems]
  for (const entry of allEntries) {
    if (isNavGroup(entry)) {
      if (entry.children.some((child) => matchesPath(path, child.path))) {
        return entry
      }
      continue
    }
    if (matchesPath(path, entry.path)) {
      return entry
    }
  }

  for (const item of bottomNavItems) {
    if (matchesPath(path, item.path)) {
      return item
    }
  }

  return null
}

export function findTopLevelMenuKeyByPath(path: string): string | null {
  return getTopLevelMenuEntryByPath(path)?.key || null
}

export function isPathBlockedForUser(path: string, hiddenMenuKeys: string[], isAdmin: boolean, isExeMode: boolean = false): boolean {
  if (isExeBlockedPath(path, isExeMode)) {
    return true
  }

  if (IS_CLOUD_ADMIN_FRONTEND) {
    if (!isAdmin || !CLOUD_ADMIN_ALLOWED_PATH_PREFIXES.some((targetPath) => matchesPath(path, targetPath))) {
      return true
    }
    // 云端 hidden_menu_keys 开关对管理员同样生效：被隐藏的菜单直接输 URL 也不能访问
    const hiddenEntry = getTopLevelMenuEntryByPath(path)
    if (hiddenEntry && hiddenMenuKeys.includes(hiddenEntry.key)) {
      return true
    }
    return false
  }

  const topLevelEntry = getTopLevelMenuEntryByPath(path)
  if (!topLevelEntry) {
    return false
  }

  const forcedHiddenMenuKeys = getExeForcedHiddenMenuKeys(isExeMode)
  if (topLevelEntry.localOnly && !isExeMode) {
    return true
  }
  if (forcedHiddenMenuKeys.includes(topLevelEntry.key)) {
    return true
  }

  if (topLevelEntry.adminOnly && (isExeMode || !isAdmin)) {
    return true
  }

  // 云端 hidden_menu_keys 开关对管理员同样生效（admin 与客户端一致的隐藏/拦截语义）
  return hiddenMenuKeys.includes(topLevelEntry.key)
}

export function getMenuAccessFallbackPath(hiddenMenuKeys: string[], isAdmin: boolean, isExeMode: boolean = false): string {
  if (IS_CLOUD_ADMIN_FRONTEND) {
    return isAdmin ? CLOUD_ADMIN_FALLBACK_PATH : CLOUD_ADMIN_NON_ADMIN_FALLBACK_PATH
  }

  if (isAdmin && !isExeMode) {
    return '/dashboard'
  }

  const visibleMain = getVisibleNavEntries(mainNavItems, hiddenMenuKeys, isAdmin, isExeMode)[0]
  if (visibleMain) {
    if (isNavGroup(visibleMain)) {
      return visibleMain.children[0]?.path || '/dashboard'
    }
    return visibleMain.path
  }

  const visibleBottom = getVisibleBottomNavItems(bottomNavItems, hiddenMenuKeys, isAdmin, isExeMode)[0]
  return visibleBottom?.path || '/dashboard'
}
