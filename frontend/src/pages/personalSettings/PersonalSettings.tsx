/**
 * 个人设置页面
 * 
 * 功能：
 * 1. 显示和编辑个人余额
 * 2. 修改登录密码
 * 3. 后续可扩展更多个人设置项
 */
import { useState, useEffect, useRef } from 'react'
import { User, RefreshCw, Wallet, Plus, Key, Link2, Copy, RotateCcw, Save, Package, X, ScrollText, ArrowUpFromLine, CreditCard, CalendarClock, ShoppingCart, Bot, Loader2, Cloud } from 'lucide-react'
import { getUserSettings, getCloudUserSetting, updateUserSetting, updateCloudUserSetting, createCardSecretKey, changePassword, getDockCode, resetDockCode, getSecretKey, resetSecretKey, getSystemSettings, getCloudSystemSettings, getCurrentUserProfile } from '@/api/settings'
import { ACTIVATION_CARD_PERIOD_OPTIONS, getActivationCardProducts, getActivationStatus, purchaseActivationCard, rebindActivationMachine, redeemActivationCard, claimClientActivationCard, type ActivationCardProduct, type ActivationCardPurchaseResult, type ActivationPeriodType } from '@/api/activation'
import { createWithdraw, getSettlementRecords, type SettlementRecord } from '@/api/payment'
import {
  AI_PROVIDER_DEFAULT_BASE_URLS,
  AI_PROVIDER_OPTIONS,
  fetchAIModels,
  getUserAISettings,
  testAIProviderConnectionStream,
  testUserAIConnectionStream,
  updateUserAISettings,
  type AIModelOption,
  type AIProviderType,
} from '@/api/accounts'
import { useUIStore } from '@/store/uiStore'
import { isLocalElectronClientRuntime } from '@/utils/request'
import { getCloudBackupMeta } from '@/api/cloudBackup'
import { useAuthStore } from '@/store/authStore'
import { PageLoading, ButtonLoading } from '@/components/common/Loading'
import { PasswordInput } from '@/components/common/PasswordInput'
import { PaginationBar } from '@/components/common/PaginationBar'
import { ConfirmModal } from '@/components/common/ConfirmModal'
import { RechargeModal } from './RechargeModal'
import { FundFlowModal } from './FundFlowModal'
import { RenewModal } from './RenewModal'
import { getApiErrorMessage } from '@/utils/request'
import { copyToClipboard } from '@/utils/clipboard'

// 余额设置的 key
const BALANCE_KEY = 'balance'
// 续期单价的系统设置 key（普通用户可读，用于计算续期总价）
const RENEW_MONTH_PRICE_KEY = 'user.renew_month_price'

// 格式化到期日展示（后端为北京时间 naive 字符串，无需做时区转换）
// 形如 '2026-06-25T14:30:00' -> '2026-06-25 14:30:00'；空值显示「永不过期」
const formatExpireAt = (value?: string | null): string => {
  if (!value) return '永不过期'
  return value.replace('T', ' ').slice(0, 19)
}

// 判断到期日是否已过期（到期日存在且早于当前时间）
const isExpiredTime = (value?: string | null): boolean => {
  if (!value) return false
  const time = new Date(value).getTime()
  return Number.isFinite(time) && time < Date.now()
}
const formatLocalExpireTs = (value?: number | null): string | null => {
  if (!value) return null
  // expire_ts 为 Unix 秒；转成北京时间墙钟字符串展示（与后端 naive 北京时间口径一致）
  return new Date(value * 1000 + 8 * 3600 * 1000).toISOString().replace('T', ' ').slice(0, 19)
}
const CONTACT_WECHAT_KEY = 'contact_wechat'
const CONTACT_QQ_KEY = 'contact_qq'
const REDELIVERY_TRIGGER_KEYWORD_KEY = 'redelivery_trigger_keyword'
const ALIPAY_ACCOUNT_KEY = 'alipay_id'
const ALIPAY_NAME_KEY = 'alipay_name'
// 对接卡密秘钥的 key（按用户存储，用于「分销卡券」页面对接上游卡券系统）
const CARD_SECRET_KEY = 'distribution.card_secret_key'
// 云端 AI 配置备份 key（与本地 ai.user_config 同值，存 JSON 字符串）
const CLOUD_AI_CONFIG_KEY = 'ai.user_config'
const LOCAL_ACTIVATION_UPDATED_EVENT = 'xianyu-local-activation-updated'
const CARD_PERIOD_ORDER = ACTIVATION_CARD_PERIOD_OPTIONS.map((item) => item.period_type)
type OpenAIEndpoint = 'chat_completions' | 'responses'

const getSettledValue = <T,>(result: PromiseSettledResult<T>): T | null => {
  return result.status === 'fulfilled' ? result.value : null
}

export function PersonalSettings() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated, user, clearAuth } = useAuthStore()
  const [loading, setLoading] = useState(true)
  const [balance, setBalance] = useState('')
  const [showRecharge, setShowRecharge] = useState(false)
  const [expireAt, setExpireAt] = useState<string | null>(null)
  const [renewPrice, setRenewPrice] = useState('')
  const [showRenew, setShowRenew] = useState(false)
  const [showCardPurchaseModal, setShowCardPurchaseModal] = useState(false)
  const [cardProducts, setCardProducts] = useState<ActivationCardProduct[]>([])
  const [cardProductsLoading, setCardProductsLoading] = useState(false)
  const [cardSelfPurchaseEnabled, setCardSelfPurchaseEnabled] = useState(false)
  const [cardPurchasePeriod, setCardPurchasePeriod] = useState<ActivationPeriodType | ''>('')
  const [cardPurchasing, setCardPurchasing] = useState(false)
  const [purchasedCard, setPurchasedCard] = useState<ActivationCardPurchaseResult | null>(null)
  const [showFundFlowModal, setShowFundFlowModal] = useState(false)
  const [showSettlementModal, setShowSettlementModal] = useState(false)
  const [settlementRecords, setSettlementRecords] = useState<SettlementRecord[]>([])
  const [settlementLoading, setSettlementLoading] = useState(false)
  const [settlementPage, setSettlementPage] = useState(1)
  const [settlementPageSize, setSettlementPageSize] = useState(20)
  const [settlementTotal, setSettlementTotal] = useState(0)
  const [settlementTotalPages, setSettlementTotalPages] = useState(0)
  const [withdrawing, setWithdrawing] = useState(false)
  const [showWithdrawModal, setShowWithdrawModal] = useState(false)
  const [withdrawAmount, setWithdrawAmount] = useState('')
  const [withdrawMinAmount, setWithdrawMinAmount] = useState('')  // 最低提现金额
  // 提现账户状态
  const [showWithdrawAccountModal, setShowWithdrawAccountModal] = useState(false)
  const [alipayAccount, setAlipayAccount] = useState('')
  const [alipayName, setAlipayName] = useState('')
  const [savingWithdrawAccount, setSavingWithdrawAccount] = useState(false)

  // 对接码状态
  const [dockCode, setDockCode] = useState('')
  const [dockCodeLoading, setDockCodeLoading] = useState(false)
  const [resettingDockCode, setResettingDockCode] = useState(false)
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false)

  // 分销秘钥状态
  const [secretKey, setSecretKey] = useState('')
  const [secretKeyConfigured, setSecretKeyConfigured] = useState(false)
  const [secretKeyLoading, setSecretKeyLoading] = useState(false)
  const [resettingSecretKey, setResettingSecretKey] = useState(false)
  const [secretKeyResetConfirmOpen, setSecretKeyResetConfirmOpen] = useState(false)

  // 对接卡密秘钥状态（用于分销卡券对接上游系统）
  const [cardSecretKey, setCardSecretKey] = useState('')
  const [cardSecretKeyConfigured, setCardSecretKeyConfigured] = useState(false)
  const [savingCardSecretKey, setSavingCardSecretKey] = useState(false)
  const [creatingCardSecretKey, setCreatingCardSecretKey] = useState(false)
  const [activationMachineId, setActivationMachineId] = useState('')
  const [activationCardCode, setActivationCardCode] = useState('')
  const [activationSaving, setActivationSaving] = useState(false)
  const isLocalElectronClient = Boolean(window.xianyuElectron?.isLocalClient)
  const [localActivationActive, setLocalActivationActive] = useState(!isLocalElectronClient)
  // 云端 AI 配置备份（本地客户端保存时同步云端，重装后恢复用）
  const cloudAiConfigRef = useRef<Record<string, unknown> | null>(null)

  // 联系方式状态
  const [contactWechat, setContactWechat] = useState('')
  const [contactQQ, setContactQQ] = useState('')
  const [savingContact, setSavingContact] = useState(false)

  // 重发货触发关键字状态
  const [redeliveryKeyword, setRedeliveryKeyword] = useState('')
  const [savingRedeliveryKeyword, setSavingRedeliveryKeyword] = useState(false)

  // AI模型配置状态
  const [aiProviderType, setAiProviderType] = useState<AIProviderType>('openai_compatible')
  const [aiBaseUrl, setAiBaseUrl] = useState(AI_PROVIDER_DEFAULT_BASE_URLS.openai_compatible)
  const [aiApiKey, setAiApiKey] = useState('')
  const [aiApiKeyConfigured, setAiApiKeyConfigured] = useState(false)
  const [aiApiKeyCleared, setAiApiKeyCleared] = useState(false)
  const [aiModelName, setAiModelName] = useState('qwen-plus')
  const [aiOpenAIEndpoint, setAiOpenAIEndpoint] = useState<OpenAIEndpoint>('chat_completions')
  const [aiReasoningEffort, setAiReasoningEffort] = useState('')
  const [aiFallbackProviderType, setAiFallbackProviderType] = useState<AIProviderType>('openai_compatible')
  const [aiFallbackBaseUrl, setAiFallbackBaseUrl] = useState('')
  const [aiFallbackApiKey, setAiFallbackApiKey] = useState('')
  const [aiFallbackApiKeyConfigured, setAiFallbackApiKeyConfigured] = useState(false)
  const [aiFallbackApiKeyCleared, setAiFallbackApiKeyCleared] = useState(false)
  const [aiFallbackModelName, setAiFallbackModelName] = useState('')
  const [aiFallbackOpenAIEndpoint, setAiFallbackOpenAIEndpoint] = useState<OpenAIEndpoint>('chat_completions')
  const [aiFallbackReasoningEffort, setAiFallbackReasoningEffort] = useState('')
  const [savingAIConfig, setSavingAIConfig] = useState(false)
  const [aiModelsLoading, setAiModelsLoading] = useState(false)
  const [aiModelOptions, setAiModelOptions] = useState<AIModelOption[]>([])
  const [aiFallbackModelsLoading, setAiFallbackModelsLoading] = useState(false)
  const [aiFallbackModelOptions, setAiFallbackModelOptions] = useState<AIModelOption[]>([])
  const [aiTesting, setAiTesting] = useState(false)
  const [aiTestOutput, setAiTestOutput] = useState('')
  const [showAIKey, setShowAIKey] = useState(false)

  // 密码修改状态
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [changingPassword, setChangingPassword] = useState(false)

  // 加载个人设置
  const loadSettings = async () => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    try {
      setLoading(true)
      const [
        userSettingsResult,
        cloudUserSettingsResult,
        cloudUserSettingsAlipayResult,
        cloudUserSettingsAlipayNameResult,
        cloudUserSettingsAiResult,
        profileResult,
        sysResult,
        cardProductsResult,
        aiSettingsResult,
      ] = await Promise.allSettled([
        getUserSettings(),
        // 云端按需单 key 拉取（避免全量接口下发备份大分片）
        getCloudUserSetting(BALANCE_KEY),
        getCloudUserSetting(ALIPAY_ACCOUNT_KEY),
        getCloudUserSetting(ALIPAY_NAME_KEY),
        getCloudUserSetting(CLOUD_AI_CONFIG_KEY),
        getCurrentUserProfile(),
        getSystemSettings(),
        getActivationCardProducts(),
        getUserAISettings(),
      ])

      const userSettings = getSettledValue(userSettingsResult)
      const cloudKeyResults = [cloudUserSettingsResult, cloudUserSettingsAlipayResult, cloudUserSettingsAlipayNameResult, cloudUserSettingsAiResult]
      const cloudUserSettings: Record<string, { value?: string; configured?: boolean }> = {}
      const cloudKeyNames = [BALANCE_KEY, ALIPAY_ACCOUNT_KEY, ALIPAY_NAME_KEY, CLOUD_AI_CONFIG_KEY]
      cloudKeyResults.forEach((settled, idx) => {
        const item = getSettledValue(settled)
        if (item?.value !== undefined) cloudUserSettings[cloudKeyNames[idx]] = item
      })
      const result = cloudUserSettings?.[BALANCE_KEY]
      if (result && result.value !== undefined) {
        setBalance(result.value)
      } else {
        setBalance('0.00')
      }

      setAlipayAccount(cloudUserSettings?.[ALIPAY_ACCOUNT_KEY]?.value || '')
      setAlipayName(cloudUserSettings?.[ALIPAY_NAME_KEY]?.value || '')

      const redelivery = userSettings?.[REDELIVERY_TRIGGER_KEYWORD_KEY]
      if (redelivery && redelivery.value !== undefined) {
        setRedeliveryKeyword(redelivery.value)
      }

      const wechat = userSettings?.[CONTACT_WECHAT_KEY]
      if (wechat && wechat.value !== undefined) {
        setContactWechat(wechat.value)
      }

      const qq = userSettings?.[CONTACT_QQ_KEY]
      if (qq && qq.value !== undefined) {
        setContactQQ(qq.value)
      }

      const cardKey = userSettings?.[CARD_SECRET_KEY]
      if (cardKey) {
        setCardSecretKey(cardKey.value ?? '')
        setCardSecretKeyConfigured(Boolean(cardKey.configured || cardKey.value))
      }

      const profile = getSettledValue(profileResult)
      if (profile) {
        setExpireAt(profile.expire_at ?? null)
      }

      const systemSettings = getSettledValue(sysResult)
      if (systemSettings?.success && systemSettings.data) {
        setRenewPrice(String(systemSettings.data[RENEW_MONTH_PRICE_KEY] ?? ''))
      }
      const cardProductSettings = getSettledValue(cardProductsResult)
      setCardSelfPurchaseEnabled(Boolean(cardProductSettings?.success && cardProductSettings.data?.purchase_enabled))

      const aiSettings = getSettledValue(aiSettingsResult)
      if (aiSettings) {
        const providerType = aiSettings.provider_type || 'openai_compatible'
        setAiProviderType(providerType)
        setAiBaseUrl(aiSettings.base_url || '')
        setAiApiKey('')
        setAiApiKeyConfigured(Boolean(aiSettings.api_key_configured || aiSettings.api_key))
        setAiApiKeyCleared(false)
        setAiModelName(aiSettings.model_name || 'qwen-plus')
        setAiOpenAIEndpoint(aiSettings.openai_endpoint || 'chat_completions')
        setAiReasoningEffort(aiSettings.reasoning_effort || '')
        const fallbackProviderType = aiSettings.fallback_provider_type || 'openai_compatible'
        setAiFallbackProviderType(fallbackProviderType)
        setAiFallbackBaseUrl(aiSettings.fallback_base_url || '')
        setAiFallbackApiKey('')
        setAiFallbackApiKeyConfigured(Boolean(aiSettings.fallback_api_key_configured || aiSettings.fallback_api_key))
        setAiFallbackApiKeyCleared(false)
        setAiFallbackModelName(aiSettings.fallback_model_name || '')
        setAiFallbackOpenAIEndpoint(aiSettings.fallback_openai_endpoint || 'chat_completions')
        setAiFallbackReasoningEffort(aiSettings.fallback_reasoning_effort || '')
      }

      // 本地客户端：记录云端 AI 配置备份；本地未配置时从云端恢复（重装后登录即有配置）
      if (isLocalElectronClient) {
        const cloudAi = cloudUserSettings?.[CLOUD_AI_CONFIG_KEY]
        if (cloudAi?.value) {
          try {
            const cloudConfig = JSON.parse(cloudAi.value)
            if (cloudConfig && typeof cloudConfig === 'object') {
              cloudAiConfigRef.current = cloudConfig as Record<string, unknown>
              const localConfigured = Boolean(aiSettings?.api_key_configured || aiSettings?.api_key)
              if (!localConfigured) {
                const c = cloudConfig as Record<string, unknown>
                setAiProviderType(String(c.provider_type || 'openai_compatible') as AIProviderType)
                setAiBaseUrl(String(c.base_url || ''))
                setAiApiKeyConfigured(Boolean(c.api_key))
                setAiModelName(String(c.model_name || ''))
                setAiOpenAIEndpoint(String(c.openai_endpoint || 'chat_completions') as OpenAIEndpoint)
                setAiReasoningEffort(String(c.reasoning_effort || ''))
                setAiFallbackProviderType(String(c.fallback_provider_type || 'openai_compatible') as AIProviderType)
                setAiFallbackBaseUrl(String(c.fallback_base_url || ''))
                setAiFallbackApiKeyConfigured(Boolean(c.fallback_api_key))
                setAiFallbackModelName(String(c.fallback_model_name || ''))
                setAiFallbackOpenAIEndpoint(String(c.fallback_openai_endpoint || 'chat_completions') as OpenAIEndpoint)
                setAiFallbackReasoningEffort(String(c.fallback_reasoning_effort || ''))
              }
            }
          } catch {
            // 云端备份解析失败忽略
          }
        }
      }
    } catch {
      setBalance('0.00')
      setCardSelfPurchaseEnabled(false)
    } finally {
      setLoading(false)
    }
  }

  // 加载对接码
  const loadDockCode = async (force = false) => {
    if (!force && isLocalElectronClient && !localActivationActive) return
    try {
      setDockCodeLoading(true)
      const result = await getDockCode()
      if (result.success && result.dock_code) {
        setDockCode(result.dock_code)
      }
    } catch {
      // 静默失败
    } finally {
      setDockCodeLoading(false)
    }
  }

  // 重置对接码
  const handleResetDockCode = async () => {
    try {
      setResettingDockCode(true)
      const result = await resetDockCode()
      if (result.success) {
        addToast({ type: 'success', message: '对接码已重置' })
        await loadDockCode(true)
      } else {
        addToast({ type: 'error', message: result.message || '重置失败' })
      }
    } catch {
      addToast({ type: 'error', message: '重置对接码失败' })
    } finally {
      setResettingDockCode(false)
      setResetConfirmOpen(false)
    }
  }

  // 复制对接码
  const handleCopyDockCode = () => {
    if (!dockCode) return
    copyToClipboard(dockCode).then((ok) => {
      if (ok) {
        addToast({ type: 'success', message: '对接码已复制到剪贴板' })
      } else {
        addToast({ type: 'error', message: '复制失败，请手动复制' })
      }
    })
  }

  // 加载分销秘钥
  const loadSecretKey = async (force = false) => {
    if (!force && isLocalElectronClient && !localActivationActive) return
    try {
      setSecretKeyLoading(true)
      const result = await getSecretKey()
      if (result.success) {
        setSecretKey(result.secret_key ?? '')
        setSecretKeyConfigured(Boolean(result.configured || result.secret_key))
      } else if (force) {
        addToast({ type: 'error', message: '加载分销秘钥失败' })
      }
    } catch (error: unknown) {
      if (force) {
        const err = error as { response?: { data?: { detail?: string; message?: string } }; message?: string }
        const errorMsg = err?.response?.data?.detail || err?.response?.data?.message || err?.message || '加载分销秘钥失败'
        addToast({ type: 'error', message: errorMsg })
      }
    } finally {
      setSecretKeyLoading(false)
    }
  }

  // 更换分销秘钥
  const handleResetSecretKey = async () => {
    try {
      setResettingSecretKey(true)
      const result = await resetSecretKey()
      if (result.success) {
        addToast({ type: 'success', message: '分销秘钥已更换' })
        setSecretKey(result.data?.secret_key ?? '')
        setSecretKeyConfigured(Boolean(result.data?.configured))
      } else {
        addToast({ type: 'error', message: result.message || '更换失败' })
      }
    } catch {
      addToast({ type: 'error', message: '更换分销秘钥失败' })
    } finally {
      setResettingSecretKey(false)
      setSecretKeyResetConfirmOpen(false)
    }
  }

  // 复制分销秘钥
  const handleCopySecretKey = () => {
    if (!secretKey) return
    copyToClipboard(secretKey).then((ok) => {
      if (ok) {
        addToast({ type: 'success', message: '分销秘钥已复制到剪贴板' })
      } else {
        addToast({ type: 'error', message: '复制失败，请手动复制' })
      }
    })
  }

  // 保存对接卡密秘钥
  const handleSaveCardSecretKey = async () => {
    if (cardSecretKeyConfigured && !cardSecretKey.trim()) {
      addToast({ type: 'warning', message: '当前秘钥已由后台保管，如需替换请输入新秘钥' })
      return
    }
    try {
      setSavingCardSecretKey(true)
      const result = await updateUserSetting(CARD_SECRET_KEY, cardSecretKey.trim(), '对接卡密秘钥')
      if (result.success) {
        setCardSecretKeyConfigured(Boolean(cardSecretKey.trim()))
        addToast({ type: 'success', message: '对接卡密秘钥已保存' })
      } else {
        addToast({ type: 'error', message: result.message || '保存失败' })
      }
    } catch {
      addToast({ type: 'error', message: '保存对接卡密秘钥失败' })
    } finally {
      setSavingCardSecretKey(false)
    }
  }

  // 一键创建对接卡密秘钥：调用外部密钥服务创建并自动保存到当前用户
  const handleCreateCardSecretKey = async () => {
    // 已存在则禁止创建，提示联系管理员重置
    if (cardSecretKeyConfigured || cardSecretKey.trim()) {
      addToast({ type: 'warning', message: '对接卡密秘钥已存在，如需重新创建请联系管理员重置' })
      return
    }
    try {
      setCreatingCardSecretKey(true)
      const result = await createCardSecretKey()
      if (result.success && result.data?.configured) {
        setCardSecretKeyConfigured(true)
        setCardSecretKey('')
        addToast({ type: 'success', message: result.message || '对接卡密秘钥创建成功' })
      } else {
        addToast({ type: 'error', message: result.message || '创建失败' })
      }
    } finally {
      setCreatingCardSecretKey(false)
    }
  }

  const loadLocalActivationStatus = async (): Promise<boolean> => {
    const electronApi = window.xianyuElectron
    if (!electronApi?.isLocalClient) return true
    let isActive = false
    try {
      const machineResult = await electronApi.getMachineId?.()
      const machineId = machineResult?.data?.machine_id
      if (machineResult?.success && machineId) {
        setActivationMachineId(machineId)
      }
      const statusResult = await electronApi.getActivationStatus?.()
      const expireValue = formatLocalExpireTs(statusResult?.data?.expire_ts)
      if (expireValue) {
        setExpireAt(expireValue)
      }
      const expireTs = Number(statusResult?.data?.expire_ts || 0)
      isActive = Boolean(statusResult?.success && !statusResult.data?.expired && expireTs > Date.now() / 1000)
    } catch {
      // 本地激活状态加载失败不阻断账号设置展示
    }
    setLocalActivationActive(isActive)
    return isActive
  }

  const normalizeMachineId = () => activationMachineId.trim().toUpperCase()
  const normalizeActivationCardCode = () => activationCardCode.trim().toUpperCase()

  const handleActivationCardAction = async (action: 'redeem' | 'status' | 'rebind') => {
    const machineId = normalizeMachineId()
    const cardCode = normalizeActivationCardCode()
    if ((action === 'redeem' || (isLocalElectronClient && action === 'rebind')) && !cardCode) {
      addToast({ type: 'warning', message: '请输入激活卡密' })
      return
    }
    if (!isLocalElectronClient && !/^[0-9A-F]{32}$/.test(machineId)) {
      addToast({ type: 'warning', message: '机器码必须为32位十六进制字符串' })
      return
    }
    try {
      setActivationSaving(true)
      const electronApi = window.xianyuElectron
      const result = isLocalElectronClient && electronApi
        ? action === 'redeem'
          ? await electronApi.redeemActivationCard?.(cardCode)
          : action === 'rebind'
            ? await electronApi.rebindActivationCard?.(cardCode)
            : await electronApi.getActivationStatus?.()
        : action === 'redeem'
          ? await redeemActivationCard(cardCode, machineId)
          : action === 'rebind'
            ? await rebindActivationMachine(machineId)
            : await getActivationStatus(machineId)
      if (!result) {
        addToast({ type: 'error', message: '激活接口不可用' })
        return
      }
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '激活操作失败' })
        return
      }
      const expireTs = result.data && 'expire_ts' in result.data ? result.data.expire_ts : undefined
      const expireValue = result.data && 'expire_at' in result.data
        ? result.data.expire_at
        : formatLocalExpireTs(expireTs)
      if (typeof expireValue === 'string') {
        setExpireAt(expireValue)
      }
      const nextMachineId = result.data?.machine_id
      if (isLocalElectronClient && nextMachineId) {
        setActivationMachineId(nextMachineId)
      }
      if (isLocalElectronClient) {
        const expired = result.data && 'expired' in result.data ? result.data.expired : false
        const nextActive = Boolean(!expired && (!expireTs || expireTs > Date.now() / 1000))
        setLocalActivationActive(nextActive)
        if (nextActive) {
          window.dispatchEvent(new Event(LOCAL_ACTIVATION_UPDATED_EVENT))
          void loadDockCode(true)
          void loadSecretKey(true)
        }
      }
      // 兑换成功后立即把卡密关联到当前云端账号（admin 后台才能显示该用户的激活状态）
      if (action === 'redeem' && result.success && cardCode) {
        const claimMachineId = isLocalElectronClient
          ? nextMachineId || (await window.xianyuElectron?.getActivationIdentity?.())?.data?.machine_id || ''
          : machineId
        if (claimMachineId) {
          void claimClientActivationCard(cardCode, claimMachineId).catch(() => {
            // 非阻断提示：卡密已激活成功，仅账号关联失败
            addToast({ type: 'warning', message: '卡密已激活，但关联云端账号失败，管理员后台可能看不到该激活记录，请稍后重试或联系管理员' })
          })
        }
      }
      addToast({ type: 'success', message: result.message || '激活操作成功' })
    } catch {
      addToast({ type: 'error', message: '激活操作失败' })
    } finally {
      setActivationSaving(false)
    }
  }

  const loadCardProducts = async (): Promise<ActivationCardProduct[]> => {
    try {
      setCardProductsLoading(true)
      const result = await getActivationCardProducts()
      if (!result.success || !result.data) {
        addToast({ type: 'error', message: result.message || '加载卡密价格失败' })
        setCardProducts([])
        setCardSelfPurchaseEnabled(false)
        return []
      }
      setCardSelfPurchaseEnabled(Boolean(result.data.purchase_enabled))
      const products = [...result.data.products].sort(
        (a, b) => CARD_PERIOD_ORDER.indexOf(a.period_type) - CARD_PERIOD_ORDER.indexOf(b.period_type)
      )
      setCardProducts(products)
      return products
    } catch {
      addToast({ type: 'error', message: '加载卡密价格失败' })
      setCardProducts([])
      setCardSelfPurchaseEnabled(false)
      return []
    } finally {
      setCardProductsLoading(false)
    }
  }

  const openCardPurchaseModal = async () => {
    if (!cardSelfPurchaseEnabled) {
      addToast({ type: 'warning', message: '卡密自助购买未开放' })
      return
    }
    setShowCardPurchaseModal(true)
    setPurchasedCard(null)
    const products = await loadCardProducts()
    const firstEnabled = products.find((item) => item.enabled)
    setCardPurchasePeriod(firstEnabled?.period_type || '')
  }

  const handlePurchaseCard = async () => {
    const product = cardProducts.find((item) => item.period_type === cardPurchasePeriod)
    if (!product || !product.enabled) {
      addToast({ type: 'warning', message: '请选择可购买的卡密' })
      return
    }
    try {
      setCardPurchasing(true)
      const result = await purchaseActivationCard(product.period_type)
      if (!result.success || !result.data) {
        addToast({ type: 'error', message: result.message || '购买失败' })
        return
      }
      setPurchasedCard(result.data)
      setBalance(result.data.balance)
      addToast({ type: 'success', message: result.message || '购买成功' })
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string; message?: string } }; message?: string }
      const errorMsg = err?.response?.data?.detail || err?.response?.data?.message || err?.message || '购买失败'
      addToast({ type: 'error', message: errorMsg })
    } finally {
      setCardPurchasing(false)
    }
  }

  const handleCopyPurchasedCard = () => {
    if (!purchasedCard?.card_code) return
    copyToClipboard(purchasedCard.card_code).then((ok) => {
      if (ok) {
        addToast({ type: 'success', message: '卡密已复制到剪贴板' })
      } else {
        addToast({ type: 'error', message: '复制失败，请手动复制' })
      }
    })
  }

  const handleFillPurchasedCard = () => {
    if (!purchasedCard?.card_code) return
    setActivationCardCode(purchasedCard.card_code)
    setShowCardPurchaseModal(false)
    addToast({ type: 'success', message: '卡密已填入兑换框' })
  }

  const loadSettlementRecords = async (page: number = 1, pageSize: number = settlementPageSize) => {
    try {
      setSettlementLoading(true)
      const result = await getSettlementRecords(page, pageSize)
      if (result.success && result.data) {
        setSettlementRecords(result.data.list)
        setSettlementPage(result.data.page)
        setSettlementPageSize(result.data.page_size)
        setSettlementTotal(result.data.total)
        setSettlementTotalPages(result.data.total_pages)
      } else {
        setSettlementRecords([])
        addToast({ type: 'error', message: result.message || '加载结算记录失败' })
      }
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string; message?: string } }; message?: string }
      const errorMsg = err?.response?.data?.detail || err?.response?.data?.message || err?.message || '加载结算记录失败'
      addToast({ type: 'error', message: errorMsg })
      setSettlementRecords([])
    } finally {
      setSettlementLoading(false)
    }
  }

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    let cancelled = false
    const init = async () => {
      const activationActive = await loadLocalActivationStatus()
      if (cancelled) return
      await loadSettings()
      if (!isLocalElectronClient || activationActive) {
        void loadDockCode(true)
        void loadSecretKey(true)
      } else {
        setDockCodeLoading(false)
        setSecretKeyLoading(false)
      }
    }
    void init()
    return () => {
      cancelled = true
    }
  }, [_hasHydrated, isAuthenticated, token])

  // 保存重发货触发关键字
  const handleSaveRedeliveryKeyword = async () => {
    try {
      setSavingRedeliveryKeyword(true)
      const trimmed = redeliveryKeyword.trim()
      await updateUserSetting(REDELIVERY_TRIGGER_KEYWORD_KEY, trimmed, '重发货触发关键字')
      setRedeliveryKeyword(trimmed)
      addToast({ type: 'success', message: '重发货触发关键字保存成功' })
    } catch {
      addToast({ type: 'error', message: '保存失败' })
    } finally {
      setSavingRedeliveryKeyword(false)
    }
  }

  const handleSaveWithdrawAccount = async () => {
    const account = alipayAccount.trim()
    const name = alipayName.trim()
    if (!account) {
      addToast({ type: 'warning', message: '请输入支付宝账号' })
      return
    }
    if (!name) {
      addToast({ type: 'warning', message: '请输入收款姓名' })
      return
    }
    try {
      setSavingWithdrawAccount(true)
      const accountResult = await updateCloudUserSetting(ALIPAY_ACCOUNT_KEY, account, '提现支付宝账号')
      if (!accountResult.success) {
        addToast({ type: 'error', message: accountResult.message || '保存失败' })
        return
      }
      const nameResult = await updateCloudUserSetting(ALIPAY_NAME_KEY, name, '提现收款姓名')
      if (!nameResult.success) {
        addToast({ type: 'error', message: nameResult.message || '保存失败' })
        return
      }
      setAlipayAccount(account)
      setAlipayName(name)
      setShowWithdrawAccountModal(false)
      addToast({ type: 'success', message: '提现账户已保存' })
    } catch {
      addToast({ type: 'error', message: '保存失败' })
    } finally {
      setSavingWithdrawAccount(false)
    }
  }

  const handleAIProviderChange = (next: AIProviderType) => {
    setAiProviderType(next)
    setAiModelOptions([])
    const previousDefaults = Object.values(AI_PROVIDER_DEFAULT_BASE_URLS)
    if (!aiBaseUrl || previousDefaults.includes(aiBaseUrl)) {
      setAiBaseUrl(AI_PROVIDER_DEFAULT_BASE_URLS[next])
    }
  }

  const handleSaveAIConfig = async () => {
    const apiKey = aiApiKey.trim()
    if (!aiBaseUrl.trim()) {
      addToast({ type: 'warning', message: '请输入API地址' })
      return
    }
    if (!apiKey && !aiApiKeyConfigured) {
      addToast({ type: 'warning', message: '请输入API Key' })
      return
    }
    if (aiProviderType !== 'dashscope_app' && !aiModelName.trim()) {
      addToast({ type: 'warning', message: '请输入模型名称' })
      return
    }
    try {
      setSavingAIConfig(true)
      const result = await updateUserAISettings({
        provider_type: aiProviderType,
        base_url: aiBaseUrl.trim(),
        api_key: aiApiKeyCleared ? '' : (apiKey || undefined),
        model_name: aiModelName.trim(),
        openai_endpoint: aiOpenAIEndpoint,
        reasoning_effort: aiReasoningEffort,
        fallback_provider_type: aiFallbackProviderType,
        fallback_base_url: aiFallbackBaseUrl.trim(),
        fallback_api_key: aiFallbackApiKeyCleared ? '' : (aiFallbackApiKey.trim() || undefined),
        fallback_model_name: aiFallbackModelName.trim(),
        fallback_openai_endpoint: aiFallbackOpenAIEndpoint,
        fallback_reasoning_effort: aiFallbackReasoningEffort,
      })
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '保存AI模型配置失败' })
        return
      }
      setAiApiKeyConfigured(Boolean(apiKey || (!aiApiKeyCleared && aiApiKeyConfigured)))
      setAiApiKey('')
      setAiApiKeyCleared(false)
      setAiFallbackApiKeyConfigured(Boolean(aiFallbackApiKey.trim() || (!aiFallbackApiKeyCleared && aiFallbackApiKeyConfigured)))
      setAiFallbackApiKey('')
      setAiFallbackApiKeyCleared(false)
      // 本地客户端：同步云端备份（key 未重输时沿用云端已存值，避免覆盖丢 key）
      if (isLocalElectronClient) {
        try {
          const cloudPayload: Record<string, unknown> = {
            ...(cloudAiConfigRef.current || {}),
            provider_type: aiProviderType,
            base_url: aiBaseUrl.trim(),
            model_name: aiModelName.trim(),
            openai_endpoint: aiOpenAIEndpoint,
            reasoning_effort: aiReasoningEffort,
            fallback_provider_type: aiFallbackProviderType,
            fallback_base_url: aiFallbackBaseUrl.trim(),
            fallback_model_name: aiFallbackModelName.trim(),
            fallback_openai_endpoint: aiFallbackOpenAIEndpoint,
            fallback_reasoning_effort: aiFallbackReasoningEffort,
            api_key: apiKey || (aiApiKeyCleared ? '' : String(cloudAiConfigRef.current?.api_key || '')),
            fallback_api_key: aiFallbackApiKey.trim() || (aiFallbackApiKeyCleared ? '' : String(cloudAiConfigRef.current?.fallback_api_key || '')),
          }
          cloudAiConfigRef.current = cloudPayload
          void updateCloudUserSetting(CLOUD_AI_CONFIG_KEY, JSON.stringify(cloudPayload), 'AI模型配置').catch(() => undefined)
        } catch {
          // 云端备份失败不阻断本地保存
        }
      }
      addToast({ type: 'success', message: 'AI模型配置已保存' })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存AI模型配置失败') })
    } finally {
      setSavingAIConfig(false)
    }
  }

  const handleFetchAIModels = async (channel: 'primary' | 'fallback' = 'primary') => {
    const isFallback = channel === 'fallback'
    const providerType = isFallback ? aiFallbackProviderType : aiProviderType
    const baseUrl = isFallback ? aiFallbackBaseUrl : aiBaseUrl
    const apiKey = isFallback ? aiFallbackApiKey : aiApiKey
    const apiKeyConfigured = isFallback ? aiFallbackApiKeyConfigured : aiApiKeyConfigured
    const openAIEndpoint = isFallback ? aiFallbackOpenAIEndpoint : aiOpenAIEndpoint
    const setLoading = isFallback ? setAiFallbackModelsLoading : setAiModelsLoading
    const setOptions = isFallback ? setAiFallbackModelOptions : setAiModelOptions
    const channelName = isFallback ? '备用' : ''

    if (!apiKey.trim()) {
      addToast({ type: 'warning', message: apiKeyConfigured ? `获取${channelName}模型列表需临时输入API Key` : `请先填写${channelName}API Key` })
      return
    }
    if (providerType === 'dashscope_app') {
      addToast({ type: 'warning', message: 'DashScope应用API不支持自动获取模型列表，请手动填写模型名称' })
      return
    }
    try {
      setLoading(true)
      const result = await fetchAIModels({
        provider_type: providerType,
        base_url: baseUrl || AI_PROVIDER_DEFAULT_BASE_URLS[providerType],
        api_key: apiKey,
        openai_endpoint: openAIEndpoint,
      })
      const models = result.data?.models ?? []
      setOptions(models)
      if (result.success && models.length > 0) {
        addToast({ type: 'success', message: result.message || `获取到 ${models.length} 个${channelName}模型` })
      } else {
        addToast({ type: 'warning', message: result.message || '未获取到模型列表，请手动输入模型名称' })
      }
    } catch (error) {
      setOptions([])
      addToast({ type: 'error', message: getApiErrorMessage(error, '获取模型列表失败') })
    } finally {
      setLoading(false)
    }
  }

  const handleTestAIConfig = async () => {
    const apiKey = aiApiKey.trim()
    try {
      setAiTesting(true)
      setAiTestOutput('')
      // 已保存 Key 且本次未重输：直接用服务端已存配置测试，不需要再输入 Key
      if (!apiKey && aiApiKeyConfigured) {
        const result = await testUserAIConnectionStream((chunk) => {
          setAiTestOutput((prev) => prev + chunk)
        })
        if (result.success) {
          addToast({ type: 'success', message: result.message || 'AI连接测试成功（使用已保存配置）' })
        } else {
          addToast({ type: 'error', message: result.message || 'AI连接测试失败' })
        }
        return
      }
      if (!apiKey) {
        addToast({ type: 'warning', message: '请输入API Key' })
        return
      }
      if (aiProviderType !== 'dashscope_app' && !aiModelName.trim()) {
        addToast({ type: 'warning', message: '请输入模型名称' })
        return
      }
      const result = await testAIProviderConnectionStream({
        provider_type: aiProviderType,
        // API 地址留空时按服务商默认地址测试
        base_url: aiBaseUrl.trim() || AI_PROVIDER_DEFAULT_BASE_URLS[aiProviderType],
        api_key: apiKey,
        model_name: aiModelName.trim(),
        openai_endpoint: aiOpenAIEndpoint,
        reasoning_effort: aiReasoningEffort,
      }, (chunk) => {
        setAiTestOutput((prev) => prev + chunk)
      })
      if (result.success) {
        addToast({ type: 'success', message: result.message || 'AI连接测试成功' })
      } else {
        addToast({ type: 'error', message: result.message || 'AI连接测试失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, 'AI连接测试失败') })
    } finally {
      setAiTesting(false)
    }
  }

  const handleWithdraw = async () => {
    if (!alipayAccount.trim() || !alipayName.trim()) {
      addToast({ type: 'warning', message: '请先绑定支付宝账号和收款姓名' })
      return
    }

    if (!withdrawAmount.trim()) {
      addToast({ type: 'warning', message: '请输入提现金额' })
      return
    }

    const currentBalance = Number(balance || '0')
    const amountValue = Number(withdrawAmount.trim())

    // 校验最低提现金额
    if (withdrawMinAmount) {
      const minAmt = Number(withdrawMinAmount)
      if (minAmt > 0 && amountValue < minAmt) {
        addToast({ type: 'warning', message: `提现金额不能低于最低提现金额 ¥${minAmt}` })
        return
      }
    }

    if (!Number.isFinite(amountValue) || amountValue <= 0) {
      addToast({ type: 'warning', message: '提现金额必须大于0' })
      return
    }

    if (amountValue > currentBalance) {
      addToast({ type: 'warning', message: '提现金额不能大于当前余额' })
      return
    }

    try {
      setWithdrawing(true)
      const result = await createWithdraw(withdrawAmount.trim())
      if (result.success) {
        const nextBalance = result.data?.balance
        if (nextBalance !== undefined) {
          setBalance(nextBalance)
        } else {
          await loadSettings()
        }
        setWithdrawAmount('')
        setShowWithdrawModal(false)
        addToast({ type: 'success', message: result.message || '提现申请已提交，等待审核' })
        await loadSettlementRecords(1, settlementPageSize)
        setShowSettlementModal(true)
      } else {
        addToast({ type: 'error', message: result.message || '提现申请失败' })
      }
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string; message?: string } }; message?: string }
      const errorMsg = err?.response?.data?.detail || err?.response?.data?.message || err?.message || '提现申请失败'
      addToast({ type: 'error', message: errorMsg })
    } finally {
      setWithdrawing(false)
    }
  }

  const openSettlementModal = async () => {
    setShowSettlementModal(true)
    await loadSettlementRecords(1, settlementPageSize)
  }

  // 保存联系方式
  const handleSaveContact = async () => {
    try {
      setSavingContact(true)
      await updateUserSetting(CONTACT_WECHAT_KEY, contactWechat, '微信联系方式')
      await updateUserSetting(CONTACT_QQ_KEY, contactQQ, 'QQ联系方式')
      addToast({ type: 'success', message: '联系方式保存成功' })
    } catch {
      addToast({ type: 'error', message: '保存联系方式失败' })
    } finally {
      setSavingContact(false)
    }
  }

  // 数据云端备份状态（全自动）
  const [lastBackupAt, setLastBackupAt] = useState('')

  useEffect(() => {
    if (!isLocalElectronClientRuntime()) return
    void getCloudBackupMeta().then((meta) => {
      if (meta?.created_at) setLastBackupAt(meta.created_at)
    }).catch(() => undefined)
  }, [])

  // 修改密码
  const handleChangePassword = async () => {
    if (!currentPassword) {
      addToast({ type: 'warning', message: '请输入当前密码' })
      return
    }
    if (!newPassword) {
      addToast({ type: 'warning', message: '请输入新密码' })
      return
    }
    if (newPassword !== confirmPassword) {
      addToast({ type: 'warning', message: '两次输入的密码不一致' })
      return
    }
    if (newPassword.length < 6) {
      addToast({ type: 'warning', message: '新密码长度不能少于6位' })
      return
    }
    try {
      setChangingPassword(true)
      const result = await changePassword({ current_password: currentPassword, new_password: newPassword })
      if (result.success) {
        addToast({ type: 'success', message: '密码修改成功，即将退出登录' })
        setCurrentPassword('')
        setNewPassword('')
        setConfirmPassword('')
        // 备份密钥与密码无关，改密码不影响云端备份与恢复
        // 延迟1秒后退出登录
        setTimeout(() => {
          clearAuth()
          window.location.href = '/login'
        }, 1000)
      } else {
        addToast({ type: 'error', message: result.message || '密码修改失败' })
      }
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string; message?: string } }; message?: string }
      const errorMsg = err?.response?.data?.detail || err?.response?.data?.message || err?.message || '密码修改失败'
      addToast({ type: 'error', message: errorMsg })
    } finally {
      setChangingPassword(false)
    }
  }

  if (loading) {
    return <PageLoading />
  }

  const selectedCardProduct = cardProducts.find((item) => item.period_type === cardPurchasePeriod)

  return (
    <div className="space-y-4">
      {/* 页头 */}
      <div className="page-header flex-between flex-wrap gap-4">
        <div>
          <h1 className="page-title">个人设置</h1>
          <p className="page-description">管理个人账户信息和偏好设置</p>
        </div>
        <button onClick={loadSettings} className="btn-ios-secondary">
          <RefreshCw className="w-4 h-4" />
          刷新
        </button>
      </div>

      {/* 账户信息 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <User className="w-4 h-4" />
            账户信息
          </h2>
        </div>
        <div className="vben-card-body space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="input-label">用户名</label>
              <input
                type="text"
                value={user?.username || ''}
                disabled
                className="input-ios bg-gray-50 dark:bg-gray-800 cursor-not-allowed"
              />
            </div>
            <div>
              <label className="input-label">角色</label>
              <input
                type="text"
                value={user?.is_admin ? '管理员' : '普通用户'}
                disabled
                className="input-ios bg-gray-50 dark:bg-gray-800 cursor-not-allowed"
              />
            </div>
            <div className="md:col-span-2 rounded-lg border border-slate-200 dark:border-slate-700 p-3 space-y-3">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="input-label">机器码</label>
                  <input
                    className="input-ios"
                    value={activationMachineId}
                    onChange={(e) => setActivationMachineId(e.target.value.toUpperCase())}
                    disabled={isLocalElectronClient}
                    placeholder="32位机器码"
                  />
                </div>
                <div>
                  <label className="input-label">激活卡密</label>
                  <input
                    className="input-ios"
                    value={activationCardCode}
                    onChange={(e) => setActivationCardCode(e.target.value.toUpperCase())}
                    placeholder="兑换时填写"
                  />
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  className="btn-ios-primary"
                  onClick={() => void handleActivationCardAction('redeem')}
                  disabled={activationSaving}
                >
                  {activationSaving ? <ButtonLoading /> : <Key className="w-4 h-4" />}
                  兑换卡密
                </button>
                <button
                  className="btn-ios-secondary"
                  onClick={() => void handleActivationCardAction('status')}
                  disabled={activationSaving}
                >
                  查询激活状态
                </button>
                <button
                  className="btn-ios-secondary"
                  onClick={() => void handleActivationCardAction('rebind')}
                  disabled={activationSaving}
                >
                  {isLocalElectronClient ? '卡密换绑' : '一次换绑'}
                </button>
              </div>
            </div>
            <div className="md:col-span-2">
              <label className="input-label">账户到期日</label>
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  value={formatExpireAt(expireAt)}
                  disabled
                  className={`input-ios flex-1 bg-gray-50 dark:bg-gray-800 cursor-not-allowed ${isExpiredTime(expireAt) ? 'text-red-500 dark:text-red-400' : ''}`}
                />
                <button
                  onClick={() => setShowRenew(true)}
                  className="btn-ios-primary whitespace-nowrap"
                >
                  <CalendarClock className="w-4 h-4" />
                  续期
                </button>
              </div>
              {isExpiredTime(expireAt) && (
                <p className="mt-1 text-xs text-red-500">账户已到期，请尽快续期以恢复服务。</p>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 余额管理 */}
      <div className="vben-card">
        <div className="vben-card-header flex items-center justify-between">
          <h2 className="vben-card-title">
            <Wallet className="w-4 h-4" />
            余额管理
          </h2>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setShowFundFlowModal(true)}
              className="btn-ios-secondary text-sm"
            >
              <Wallet className="w-4 h-4" />
              资金流水
            </button>
            <button
              onClick={() => setShowWithdrawAccountModal(true)}
              className="btn-ios-secondary text-sm"
            >
              <CreditCard className="w-4 h-4" />
              提现账户
            </button>
            <button
              onClick={async () => {
                if (!alipayAccount.trim() || !alipayName.trim()) {
                  addToast({ type: 'warning', message: '请先绑定支付宝账号和收款姓名' })
                  return
                }
                // 获取最低提现金额
                try {
                  const sysResult = await getCloudSystemSettings()
                  if (sysResult.success && sysResult.data) {
                    setWithdrawMinAmount(sysResult.data['withdraw.min_amount'] || '')
                  }
                } catch { /* 获取失败不阻断流程 */ }
                setWithdrawAmount('')
                setShowWithdrawModal(true)
              }}
              disabled={withdrawing}
              className="btn-ios-secondary text-sm"
            >
              {withdrawing ? <ButtonLoading /> : <ArrowUpFromLine className="w-4 h-4" />}
              提现
            </button>
            <button
              onClick={openSettlementModal}
              className="btn-ios-secondary text-sm"
            >
              <ScrollText className="w-4 h-4" />
              结算记录
            </button>
            {cardSelfPurchaseEnabled && (
              <button
                onClick={() => void openCardPurchaseModal()}
                className="btn-ios-secondary text-sm"
              >
                <ShoppingCart className="w-4 h-4" />
                卡密购买
              </button>
            )}
            <button
              onClick={() => setShowRecharge(true)}
              className="btn-ios-primary text-sm"
            >
              <Plus className="w-4 h-4" />
              余额充值
            </button>
          </div>
        </div>
        <div className="vben-card-body space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="input-label">当前余额（元）</label>
              <div className="text-2xl font-semibold text-amber-600 dark:text-amber-400">
                ¥{balance || '0.00'}
              </div>
              <p className="text-xs text-gray-500 mt-1">点击"余额充值"按钮可选择支付宝或微信扫码充值</p>
            </div>
            <div>
              <label className="input-label">提现账户</label>
              {alipayAccount && alipayName ? (
                <div className="rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700">
                  <div className="text-slate-700 dark:text-slate-200">支付宝：{alipayAccount}</div>
                  <div className="mt-1 text-xs text-slate-500">姓名：{alipayName}</div>
                </div>
              ) : (
                <div className="text-sm text-slate-500 dark:text-slate-400">未绑定，点击「提现账户」设置</div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 分销管理 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <Link2 className="w-4 h-4" />
            分销管理
          </h2>
        </div>
        <div className="vben-card-body space-y-4">
          <div>
            <label className="input-label">对接码</label>
            <p className="text-xs text-gray-500 mb-2">对接码用于分销商识别您的身份，分享给下级分销商即可对接您的卡券</p>
            <div className="flex items-center gap-3">
              {dockCodeLoading ? (
                <div className="text-sm text-gray-400">加载中...</div>
              ) : (
                <div className="flex items-center gap-2 px-4 py-2.5 bg-gray-50 dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700 font-mono text-lg tracking-widest font-semibold text-gray-900 dark:text-white select-all">
                  {dockCode || '-'}
                </div>
              )}
              <button
                onClick={handleCopyDockCode}
                disabled={!dockCode}
                className="btn-ios-secondary text-sm"
                title="复制对接码"
              >
                <Copy className="w-4 h-4" />
                复制
              </button>
              <button
                onClick={() => setResetConfirmOpen(true)}
                disabled={resettingDockCode}
                className="btn-ios-secondary text-sm text-amber-600 dark:text-amber-400"
                title="重置对接码"
              >
                <RotateCcw className={`w-4 h-4 ${resettingDockCode ? 'animate-spin' : ''}`} />
                重置
              </button>
            </div>
          </div>

          {/* 秘钥设置 */}
          <div>
            <label className="input-label">秘钥</label>
            <p className="text-xs text-gray-500 mb-2">分销秘钥为32位随机字符，全局唯一，用于分销接口的身份校验。请妥善保管，可随时更换。</p>
            <div className="flex items-center gap-3 flex-wrap">
              {secretKeyLoading ? (
                <div className="text-sm text-gray-400">加载中...</div>
              ) : (
                <div className="flex items-center px-4 py-2.5 bg-gray-50 dark:bg-gray-800 rounded-lg border border-gray-200 dark:border-gray-700 font-mono text-sm tracking-wider font-semibold text-gray-900 dark:text-white break-all select-all">
                  {secretKey || (secretKeyConfigured ? '已配置（后台保管，点击更换后显示新秘钥）' : '-')}
                </div>
              )}
              <button
                onClick={handleCopySecretKey}
                disabled={!secretKey}
                className="btn-ios-secondary text-sm"
                title="复制秘钥"
              >
                <Copy className="w-4 h-4" />
                复制
              </button>
              <button
                onClick={() => setSecretKeyResetConfirmOpen(true)}
                disabled={resettingSecretKey}
                className="btn-ios-secondary text-sm text-amber-600 dark:text-amber-400"
                title="更换秘钥"
              >
                <RotateCcw className={`w-4 h-4 ${resettingSecretKey ? 'animate-spin' : ''}`} />
                更换
              </button>
            </div>
          </div>

          {/* 对接卡密秘钥设置 */}
          <div>
            <label className="input-label">对接卡密秘钥</label>
            <p className="text-xs text-gray-500 mb-2">用于「分销卡券」页面对接上游卡券系统的鉴权秘钥，请妥善保管。修改后点击「保存」生效。</p>
            <div className="flex items-center gap-3 flex-wrap">
              <PasswordInput
                className="flex-1 min-w-[260px]"
                masked
                value={cardSecretKey}
                onChange={setCardSecretKey}
                placeholder={cardSecretKeyConfigured ? '已配置，如需替换请输入新秘钥' : '请输入对接卡密秘钥'}
                buttonClassName="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 transition-colors"
                showLabel="显示"
                hideLabel="隐藏"
              />
              <button
                onClick={handleCreateCardSecretKey}
                disabled={creatingCardSecretKey || cardSecretKeyConfigured || !!cardSecretKey.trim()}
                className="btn-ios-secondary text-sm"
                title={cardSecretKeyConfigured || cardSecretKey.trim() ? '秘钥已存在，如需重新创建请联系管理员重置' : '一键创建对接卡密秘钥'}
              >
                {creatingCardSecretKey ? <ButtonLoading /> : <Plus className="w-4 h-4" />}
                创建
              </button>
              <button
                onClick={handleSaveCardSecretKey}
                disabled={savingCardSecretKey}
                className="btn-ios-primary text-sm"
                title="保存对接卡密秘钥"
              >
                {savingCardSecretKey ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                保存
              </button>
            </div>
          </div>

          {/* 联系方式 */}
          <div>
            <label className="input-label">联系方式</label>
            <p className="text-xs text-gray-500 mb-2">设置您的微信和QQ，方便分销商联系您</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="input-label">微信</label>
                <input
                  type="text"
                  value={contactWechat}
                  onChange={(e) => setContactWechat(e.target.value)}
                  placeholder="请输入微信号"
                  className="input-ios"
                />
              </div>
              <div>
                <label className="input-label">QQ</label>
                <input
                  type="text"
                  value={contactQQ}
                  onChange={(e) => setContactQQ(e.target.value)}
                  placeholder="请输入QQ号"
                  className="input-ios"
                />
              </div>
            </div>
            <button
              onClick={handleSaveContact}
              disabled={savingContact}
              className="btn-ios-primary mt-3"
            >
              {savingContact ? <ButtonLoading /> : <Save className="w-4 h-4" />}
              保存联系方式
            </button>
          </div>
        </div>
      </div>

      {/* 重发货触发关键字 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <Package className="w-4 h-4" />
            重发货触发关键字
          </h2>
        </div>
        <div className="vben-card-body space-y-4">
          <p className="text-xs text-slate-500 dark:text-slate-400">
            设置后，在闲鱼聊天中自己发送「关键字+订单号」即可触发自动重新发货。例如关键字为「重新触发」，发送「4502144774044041438重新触发」将提取订单号并自动发货。
            <br />
            <span className="text-amber-500 dark:text-amber-400">注意：关键字不包含前后空格；如果订单不在数据库中，系统会自动根据订单号获取订单信息后再发货。</span>
          </p>
          <div className="input-group">
            <label className="input-label">触发关键字</label>
            <input
              type="text"
              value={redeliveryKeyword}
              onChange={(e) => setRedeliveryKeyword(e.target.value)}
              placeholder="例如：重新触发"
              className="input-ios"
            />
            <p className="text-xs text-gray-400 mt-1">保存时会自动去除前后空格；留空则关闭此功能</p>
          </div>
          <button
            onClick={handleSaveRedeliveryKeyword}
            disabled={savingRedeliveryKeyword}
            className="btn-ios-primary"
          >
            {savingRedeliveryKeyword ? <ButtonLoading /> : <Save className="w-4 h-4" />}
            保存
          </button>
        </div>
      </div>

      {/* AI模型配置 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <Bot className="w-4 h-4" />
            AI模型配置
          </h2>
        </div>
        <div className="vben-card-body space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="input-group">
              <label className="input-label">服务商类型</label>
              <select
                value={aiProviderType}
                onChange={(e) => handleAIProviderChange(e.target.value as AIProviderType)}
                className="input-ios"
              >
                {AI_PROVIDER_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              <p className="text-xs text-slate-400 mt-1">
                {AI_PROVIDER_OPTIONS.find((option) => option.value === aiProviderType)?.description}
              </p>
            </div>
            <div className="input-group">
              <label className="input-label">API地址</label>
              <input
                value={aiBaseUrl}
                onChange={(e) => {
                  setAiBaseUrl(e.target.value)
                  setAiModelOptions([])
                }}
                className="input-ios"
                placeholder={AI_PROVIDER_DEFAULT_BASE_URLS[aiProviderType]}
              />
              <p className="text-xs text-slate-400 mt-1">
                {aiProviderType === 'openai_compatible' ? '按下方端点选择自动补全 /chat/completions 或 /responses' : '按服务商协议自动补全接口路径'}
              </p>
            </div>
            {aiProviderType === 'openai_compatible' && (
              <div className="input-group">
                <label className="input-label">OpenAI端点</label>
                <select
                  value={aiOpenAIEndpoint}
                  onChange={(e) => {
                    setAiOpenAIEndpoint(e.target.value as OpenAIEndpoint)
                    setAiModelOptions([])
                  }}
                  className="input-ios"
                >
                  <option value="chat_completions">Chat Completions</option>
                  <option value="responses">Responses</option>
                </select>
              </div>
            )}
            <div className="input-group">
              <label className="input-label">推理强度</label>
              <select
                value={aiReasoningEffort}
                onChange={(e) => setAiReasoningEffort(e.target.value)}
                className="input-ios"
              >
                <option value="">默认</option>
                <option value="low">低</option>
                <option value="medium">中</option>
                <option value="high">高</option>
              </select>
            </div>
            <div className="input-group md:col-span-2">
              <label className="input-label">API Key</label>
              <PasswordInput
                value={aiApiKey}
                onChange={(v) => {
                  setAiApiKey(v)
                  setAiApiKeyCleared(false)
                  setAiModelOptions([])
                }}
                placeholder={aiApiKeyConfigured ? '已配置，如需替换请输入新Key' : '请输入API Key'}
                buttonClassName="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                visible={showAIKey}
                onVisibleChange={setShowAIKey}
                showLabel="显示"
                hideLabel="隐藏"
              />
              <div className="mt-2 flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => {
                    setAiApiKey('')
                    setAiApiKeyCleared(true)
                  }}
                  className="text-xs text-rose-500 hover:text-rose-600 dark:text-rose-400 dark:hover:text-rose-300"
                >
                  清空Key
                </button>
                <span className="text-xs text-slate-400">
                  {aiApiKeyCleared ? '保存后移除当前Key' : aiApiKeyConfigured ? '当前Key已由后台保存' : '未配置'}
                </span>
              </div>
            </div>
            <div className="input-group md:col-span-2">
              <div className="input-label flex items-center justify-between">
                <span>模型名称</span>
                <button
                  type="button"
                  onClick={() => void handleFetchAIModels('primary')}
                  disabled={aiModelsLoading || aiProviderType === 'dashscope_app'}
                  className="text-xs text-blue-500 hover:text-blue-600 disabled:text-slate-400 disabled:cursor-not-allowed flex items-center gap-1"
                >
                  {aiModelsLoading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                  获取模型
                </button>
              </div>
              <input
                value={aiModelName}
                onChange={(e) => setAiModelName(e.target.value)}
                className="input-ios"
                placeholder="qwen-plus"
              />
              {aiModelOptions.length > 0 && (
                <select
                  value={aiModelName}
                  onChange={(e) => {
                    setAiModelName(e.target.value)
                    setAiModelOptions([])
                  }}
                  className="input-ios mt-2"
                >
                  <option value={aiModelName}>{aiModelName || '手动输入模型'}</option>
                  {aiModelOptions
                    .filter((model) => model.id !== aiModelName)
                    .map((model) => (
                      <option key={model.id} value={model.id}>{model.id}</option>
                    ))}
                </select>
              )}
            </div>
          </div>

          <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-700">
            <div className="mb-3 text-sm font-medium text-slate-700 dark:text-slate-200">备用通道</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="input-group">
                <label className="input-label">备用服务商</label>
                <select
                  value={aiFallbackProviderType}
                  onChange={(e) => {
                    setAiFallbackProviderType(e.target.value as AIProviderType)
                    setAiFallbackModelOptions([])
                  }}
                  className="input-ios"
                >
                  {AI_PROVIDER_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </div>
              <div className="input-group">
                <label className="input-label">备用API地址</label>
                <input
                  value={aiFallbackBaseUrl}
                  onChange={(e) => {
                    setAiFallbackBaseUrl(e.target.value)
                    setAiFallbackModelOptions([])
                  }}
                  className="input-ios"
                  placeholder={AI_PROVIDER_DEFAULT_BASE_URLS[aiFallbackProviderType]}
                />
              </div>
              {aiFallbackProviderType === 'openai_compatible' && (
                <div className="input-group">
                  <label className="input-label">备用OpenAI端点</label>
                  <select
                    value={aiFallbackOpenAIEndpoint}
                    onChange={(e) => {
                      setAiFallbackOpenAIEndpoint(e.target.value as OpenAIEndpoint)
                      setAiFallbackModelOptions([])
                    }}
                    className="input-ios"
                  >
                    <option value="chat_completions">Chat Completions</option>
                    <option value="responses">Responses</option>
                  </select>
                </div>
              )}
              <div className="input-group">
                <label className="input-label">备用推理强度</label>
                <select
                  value={aiFallbackReasoningEffort}
                  onChange={(e) => setAiFallbackReasoningEffort(e.target.value)}
                  className="input-ios"
                >
                  <option value="">默认</option>
                  <option value="low">低</option>
                  <option value="medium">中</option>
                  <option value="high">高</option>
                </select>
              </div>
              <div className="input-group">
                <label className="input-label">备用API Key</label>
                <PasswordInput
                  value={aiFallbackApiKey}
                  onChange={(v) => {
                    setAiFallbackApiKey(v)
                    setAiFallbackApiKeyCleared(false)
                    setAiFallbackModelOptions([])
                  }}
                  placeholder={aiFallbackApiKeyConfigured ? '已配置，如需替换请输入新Key' : '可选'}
                  inputBaseClassName="input-ios pr-10"
                  buttonClassName="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                  visible={showAIKey}
                  onVisibleChange={setShowAIKey}
                  showLabel="显示"
                  hideLabel="隐藏"
                />
              </div>
              <div className="input-group">
                <div className="input-label flex items-center justify-between">
                  <span>备用模型名称</span>
                  <button
                    type="button"
                    onClick={() => void handleFetchAIModels('fallback')}
                    disabled={aiFallbackModelsLoading || aiFallbackProviderType === 'dashscope_app'}
                    className="text-xs text-blue-500 hover:text-blue-600 disabled:text-slate-400 disabled:cursor-not-allowed flex items-center gap-1"
                  >
                    {aiFallbackModelsLoading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                    获取模型
                  </button>
                </div>
                <input
                  value={aiFallbackModelName}
                  onChange={(e) => setAiFallbackModelName(e.target.value)}
                  className="input-ios"
                  placeholder="可选"
                />
                {aiFallbackModelOptions.length > 0 && (
                  <select
                    value={aiFallbackModelName}
                    onChange={(e) => {
                      setAiFallbackModelName(e.target.value)
                      setAiFallbackModelOptions([])
                    }}
                    className="input-ios mt-2"
                  >
                    <option value={aiFallbackModelName}>{aiFallbackModelName || '手动输入模型'}</option>
                    {aiFallbackModelOptions
                      .filter((model) => model.id !== aiFallbackModelName)
                      .map((model) => (
                        <option key={model.id} value={model.id}>{model.id}</option>
                      ))}
                  </select>
                )}
              </div>
            </div>
            <button
              type="button"
              onClick={() => {
                setAiFallbackApiKey('')
                setAiFallbackApiKeyCleared(true)
              }}
              className="mt-2 text-xs text-rose-500 hover:text-rose-600 dark:text-rose-400 dark:hover:text-rose-300"
            >
              清空备用Key
            </button>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              onClick={handleSaveAIConfig}
              disabled={savingAIConfig}
              className="btn-ios-primary"
            >
              {savingAIConfig ? <ButtonLoading /> : <Save className="w-4 h-4" />}
              保存AI配置
            </button>
            <button
              onClick={handleTestAIConfig}
              disabled={aiTesting}
              className="btn-ios-secondary"
            >
              {aiTesting ? <ButtonLoading /> : <Bot className="w-4 h-4" />}
              流式测试
            </button>
          </div>
          {(aiTesting || aiTestOutput) && (
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
              <div className="mb-1 text-xs text-slate-400">流式测试输出</div>
              <div className="min-h-[40px] whitespace-pre-wrap break-words">{aiTestOutput || '等待模型返回...'}</div>
            </div>
          )}
        </div>
      </div>

      {/* 数据云端备份状态（仅本地客户端，全自动无需操作） */}
      {isLocalElectronClientRuntime() && (
        <div className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">
              <Cloud className="w-4 h-4" />
              数据云端备份
            </h2>
          </div>
          <div className="vben-card-body space-y-3">
            <div className="flex items-center gap-2 text-sm text-emerald-600 dark:text-emerald-400">
              <span className="relative flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75"></span>
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500"></span>
              </span>
              自动备份已开启
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
              账号、卡券、商品、素材、自动回复规则等核心数据会<strong>自动加密</strong>后备份到云端（每 30 分钟一次，退出软件时也会备份），全程无需操作。
              换设备或重装后登录同一账号，<strong>自动从云端恢复</strong>。
            </p>
            {lastBackupAt && (
              <p className="text-xs text-slate-400 dark:text-slate-500">
                上次云端备份：{new Date(lastBackupAt).toLocaleString('zh-CN')}
              </p>
            )}
          </div>
        </div>
      )}

      {/* 修改密码 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <Key className="w-4 h-4" />
            修改密码
          </h2>
        </div>
        <div className="vben-card-body space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="input-group">
              <label className="input-label">当前密码</label>
              <input
                type="password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                placeholder="请输入当前密码"
                className="input-ios"
              />
            </div>
            <div />
            <div className="input-group">
              <label className="input-label">新密码</label>
              <input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="请输入新密码（至少6位）"
                className="input-ios"
              />
            </div>
            <div className="input-group">
              <label className="input-label">确认新密码</label>
              <input
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="请再次输入新密码"
                className="input-ios"
              />
            </div>
          </div>
          <button
            onClick={handleChangePassword}
            disabled={changingPassword}
            className="btn-ios-primary"
          >
            {changingPassword ? <ButtonLoading /> : <Key className="w-4 h-4" />}
            修改密码
          </button>
        </div>
      </div>

      {/* 重置对接码确认弹窗 */}
      <ConfirmModal
        isOpen={resetConfirmOpen}
        title="重置对接码"
        message="确定要重置对接码吗？重置后旧对接码将失效，请确保已通知相关分销商。"
        confirmText="确定重置"
        cancelText="取消"
        type="warning"
        loading={resettingDockCode}
        onConfirm={handleResetDockCode}
        onCancel={() => setResetConfirmOpen(false)}
      />

      {/* 更换分销秘钥确认弹窗 */}
      <ConfirmModal
        isOpen={secretKeyResetConfirmOpen}
        title="更换秘钥"
        message="确定要更换分销秘钥吗？更换后将生成新的32位秘钥，旧秘钥立即失效。"
        confirmText="确定更换"
        cancelText="取消"
        type="warning"
        loading={resettingSecretKey}
        onConfirm={handleResetSecretKey}
        onCancel={() => setSecretKeyResetConfirmOpen(false)}
      />

      {/* 结算记录弹窗 */}
      {showSettlementModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="flex h-[80vh] w-full max-w-5xl flex-col rounded-2xl bg-white p-6 shadow-2xl dark:bg-slate-900">
            <div className="mb-4 flex items-center justify-between gap-3">
              <div>
                <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-100">结算记录</h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">按实际创建时间倒序显示，最新申请排在最前面</p>
              </div>
              <div className="flex items-center gap-2">
                <button onClick={() => loadSettlementRecords(settlementPage, settlementPageSize)} className="btn-ios-secondary text-sm" disabled={settlementLoading}>
                  <RefreshCw className={`w-4 h-4 ${settlementLoading ? 'animate-spin' : ''}`} />
                  刷新
                </button>
                <button
                  onClick={() => setShowSettlementModal(false)}
                  className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
              <div className="h-full overflow-auto">
                <table className="table-ios">
                  <thead>
                    <tr>
                      <th>记录ID</th>
                      <th>提现金额</th>
                      <th>支付宝账号</th>
                      <th>收款姓名</th>
                      <th>状态</th>
                      <th>拒绝原因</th>
                      <th>创建时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {settlementLoading ? (
                      <tr>
                        <td colSpan={7}>
                          <div className="py-10 text-center text-sm text-slate-500">加载中...</div>
                        </td>
                      </tr>
                    ) : settlementRecords.length === 0 ? (
                      <tr>
                        <td colSpan={7}>
                          <div className="py-10 text-center text-sm text-slate-500">暂无结算记录</div>
                        </td>
                      </tr>
                    ) : (
                      settlementRecords.map((record) => (
                        <tr key={record.id}>
                          <td>{record.id}</td>
                          <td>¥{record.amount}</td>
                          <td>{record.alipay_id || '-'}</td>
                          <td>{record.alipay_name || '-'}</td>
                          <td>
                            <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${
                              record.status === 'pending_review' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400' :
                              record.status === 'approved' ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400' :
                              record.status === 'paid' ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400' :
                              'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                            }`}>
                              {record.status === 'pending_review' ? '待审核' : record.status === 'approved' ? '已通过' : record.status === 'paid' ? '已打款' : '已拒绝'}
                            </span>
                          </td>
                          <td className="max-w-[200px] truncate text-red-600 dark:text-red-400" title={record.reject_reason || ''}>
                            {record.reject_reason || '-'}
                          </td>
                          <td className="whitespace-nowrap">{record.created_at ? new Date(record.created_at).toLocaleString('zh-CN') : '-'}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            <PaginationBar
              page={settlementPage}
              totalPages={settlementTotalPages}
              total={settlementTotal}
              loading={settlementLoading}
              pageSize={settlementPageSize}
              onPageChange={(p) => void loadSettlementRecords(p, settlementPageSize)}
              onPageSizeChange={(size) => {
                setSettlementPageSize(size)
                void loadSettlementRecords(1, size)
              }}
              variant="text"
              bordered
            />
          </div>
        </div>
      )}

      {/* 提现弹窗 */}
      {showWithdrawModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl dark:bg-slate-900">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-100">申请提现</h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">提现后将立即扣减余额，并生成待审核结算记录</p>
              </div>
              <button
                onClick={() => {
                  if (withdrawing) return
                  setShowWithdrawModal(false)
                }}
                className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-4">
              <div className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                <div>当前余额：¥{balance || '0.00'}</div>
                <div className="mt-1">
                  支付宝账号：{alipayAccount || '未绑定'}
                </div>
                <div className="mt-1">
                  收款姓名：{alipayName || '未绑定'}
                </div>
                {withdrawMinAmount && Number(withdrawMinAmount) > 0 && (
                  <div className="mt-1 text-amber-600 dark:text-amber-400">
                    最低提现金额：¥{withdrawMinAmount}
                  </div>
                )}
              </div>
              <div>
                <label className="input-label">提现金额（元）</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={withdrawAmount}
                  onChange={(e) => setWithdrawAmount(e.target.value)}
                  placeholder="请输入提现金额"
                  className="input-ios"
                  autoFocus
                />
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                提现提交后会同步扣减余额、写入资金流水，并生成状态为“待审核”的结算记录。
              </p>
              <div className="flex justify-end gap-3">
                <button
                  onClick={() => setShowWithdrawModal(false)}
                  className="btn-ios-secondary"
                  disabled={withdrawing}
                >
                  取消
                </button>
                <button
                  onClick={handleWithdraw}
                  className="btn-ios-primary"
                  disabled={withdrawing}
                >
                  {withdrawing ? <ButtonLoading /> : <ArrowUpFromLine className="w-4 h-4" />}
                  确认提现
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 提现账户弹窗 */}
      {showWithdrawAccountModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl dark:bg-slate-900">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-100">提现账户</h3>
              <button
                onClick={() => setShowWithdrawAccountModal(false)}
                className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                disabled={savingWithdrawAccount}
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-4">
              <div>
                <label className="input-label">支付宝账号</label>
                <input
                  className="input-ios"
                  value={alipayAccount}
                  onChange={(e) => setAlipayAccount(e.target.value)}
                  placeholder="请输入支付宝账号"
                  disabled={savingWithdrawAccount}
                />
              </div>
              <div>
                <label className="input-label">收款姓名</label>
                <input
                  className="input-ios"
                  value={alipayName}
                  onChange={(e) => setAlipayName(e.target.value)}
                  placeholder="请输入支付宝实名姓名"
                  disabled={savingWithdrawAccount}
                />
              </div>
              <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                提现申请会记录当前支付宝账号和姓名，管理员按该信息打款。提交提现后再修改账户，不会改变已提交记录。
              </div>
              <div className="flex justify-end gap-3">
                <button
                  onClick={() => setShowWithdrawAccountModal(false)}
                  className="btn-ios-secondary"
                  disabled={savingWithdrawAccount}
                >
                  取消
                </button>
                <button
                  onClick={handleSaveWithdrawAccount}
                  className="btn-ios-primary"
                  disabled={savingWithdrawAccount}
                >
                  {savingWithdrawAccount ? <ButtonLoading /> : <Save className="h-4 w-4" />}
                  保存
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 卡密购买弹窗 */}
      {showCardPurchaseModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => {
            if (!cardPurchasing) setShowCardPurchaseModal(false)
          }}
        >
          <div
            className="w-full max-w-3xl rounded-2xl bg-white p-6 shadow-2xl dark:bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between gap-3">
              <div>
                <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-100">卡密购买</h3>
              </div>
              <button
                onClick={() => setShowCardPurchaseModal(false)}
                className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                disabled={cardPurchasing}
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4">
              <div className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                当前余额：¥{balance || '0.00'}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
                <table className="table-ios">
                  <thead>
                    <tr>
                      <th>选择</th>
                      <th>卡密类型</th>
                      <th>价格</th>
                      <th>开通时长</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cardProductsLoading ? (
                      <tr>
                        <td colSpan={5}>
                          <div className="py-8 text-center text-sm text-slate-500">加载中...</div>
                        </td>
                      </tr>
                    ) : cardProducts.length === 0 ? (
                      <tr>
                        <td colSpan={5}>
                          <div className="py-8 text-center text-sm text-slate-500">暂无可购买卡密</div>
                        </td>
                      </tr>
                    ) : (
                      cardProducts.map((product) => (
                        <tr key={product.period_type}>
                          <td>
                            <input
                              type="radio"
                              checked={cardPurchasePeriod === product.period_type}
                              onChange={() => setCardPurchasePeriod(product.period_type)}
                              disabled={!product.enabled || cardPurchasing}
                            />
                          </td>
                          <td>{product.label}</td>
                          <td>{product.enabled && product.price !== null ? `¥${product.price}` : '-'}</td>
                          <td>{product.duration_text || `${product.days} 天`}</td>
                          <td>
                            <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${
                              product.enabled
                                ? 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400'
                                : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                            }`}>
                              {product.enabled ? '已开放' : '未开放'}
                            </span>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {selectedCardProduct && (
                <div className="rounded-lg bg-blue-50 p-3 text-sm text-blue-700 dark:bg-blue-900/20 dark:text-blue-300">
                  将购买 {selectedCardProduct.label}，支付 ¥{selectedCardProduct.price || '0.00'}，兑换后开通 {selectedCardProduct.duration_text || `${selectedCardProduct.days} 天`}。
                </div>
              )}

              {purchasedCard && (
                <div className="space-y-3 rounded-lg border border-green-200 bg-green-50 p-3 dark:border-green-800 dark:bg-green-900/20">
                  <div className="text-sm font-medium text-green-700 dark:text-green-300">
                    购买成功，已扣款 ¥{purchasedCard.price}，当前余额 ¥{purchasedCard.balance}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="min-w-0 flex-1 rounded-lg border border-green-200 bg-white px-3 py-2 font-mono text-sm text-slate-900 dark:border-green-800 dark:bg-slate-900 dark:text-slate-100">
                      {purchasedCard.card_code}
                    </div>
                    <button
                      onClick={handleCopyPurchasedCard}
                      className="btn-ios-secondary text-sm"
                    >
                      <Copy className="w-4 h-4" />
                      复制
                    </button>
                    <button
                      onClick={handleFillPurchasedCard}
                      className="btn-ios-primary text-sm"
                    >
                      <Key className="w-4 h-4" />
                      填入兑换框
                    </button>
                  </div>
                </div>
              )}

              <div className="flex justify-end gap-3">
                <button
                  onClick={() => setShowCardPurchaseModal(false)}
                  className="btn-ios-secondary"
                  disabled={cardPurchasing}
                >
                  关闭
                </button>
                <button
                  onClick={handlePurchaseCard}
                  className="btn-ios-primary"
                  disabled={!selectedCardProduct?.enabled || cardProductsLoading || cardPurchasing}
                >
                  {cardPurchasing ? <ButtonLoading /> : <ShoppingCart className="w-4 h-4" />}
                  确认购买
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 资金流水弹窗 */}
      <FundFlowModal
        visible={showFundFlowModal}
        onClose={() => setShowFundFlowModal(false)}
      />

      {/* 充值弹窗 */}
      <RechargeModal
        visible={showRecharge}
        onClose={() => setShowRecharge(false)}
        onSuccess={loadSettings}
      />

      {/* 续期弹窗 */}
      <RenewModal
        visible={showRenew}
        unitPrice={renewPrice}
        balance={balance || '0'}
        onClose={() => setShowRenew(false)}
        onSuccess={(newExpireAt) => {
          setExpireAt(newExpireAt)
          setShowRenew(false)
          // 续期会扣减余额，刷新余额与到期日
          loadSettings()
        }}
      />
    </div>
  )
}
