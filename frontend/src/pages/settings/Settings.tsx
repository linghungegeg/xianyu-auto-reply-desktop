import { useState, useEffect, useRef, useCallback, type ElementType } from 'react'
import { Navigate } from 'react-router-dom'
import { Settings as SettingsIcon, Save, Mail, RefreshCw, Eye, EyeOff, Copy, Upload, MessageCircle, Users, Percent, CreditCard, Megaphone, Heart, Globe, CalendarClock, ChevronDown, Palette, Monitor, Wallet, Sparkles, FileText, Menu, Type, Ticket } from 'lucide-react'
import {
  buildHiddenMenuSettingsPayload,
  getHiddenMenuKeysFromSettings,
  getSystemSettings,
  normalizeAuthFooterAdSettings,
  normalizeDisclaimerSettings,
  normalizeLoginBrandingSettings,
  updateAuthFooterAdSettings,
  updateSystemSettings,
  updateDisclaimerSettings,
  updateLoginBrandingSettings,
  updateProxySettings,
  updateDistributionSettings,
  updateThemeAppearanceSettings,
  updateThemeFontSettings,
  testEmailSend,
  uploadQrcode,
  getQrcodeUrl,
} from '@/api/settings'
import { useUIStore } from '@/store/uiStore'
import { useAuthStore } from '@/store/authStore'
import { PageLoading, ButtonLoading } from '@/components/common/Loading'
import { PasswordInput } from '@/components/common/PasswordInput'
import { getApiErrorMessage } from '@/utils/apiError'
import { copyToClipboard } from '@/utils/clipboard'
import { fetchAIModels, testAIProviderConnectionStream, AI_PROVIDER_DEFAULT_BASE_URLS, type AIModelOption, type AIProviderType } from '@/api/accounts'
import { ACTIVATION_CARD_PERIOD_OPTIONS } from '@/api/activation'
import { IS_CLOUD_ADMIN_FRONTEND } from '@/config/navigation'
import { publishHotfix } from '@/api/version'
import { applyThemeSettings, normalizeThemeAppearanceSettings, normalizeThemeFontSettings } from '@/utils/theme'
import { DisclaimerSettingsCard } from './DisclaimerSettingsCard'
import { AuthFooterAdSettingsCard } from './AuthFooterAdSettingsCard'
import { LoginBrandingSettingsCard } from './LoginBrandingSettingsCard'
import { MenuVisibilitySettings } from './MenuVisibilitySettings'
import { ThemeAppearanceSettingsCard } from './ThemeAppearanceSettingsCard'
import { ThemeFontSettingsCard } from './ThemeFontSettingsCard'
import { ServiceRestartCard } from './ServiceRestartCard'
import { PasswordLoginModeSetting } from './PasswordLoginModeSetting'
import { SliderModeSetting } from './SliderModeSetting'
import { TokenApiModeSetting } from './TokenApiModeSetting'
import { useMenuVisibilityStore } from '@/store/menuVisibilityStore'
import type {
  AuthFooterAdSettings,
  DisclaimerSettings,
  LoginBrandingSettings,
  SystemSettings,
  ThemeAppearanceSettings,
  ThemeColorPreset,
  ThemeEffect,
  ThemeFontFamily,
  ThemeFontSettings,
} from '@/types'

export function Settings() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated, user } = useAuthStore()
  const { isExeMode, setHiddenMenuKeys, setIsExeMode } = useMenuVisibilityStore()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [loginBrandingSaving, setLoginBrandingSaving] = useState(false)
  const [authFooterAdSaving, setAuthFooterAdSaving] = useState(false)
  const [disclaimerSaving, setDisclaimerSaving] = useState(false)
  const [hiddenMenuSaving, setHiddenMenuSaving] = useState(false)
  const [themeAppearanceSaving, setThemeAppearanceSaving] = useState(false)
  const [themeFontSaving, setThemeFontSaving] = useState(false)
  // 代理设置独立保存状态：与页面右上角"保存设置"按钮的 saving 分离，互不影响
  const [proxySaving, setProxySaving] = useState(false)
  // 分销设置独立保存状态：与页面右上角"保存设置"按钮的 saving 分离，互不影响
  const [distributionSaving, setDistributionSaving] = useState(false)
  // 用户到期/续期设置独立保存状态
  const [userExpirySaving, setUserExpirySaving] = useState(false)
  const [activationCardPriceSaving, setActivationCardPriceSaving] = useState(false)
  const [aiBillingSaving, setAiBillingSaving] = useState(false)
  const [aiTestingChannel, setAiTestingChannel] = useState('')
  const [aiTestOutput, setAiTestOutput] = useState('')
  const [aiModelLoadingChannel, setAiModelLoadingChannel] = useState('')
  const [aiModelOptionsByChannel, setAiModelOptionsByChannel] = useState<Record<string, AIModelOption[]>>({})
  const [versionSaving, setVersionSaving] = useState(false)
  // 热更包上传状态
  const [hotfixUploading, setHotfixUploading] = useState(false)
  const [hotfixFromVersions, setHotfixFromVersions] = useState('')
  const hotfixFileInputRef = useRef<HTMLInputElement>(null)
  const [systemSettingsExpanded, setSystemSettingsExpanded] = useState(true)
  const [activeAdminSettingsSection, setActiveAdminSettingsSection] = useState<AdminSettingsSectionKey>('core')
  const [settings, setSettings] = useState<SystemSettings | null>(null)
  const savedSettingsRef = useRef<SystemSettings | null>(null)

  const [showThirdPartyPaymentSecrets, setShowThirdPartyPaymentSecrets] = useState(false)

  // 群二维码状态
  const [wechatQrcode, setWechatQrcode] = useState<string>('')
  const [qqQrcode, setQqQrcode] = useState<string>('')
  const [wechatOfficialQrcode, setWechatOfficialQrcode] = useState<string>('')
  const [telegramQrcode, setTelegramQrcode] = useState<string>('')
  const [rewardQrcode, setRewardQrcode] = useState<string>('')
  const [uploadingWechat, setUploadingWechat] = useState(false)
  const [uploadingQq, setUploadingQq] = useState(false)
  const [uploadingWechatOfficial, setUploadingWechatOfficial] = useState(false)
  const [uploadingTelegram, setUploadingTelegram] = useState(false)
  const [uploadingReward, setUploadingReward] = useState(false)
  const wechatFileRef = useRef<HTMLInputElement>(null)
  const qqFileRef = useRef<HTMLInputElement>(null)
  const wechatOfficialFileRef = useRef<HTMLInputElement>(null)
  const telegramFileRef = useRef<HTMLInputElement>(null)
  const rewardFileRef = useRef<HTMLInputElement>(null)

  // 测试邮件弹窗状态
  const [showTestEmailModal, setShowTestEmailModal] = useState(false)
  const [testEmail, setTestEmail] = useState('')
  const [sendingTestEmail, setSendingTestEmail] = useState(false)
  const loginBrandingSettings = normalizeLoginBrandingSettings(settings)
  const authFooterAdSettings = normalizeAuthFooterAdSettings(settings)
  const showLocalExecutionSettings = !IS_CLOUD_ADMIN_FRONTEND && (Boolean(user?.is_admin) || isExeMode)
  const canManageSettings = Boolean(user?.is_admin) || showLocalExecutionSettings
  const disclaimerSettings = normalizeDisclaimerSettings(settings)
  const themeAppearanceSettings = normalizeThemeAppearanceSettings(settings)
  const themeFontSettings = normalizeThemeFontSettings(settings)
  type AdminSettingsSectionKey =
    | 'core'
    | 'smtp'
    | 'qrcode'
    | 'ai'
    | 'version'
    | 'appearance'
    | 'font'
    | 'branding'
    | 'footerAd'
    | 'activationCardPrice'
    | 'disclaimer'
    | 'menu'
    | 'alipay'
    | 'withdraw'
    | 'userExpiry'
    | 'adFee'
    | 'distribution'

  const adminSettingsSections: Array<{ key: AdminSettingsSectionKey; label: string; icon: ElementType }> = [
    { key: 'core', label: '基础设置', icon: SettingsIcon },
    { key: 'smtp', label: 'SMTP邮件配置', icon: Mail },
    { key: 'qrcode', label: '群二维码管理', icon: MessageCircle },
    { key: 'ai', label: 'AI生成计费', icon: Sparkles },
    { key: 'version', label: '版本提示', icon: RefreshCw },
    { key: 'appearance', label: '主题外观设置', icon: Palette },
    { key: 'font', label: '主题字体设置', icon: Type },
    { key: 'branding', label: '登录品牌设置', icon: Monitor },
    { key: 'footerAd', label: '底部广告设置', icon: Megaphone },
    { key: 'activationCardPrice', label: '卡密价格', icon: Ticket },
    { key: 'disclaimer', label: '免责声明设置', icon: FileText },
    { key: 'menu', label: '菜单显示设置', icon: Menu },
    { key: 'alipay', label: '支付配置', icon: CreditCard },
    { key: 'withdraw', label: '提现配置', icon: Wallet },
    { key: 'userExpiry', label: '用户到期设置', icon: CalendarClock },
    { key: 'adFee', label: '广告费用管理', icon: Megaphone },
    { key: 'distribution', label: '分销设置', icon: Percent },
  ]

  const getSmtpEncryptionMode = (): 'none' | 'tls' | 'ssl' => {
    if (settings?.smtp_use_ssl) return 'ssl'
    if (settings?.smtp_use_tls) return 'tls'
    const port = Number(settings?.smtp_port || 587)
    if (port === 465 || port === 994) return 'ssl'
    if (port === 587) return 'tls'
    return 'none'
  }

  const handleSmtpEncryptionModeChange = (mode: 'none' | 'tls' | 'ssl') => {
    setSettings(s => s ? {
      ...s,
      smtp_use_tls: mode === 'tls',
      smtp_use_ssl: mode === 'ssl',
    } : null)
  }

  const loadSettings = async () => {
    if (!_hasHydrated || !isAuthenticated || !token || !canManageSettings) return
    try {
      setLoading(true)
      const result = await getSystemSettings()
      if (result.success && result.data) {
        applyThemeSettings(result.data)
        setSettings(result.data)
        savedSettingsRef.current = result.data
        const effectiveExeMode = isExeMode || Boolean(result.data['runtime.is_exe_mode'])
        setIsExeMode(effectiveExeMode)
        setHiddenMenuKeys(getHiddenMenuKeysFromSettings(result.data))
      }
      // 加载群二维码
      const [wechatRes, qqRes, wechatOfficialRes, telegramRes, rewardRes] = await Promise.all([
        getQrcodeUrl('wechat'),
        getQrcodeUrl('qq'),
        getQrcodeUrl('wechat_official'),
        getQrcodeUrl('telegram'),
        getQrcodeUrl('reward')
      ])
      if (wechatRes.success && wechatRes.data?.image_url) {
        setWechatQrcode(wechatRes.data.image_url)
      }
      if (qqRes.success && qqRes.data?.image_url) {
        setQqQrcode(qqRes.data.image_url)
      }
      if (wechatOfficialRes.success && wechatOfficialRes.data?.image_url) {
        setWechatOfficialQrcode(wechatOfficialRes.data.image_url)
      }
      if (telegramRes.success && telegramRes.data?.image_url) {
        setTelegramQrcode(telegramRes.data.image_url)
      }
      if (rewardRes.success && rewardRes.data?.image_url) {
        setRewardQrcode(rewardRes.data.image_url)
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载系统设置失败') })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!_hasHydrated || !isAuthenticated || !token) return
    if (!canManageSettings) {
      setLoading(false)
      return
    }
    loadSettings()
  }, [_hasHydrated, isAuthenticated, token, canManageSettings])

  const handleSave = async () => {
    if (!settings) return
    const savedSettings = savedSettingsRef.current
    const changedSettings = Object.entries(settings).reduce<Partial<SystemSettings>>((payload, [key, value]) => {
      if (value === undefined || value === null) return payload
      if (savedSettings && Object.is(savedSettings[key], value)) return payload
      payload[key] = value
      return payload
    }, {})
    if (Object.keys(changedSettings).length === 0) {
      addToast({ type: 'success', message: '设置保存成功' })
      return
    }
    try {
      setSaving(true)
      const result = await updateSystemSettings(changedSettings)
      if (result.success) {
        applyThemeSettings(settings)
        setHiddenMenuKeys(getHiddenMenuKeysFromSettings(settings))
        savedSettingsRef.current = settings
        addToast({ type: 'success', message: '设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存设置失败') })
    } finally {
      setSaving(false)
    }
  }

  const handleLoginBrandingChange = (key: keyof LoginBrandingSettings, value: string) => {
    setSettings((current) => ({
      ...(current ?? {}),
      [key]: value,
    }))
  }

  const handleLoginBrandingSave = async () => {
    if (!settings) {
      return
    }

    try {
      setLoginBrandingSaving(true)
      const result = await updateLoginBrandingSettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '登录品牌设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '登录品牌设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '登录品牌设置保存失败') })
    } finally {
      setLoginBrandingSaving(false)
    }
  }

  const handleAuthFooterAdChange = (key: keyof AuthFooterAdSettings, value: string) => {
    setSettings((current) => ({
      ...(current ?? {}),
      [key]: value,
    }))
  }

  const handleAuthFooterAdSave = async () => {
    if (!settings) {
      return
    }

    try {
      setAuthFooterAdSaving(true)
      const result = await updateAuthFooterAdSettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '底部广告设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '底部广告设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '底部广告设置保存失败') })
    } finally {
      setAuthFooterAdSaving(false)
    }
  }

  const handleThemeAppearanceChange = (key: keyof ThemeAppearanceSettings, value: ThemeEffect | ThemeColorPreset) => {
    setSettings((current) => {
      const nextSettings = {
        ...(current ?? {}),
        [key]: value,
      }
      applyThemeSettings(nextSettings)
      return nextSettings
    })
  }

  const handleThemeAppearanceSave = async () => {
    if (!settings) {
      return
    }

    try {
      setThemeAppearanceSaving(true)
      const result = await updateThemeAppearanceSettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '主题外观保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '主题外观保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '主题外观保存失败') })
    } finally {
      setThemeAppearanceSaving(false)
    }
  }

  const handleThemeFontChange = (key: keyof ThemeFontSettings, value: ThemeFontFamily) => {
    setSettings((current) => {
      const nextSettings = {
        ...(current ?? {}),
        [key]: value,
      }
      applyThemeSettings(nextSettings)
      return nextSettings
    })
  }

  const handleThemeFontSave = async () => {
    if (!settings) {
      return
    }

    try {
      setThemeFontSaving(true)
      const result = await updateThemeFontSettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '主题字体保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '主题字体保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '主题字体保存失败') })
    } finally {
      setThemeFontSaving(false)
    }
  }

  const handleDisclaimerChange = (key: keyof DisclaimerSettings, value: string) => {
    setSettings((current) => ({
      ...(current ?? {}),
      [key]: value,
    }))
  }

  const handleDisclaimerSave = async () => {
    if (!settings) {
      return
    }

    try {
      setDisclaimerSaving(true)
      const result = await updateDisclaimerSettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '免责声明保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '免责声明保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '免责声明保存失败') })
    } finally {
      setDisclaimerSaving(false)
    }
  }

  // 代理设置独立保存：只 PUT proxy.api_url / proxy.enabled 两个键
  // 不使用页面右上角"保存设置"按钮，避免影响其他未改动的设置
  const handleProxySave = async () => {
    if (!settings) {
      return
    }

    // 业务校验：开启代理前必须先填写代理 API 的 URL
    // 用 trim 判断仅空白字符的输入也当作"未配置"，否则开启后调用方拿到无效 URL
    const apiUrl = ((settings['proxy.api_url'] as string) || '').trim()
    const enabled = Boolean(settings['proxy.enabled'])
    if (enabled && !apiUrl) {
      addToast({ type: 'error', message: '开启代理前请先填写代理 API 的 URL' })
      return
    }

    try {
      setProxySaving(true)
      const result = await updateProxySettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '代理设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '代理设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '代理设置保存失败') })
    } finally {
      setProxySaving(false)
    }
  }

  // 分销设置独立保存：只 PUT distribution.* 相关键
  // 不使用页面右上角"保存设置"按钮，避免影响其他未改动的设置
  const handleDistributionSave = async () => {
    if (!settings) {
      return
    }

    try {
      setDistributionSaving(true)
      const result = await updateDistributionSettings(settings)
      if (result.success) {
        addToast({ type: 'success', message: result.message || '分销设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '分销设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '分销设置保存失败') })
    } finally {
      setDistributionSaving(false)
    }
  }

  // AI生成设置独立保存：只 PUT AI 超时、计费与主备通道配置
  // 不使用页面右上角"保存设置"按钮，避免影响其他未改动的设置
  const handleAiBillingSave = async () => {
    if (!settings) {
      return
    }

    const timeoutSeconds = String(settings['ai.timeout_seconds'] ?? '').trim()
    const contentPrice = String(settings['ai.price.content'] ?? '').trim()
    const imagePrice = String(settings['ai.price.image'] ?? '').trim()
    const textBaseUrl = String(settings['ai.text.base_url'] ?? '').trim()
    const textFallbackBaseUrl = String(settings['ai.text.fallback.base_url'] ?? '').trim()
    const imageBaseUrl = String(settings['ai.image.base_url'] ?? '').trim()
    const imageFallbackBaseUrl = String(settings['ai.image.fallback.base_url'] ?? '').trim()
    if (!/^\d+$/.test(timeoutSeconds) || Number(timeoutSeconds) < 5 || Number(timeoutSeconds) > 300) {
      addToast({ type: 'error', message: 'AI超时时间必须为5到300之间的整数秒' })
      return
    }
    if (!/^\d+(\.\d{1,2})?$/.test(contentPrice || '0')) {
      addToast({ type: 'error', message: '标题/文案生成单价必须为非负数字（最多两位小数）' })
      return
    }
    if (!/^\d+(\.\d{1,2})?$/.test(imagePrice || '0')) {
      addToast({ type: 'error', message: '图片生成单价必须为非负数字（最多两位小数）' })
      return
    }
    if (textBaseUrl && !/^https:\/\//.test(textBaseUrl) && !/^http:\/\/(127\.0\.0\.1|localhost)/.test(textBaseUrl)) {
      addToast({ type: 'error', message: 'AI文案主通道Base URL必须使用HTTPS；本机开发仅允许localhost' })
      return
    }
    if (textFallbackBaseUrl && !/^https:\/\//.test(textFallbackBaseUrl) && !/^http:\/\/(127\.0\.0\.1|localhost)/.test(textFallbackBaseUrl)) {
      addToast({ type: 'error', message: 'AI文案备用通道Base URL必须使用HTTPS；本机开发仅允许localhost' })
      return
    }
    if (imageBaseUrl && !/^https:\/\//.test(imageBaseUrl) && !/^http:\/\/(127\.0\.0\.1|localhost)/.test(imageBaseUrl)) {
      addToast({ type: 'error', message: 'AI图片主通道Base URL必须使用HTTPS；本机开发仅允许localhost' })
      return
    }
    if (imageFallbackBaseUrl && !/^https:\/\//.test(imageFallbackBaseUrl) && !/^http:\/\/(127\.0\.0\.1|localhost)/.test(imageFallbackBaseUrl)) {
      addToast({ type: 'error', message: 'AI图片备用通道Base URL必须使用HTTPS；本机开发仅允许localhost' })
      return
    }

    try {
      setAiBillingSaving(true)
      const result = await updateSystemSettings({
        'ai.timeout_seconds': timeoutSeconds,
        'ai.failover_enabled': Boolean(settings['ai.failover_enabled']),
        'ai.price.content': contentPrice || '0',
        'ai.price.image': imagePrice || '0',
        'ai.text.provider_type': String(settings['ai.text.provider_type'] ?? 'openai_compatible'),
        'ai.text.base_url': textBaseUrl,
        'ai.text.model_name': String(settings['ai.text.model_name'] ?? 'qwen-plus').trim() || 'qwen-plus',
        'ai.text.api_key': String(settings['ai.text.api_key'] ?? '').trim(),
        'ai.text.reasoning_effort': String(settings['ai.text.reasoning_effort'] ?? '').trim(),
        'ai.text.fallback.provider_type': String(settings['ai.text.fallback.provider_type'] ?? 'openai_compatible'),
        'ai.text.fallback.base_url': textFallbackBaseUrl,
        'ai.text.fallback.model_name': String(settings['ai.text.fallback.model_name'] ?? 'qwen-plus').trim() || 'qwen-plus',
        'ai.text.fallback.api_key': String(settings['ai.text.fallback.api_key'] ?? '').trim(),
        'ai.text.fallback.reasoning_effort': String(settings['ai.text.fallback.reasoning_effort'] ?? '').trim(),
        'ai.image.provider_type': String(settings['ai.image.provider_type'] ?? 'openai_compatible'),
        'ai.image.base_url': imageBaseUrl,
        'ai.image.model_name': String(settings['ai.image.model_name'] ?? 'gpt-image-1').trim() || 'gpt-image-1',
        'ai.image.api_key': String(settings['ai.image.api_key'] ?? '').trim(),
        'ai.image.fallback.provider_type': String(settings['ai.image.fallback.provider_type'] ?? 'openai_compatible'),
        'ai.image.fallback.base_url': imageFallbackBaseUrl,
        'ai.image.fallback.model_name': String(settings['ai.image.fallback.model_name'] ?? 'gpt-image-1').trim() || 'gpt-image-1',
        'ai.image.fallback.api_key': String(settings['ai.image.fallback.api_key'] ?? '').trim(),
      })
      if (result.success) {
        addToast({ type: 'success', message: 'AI生成设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || 'AI生成设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, 'AI生成设置保存失败') })
    } finally {
      setAiBillingSaving(false)
    }
  }

  type AdminAITextChannel = 'ai.text' | 'ai.text.fallback'

  const getAdminAIChannelName = (channel: AdminAITextChannel): string => (
    channel === 'ai.text' ? '文案主通道' : '文案备用通道'
  )

  const getAdminAIChannelPayload = (channel: AdminAITextChannel) => {
    const defaultModel = channel === 'ai.text' ? 'qwen-plus' : 'qwen-plus'
    const providerKey = `${channel}.provider_type`
    const baseUrlKey = `${channel}.base_url`
    const apiKeyKey = `${channel}.api_key`
    const modelKey = `${channel}.model_name`
    const providerType = String(settings?.[providerKey] ?? 'openai_compatible') as AIProviderType
    return {
      provider_type: providerType,
      base_url: String(settings?.[baseUrlKey] ?? '').trim() || AI_PROVIDER_DEFAULT_BASE_URLS[providerType],
      api_key: String(settings?.[apiKeyKey] ?? '').trim(),
      model_name: String(settings?.[modelKey] ?? '').trim() || defaultModel,
    }
  }

  const validateAdminAIChannel = (channel: AdminAITextChannel): ReturnType<typeof getAdminAIChannelPayload> | null => {
    const payload = getAdminAIChannelPayload(channel)
    const channelName = getAdminAIChannelName(channel)
    if (!payload.base_url) {
      addToast({ type: 'warning', message: `请先填写${channelName} Base URL` })
      return null
    }
    if (!/^https:\/\//.test(payload.base_url) && !/^http:\/\/(127\.0\.0\.1|localhost)/.test(payload.base_url)) {
      addToast({ type: 'error', message: `${channelName} Base URL必须使用HTTPS；本机开发仅允许localhost` })
      return null
    }
    if (!payload.api_key) {
      addToast({ type: 'warning', message: `请先填写${channelName} API Key` })
      return null
    }
    if (payload.provider_type !== 'dashscope_app' && !payload.model_name) {
      addToast({ type: 'warning', message: `请先填写${channelName}模型` })
      return null
    }
    return payload
  }

  const handleAdminFetchAIModels = async (channel: AdminAITextChannel) => {
    const payload = validateAdminAIChannel(channel)
    if (!payload) return
    const channelName = getAdminAIChannelName(channel)
    if (payload.provider_type === 'dashscope_app') {
      addToast({ type: 'warning', message: 'DashScope应用API不支持自动获取模型列表，请手动填写模型名称' })
      return
    }
    try {
      setAiModelLoadingChannel(channel)
      const result = await fetchAIModels({
        provider_type: payload.provider_type,
        base_url: payload.base_url,
        api_key: payload.api_key,
      })
      const models = result.data?.models ?? []
      setAiModelOptionsByChannel(prev => ({ ...prev, [channel]: models }))
      if (result.success && models.length > 0) {
        addToast({ type: 'success', message: result.message || `${channelName}获取到 ${models.length} 个模型` })
      } else {
        addToast({ type: 'warning', message: result.message || `${channelName}未获取到模型列表，请手动输入` })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, `${channelName}获取模型失败`) })
    } finally {
      setAiModelLoadingChannel('')
    }
  }

  const handleAdminTestAIConnection = async (channel: AdminAITextChannel) => {
    const payload = validateAdminAIChannel(channel)
    if (!payload) return
    const channelName = getAdminAIChannelName(channel)
    try {
      setAiTestingChannel(channel)
      setAiTestOutput('')
      const result = await testAIProviderConnectionStream(payload, (chunk) => {
        setAiTestOutput(prev => prev + chunk)
      })
      if (result.success) {
        addToast({ type: 'success', message: result.message || `${channelName}测试成功` })
      } else {
        addToast({ type: 'error', message: result.message || `${channelName}测试失败` })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, `${channelName}测试失败`) })
    } finally {
      setAiTestingChannel('')
    }
  }

  const handleUserExpirySave = async () => {
    if (!settings) {
      return
    }

    const renewPrice = String(settings['user.renew_month_price'] ?? '').trim()
    const registerDays = String(settings['user.register_default_days'] ?? '').trim()

    // 允许为空（空=未配置）；非空时必须为合法数字
    if (renewPrice !== '' && (!/^\d+(\.\d{1,2})?$/.test(renewPrice) || Number(renewPrice) <= 0)) {
      addToast({ type: 'error', message: '续期单价必须为大于0的数字（最多两位小数）' })
      return
    }
    if (registerDays !== '' && (!/^\d+$/.test(registerDays) || Number(registerDays) <= 0)) {
      addToast({ type: 'error', message: '注册默认天数必须为正整数' })
      return
    }

    try {
      setUserExpirySaving(true)
      const result = await updateSystemSettings({
        'user.renew_month_price': renewPrice,
        'user.register_default_days': registerDays,
      })
      if (result.success) {
        addToast({ type: 'success', message: '用户到期设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '用户到期设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '用户到期设置保存失败') })
    } finally {
      setUserExpirySaving(false)
    }
  }

  const handleActivationCardPriceSave = async () => {
    if (!settings) {
      return
    }

    const payload: Partial<SystemSettings> = {
      'activation_card.self_purchase_enabled': Boolean(settings['activation_card.self_purchase_enabled']),
    }
    for (const item of ACTIVATION_CARD_PERIOD_OPTIONS) {
      payload[`activation_card.price.${item.period_type}`] = String(settings[`activation_card.price.${item.period_type}`] ?? '0').trim() || '0'
      if (!item.fixedDurationText) {
        payload[`activation_card.days.${item.period_type}`] = String(settings[`activation_card.days.${item.period_type}`] ?? item.defaultDays).trim() || String(item.defaultDays)
      }
    }

    for (const [key, value] of Object.entries(payload)) {
      const textValue = String(value)
      if (key.includes('.price.') && !/^\d+(\.\d{1,2})?$/.test(textValue)) {
        addToast({ type: 'error', message: '卡密价格必须为非负数字（最多两位小数）' })
        return
      }
      if (key.includes('.days.') && (!/^\d+$/.test(textValue) || Number(textValue) <= 0 || Number(textValue) > 3650)) {
        addToast({ type: 'error', message: '卡密开通天数必须为1到3650之间的整数' })
        return
      }
    }

    try {
      setActivationCardPriceSaving(true)
      const result = await updateSystemSettings(payload)
      if (result.success) {
        savedSettingsRef.current = { ...(savedSettingsRef.current ?? {}), ...payload }
        addToast({ type: 'success', message: '卡密价格设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '卡密价格设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '卡密价格设置保存失败') })
    } finally {
      setActivationCardPriceSaving(false)
    }
  }

  const handleVersionSettingsSave = async () => {
    if (!settings) {
      return
    }

    const latest = String(settings['software.version.latest'] ?? '').trim()
    const description = String(settings['software.version.description'] ?? '').trim()
    const filename = String(settings['software.version.filename'] ?? '').trim()
    const downloadUrl = String(settings['software.version.download_url'] ?? '').trim()
    if (latest.length > 64) {
      addToast({ type: 'error', message: '版本号长度不能超过64个字符' })
      return
    }
    if (downloadUrl && !/^https:\/\//.test(downloadUrl) && !/^http:\/\/(127\.0\.0\.1|localhost)/.test(downloadUrl)) {
      addToast({ type: 'error', message: '更新下载地址必须使用HTTPS；本机开发仅允许localhost' })
      return
    }

    try {
      setVersionSaving(true)
      const result = await updateSystemSettings({
        'software.version.latest': latest,
        'software.version.description': description,
        'software.version.filename': filename,
        'software.version.download_url': downloadUrl,
        'software.version.force_update': Boolean(settings['software.version.force_update']),
      })
      if (result.success) {
        addToast({ type: 'success', message: '版本提示设置保存成功' })
      } else {
        addToast({ type: 'error', message: result.message || '版本提示设置保存失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '版本提示设置保存失败') })
    } finally {
      setVersionSaving(false)
    }
  }

  const handleHotfixUpload = async (file: File) => {
    if (!file.name.toLowerCase().endsWith('.zip')) {
      addToast({ type: 'error', message: '热更包必须是 zip 文件' })
      return
    }
    // 版本号取自表单，留空则由服务端从文件名解析
    const version = String(settings?.['software.version.latest'] ?? '').trim()
    const description = String(settings?.['software.version.description'] ?? '').trim()
    try {
      setHotfixUploading(true)
      const result = await publishHotfix(file, {
        version,
        description,
        fromVersions: hotfixFromVersions,
      })
      if (!result.success) {
        addToast({ type: 'error', message: result.message || '热更包发布失败' })
        return
      }
      const data = result.data || {}
      const sizeMB = data.size ? (data.size / 1048576).toFixed(1) : '?'
      addToast({
        type: 'success',
        message: `热更包已发布 v${data.version || version}（${sizeMB}MB），客户端下次启动即可收到更新`,
      })
      // 回填文件名与下载地址，保持与「版本提示」表单一致
      if (data.filename) {
        setSettings(s => s ? {
          ...s,
          'software.version.filename': data.filename as string,
          'software.version.latest': (data.version as string) || version,
          'software.version.download_url': `${window.location.origin}/api/v1/version/hotfix/download/${data.filename}`,
        } : s)
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '热更包发布失败') })
    } finally {
      setHotfixUploading(false)
      if (hotfixFileInputRef.current) hotfixFileInputRef.current.value = ''
    }
  }

  const handleTestEmail = useCallback(async () => {
    if (!testEmail) {
      addToast({ type: 'warning', message: '请输入测试邮箱地址' })
      return
    }
    try {
      setSendingTestEmail(true)
      const result = await testEmailSend(testEmail)
      if (result.success) {
        addToast({ type: 'success', message: '测试邮件发送成功' })
        setShowTestEmailModal(false)
        setTestEmail('')
      } else {
        addToast({ type: 'error', message: result.message || '发送测试邮件失败' })
      }
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '发送测试邮件失败') })
    } finally {
      setSendingTestEmail(false)
    }
  }, [testEmail, addToast])

  const handleHiddenMenusChange = async (keys: string[]) => {
    if (!settings || hiddenMenuSaving) {
      return
    }

    const previousKeys = getHiddenMenuKeysFromSettings(settings)
    const hiddenMenuPayload = buildHiddenMenuSettingsPayload(keys)
    const nextSettings = {
      ...settings,
      ...hiddenMenuPayload,
    }

    setSettings(nextSettings)
    setHiddenMenuKeys(keys)

    try {
      setHiddenMenuSaving(true)
      const result = await updateSystemSettings(hiddenMenuPayload)
      if (!result.success) {
        throw new Error(result.message || '隐藏菜单设置保存失败')
      }
    } catch (error) {
      const rollbackPayload = buildHiddenMenuSettingsPayload(previousKeys)
      setSettings((current) => current ? { ...current, ...rollbackPayload } : current)
      setHiddenMenuKeys(previousKeys)
      addToast({
        type: 'error',
        message: getApiErrorMessage(error, '隐藏菜单设置保存失败'),
      })
    } finally {
      setHiddenMenuSaving(false)
    }
  }

  // 上传微信群二维码
  const handleUploadWechatQrcode = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      setUploadingWechat(true)
      const result = await uploadQrcode('wechat', file)
      if (result.success && result.data?.image_url) {
        setWechatQrcode(result.data.image_url + '?t=' + Date.now())
        addToast({ type: 'success', message: '微信群二维码上传成功' })
      } else {
        addToast({ type: 'error', message: result.message || '上传失败' })
      }
    } catch {
      addToast({ type: 'error', message: '上传失败' })
    } finally {
      setUploadingWechat(false)
      e.target.value = ''
    }
  }

  // 上传QQ群二维码
  const handleUploadQqQrcode = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      setUploadingQq(true)
      const result = await uploadQrcode('qq', file)
      if (result.success && result.data?.image_url) {
        setQqQrcode(result.data.image_url + '?t=' + Date.now())
        addToast({ type: 'success', message: 'QQ群二维码上传成功' })
      } else {
        addToast({ type: 'error', message: result.message || '上传失败' })
      }
    } catch {
      addToast({ type: 'error', message: '上传失败' })
    } finally {
      setUploadingQq(false)
      e.target.value = ''
    }
  }

  // 上传微信公众号二维码
  const handleUploadWechatOfficialQrcode = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      setUploadingWechatOfficial(true)
      const result = await uploadQrcode('wechat_official', file)
      if (result.success && result.data?.image_url) {
        setWechatOfficialQrcode(result.data.image_url + '?t=' + Date.now())
        addToast({ type: 'success', message: '微信公众号二维码上传成功' })
      } else {
        addToast({ type: 'error', message: result.message || '上传失败' })
      }
    } catch {
      addToast({ type: 'error', message: '上传失败' })
    } finally {
      setUploadingWechatOfficial(false)
      e.target.value = ''
    }
  }

  // 上传TG二维码
  const handleUploadTelegramQrcode = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      setUploadingTelegram(true)
      const result = await uploadQrcode('telegram', file)
      if (result.success && result.data?.image_url) {
        setTelegramQrcode(result.data.image_url + '?t=' + Date.now())
        addToast({ type: 'success', message: 'TG二维码上传成功' })
      } else {
        addToast({ type: 'error', message: result.message || '上传失败' })
      }
    } catch {
      addToast({ type: 'error', message: '上传失败' })
    } finally {
      setUploadingTelegram(false)
      e.target.value = ''
    }
  }

  // 上传赞赏码
  const handleUploadRewardQrcode = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      setUploadingReward(true)
      const result = await uploadQrcode('reward', file)
      if (result.success && result.data?.image_url) {
        setRewardQrcode(result.data.image_url + '?t=' + Date.now())
        addToast({ type: 'success', message: '赞赏码上传成功' })
      } else {
        addToast({ type: 'error', message: result.message || '上传失败' })
      }
    } catch {
      addToast({ type: 'error', message: '上传失败' })
    } finally {
      setUploadingReward(false)
      e.target.value = ''
    }
  }

  const renderLocalExecutionSettings = () => (
    <>
      <div className="flex items-center justify-between py-3 border-t border-slate-100 dark:border-slate-700">
        <div>
          <p className="font-medium text-slate-900 dark:text-slate-100">人脸验证超时自动禁用</p>
          <p className="text-sm text-slate-500 dark:text-slate-400">关闭后人脸验证超时不会自动禁用账号</p>
        </div>
        <label className="switch-ios">
          <input
            type="checkbox"
            checked={Boolean(settings?.['account.face_verify_timeout_disable'] ?? true)}
            onChange={(e) => setSettings(s => s ? { ...s, 'account.face_verify_timeout_disable': e.target.checked } : null)}
          />
          <span className="switch-slider"></span>
        </label>
      </div>
      <PasswordLoginModeSetting
        value={settings?.['password_login.mode']}
        onSaved={(mode) => setSettings((current) => (
          current ? { ...current, 'password_login.mode': mode } : current
        ))}
      />
      <SliderModeSetting
        value={settings?.['captcha.slider_mode']}
        onSaved={(mode) => setSettings((current) => (
          current ? { ...current, 'captcha.slider_mode': mode } : current
        ))}
      />
      <TokenApiModeSetting
        value={settings?.['token.api_mode']}
        remoteUrl={settings?.['token.remote_url']}
        remoteSecretKey={settings?.['token.remote_secret_key']}
        onSaved={(mode, remoteUrl, remoteSecretKey) => setSettings((current) => (
          current
            ? {
                ...current,
                'token.api_mode': mode,
                'token.remote_url': remoteUrl ?? String(current['token.remote_url'] || ''),
                'token.remote_secret_key': remoteSecretKey ?? String(current['token.remote_secret_key'] || ''),
              }
            : current
        ))}
      />
    </>
  )

  if (!canManageSettings) {
    return <Navigate to="/dashboard" replace />
  }

  if (loading) {
    return <PageLoading />
  }

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="page-header flex-between flex-wrap gap-4">
        <div>
          <h1 className="page-title">{user?.is_admin ? '系统设置' : '运行设置'}</h1>
          <p className="page-description">{user?.is_admin ? '配置系统全局设置' : '管理本机服务和执行策略'}</p>
        </div>
        <div className="flex gap-2">
          <button onClick={loadSettings} className="btn-ios-secondary">
            <RefreshCw className="w-4 h-4" />
            刷新
          </button>
          {user?.is_admin && (
            <button onClick={handleSave} disabled={saving} className="btn-ios-primary">
              {saving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
              保存设置
            </button>
          )}
        </div>
      </div>

      {user?.is_admin && (
        <div className="vben-card overflow-hidden">
          <button
            type="button"
            onClick={() => setSystemSettingsExpanded((value) => !value)}
            className="vben-card-header w-full flex items-center justify-between gap-3 text-left"
          >
            <div className="flex items-center gap-3 min-w-0">
              <SettingsIcon className="w-4 h-4 flex-shrink-0" />
              <div className="min-w-0">
                <h2 className="vben-card-title">系统设置</h2>
              </div>
            </div>
            <ChevronDown className={`w-4 h-4 transition-transform ${systemSettingsExpanded ? 'rotate-180' : ''}`} />
          </button>
          {systemSettingsExpanded && (
            <div className="vben-card-body space-y-4">
              <div className="flex flex-wrap gap-2">
                {adminSettingsSections.map((section) => {
                  const active = activeAdminSettingsSection === section.key
                  const Icon = section.icon
                  return (
                    <button
                      key={section.key}
                      type="button"
                      onClick={() => setActiveAdminSettingsSection(section.key)}
                      className={`inline-flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${active
                        ? 'bg-blue-600 text-white shadow-sm'
                        : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700'
                      }`}
                    >
                      <Icon className="w-4 h-4" />
                      {section.label}
                    </button>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 服务管理：消息服务 / 后端服务 / 定时任务服务 重启 */}
      {showLocalExecutionSettings && !user?.is_admin && <ServiceRestartCard />}

      {showLocalExecutionSettings && !user?.is_admin && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <SettingsIcon className="w-4 h-4" />
                本地执行设置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              {renderLocalExecutionSettings()}
            </div>
          </div>
        </div>
      )}

      {/* 基础设置 */}
      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'core' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <SettingsIcon className="w-4 h-4" />
                基础设置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <div className="flex items-center justify-between py-3 border-b border-slate-100 dark:border-slate-700">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">允许用户注册</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">开启后允许新用户注册账号</p>
                </div>
                <label className="switch-ios">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.registration_enabled ?? false)}
                    onChange={(e) => setSettings(s => s ? { ...s, registration_enabled: e.target.checked } : null)}
                  />
                  <span className="switch-slider"></span>
                </label>
              </div>
              <div className="flex items-center justify-between py-3">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">显示默认登录信息</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">登录页面显示默认账号密码提示</p>
                </div>
                <label className="switch-ios">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.show_default_login_info ?? false)}
                    onChange={(e) => setSettings(s => s ? { ...s, show_default_login_info: e.target.checked } : null)}
                  />
                  <span className="switch-slider"></span>
                </label>
              </div>
              <div className="flex items-center justify-between py-3 border-t border-slate-100 dark:border-slate-700">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">登录滑动验证码</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">账号密码登录时要求完成滑动验证</p>
                </div>
                <label className="switch-ios">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.login_captcha_enabled ?? true)}
                    onChange={(e) => setSettings(s => s ? { ...s, login_captcha_enabled: e.target.checked } : null)}
                  />
                  <span className="switch-slider"></span>
                </label>
              </div>
              <div className="flex items-center justify-between py-3 border-t border-slate-100 dark:border-slate-700">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">邮箱验证码图形校验</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">发送注册和登录邮箱验证码前要求完成图形验证码</p>
                </div>
                <label className="switch-ios">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.email_captcha_enabled ?? true)}
                    onChange={(e) => setSettings(s => s ? { ...s, email_captcha_enabled: e.target.checked } : null)}
                  />
                  <span className="switch-slider"></span>
                </label>
              </div>
              <div className="flex items-center justify-between py-3 border-t border-slate-100 dark:border-slate-700">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">日志保留天数</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">所有模块日志保留天数，修改后实时生效（1~365天）</p>
                </div>
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={settings?.['log.retention_days'] || '7'}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d+$/.test(val)) {
                      setSettings(s => s ? { ...s, 'log.retention_days': val } : null)
                    }
                  }}
                  className="input-ios w-24 text-center"
                />
              </div>
            </div>
          </div>
        </div>
      )}

      {/* SMTP邮件配置 */}
      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'smtp' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <Mail className="w-4 h-4" />
                SMTP邮件配置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置SMTP服务器用于发送注册验证码等邮件通知</p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="input-group">
                  <label className="input-label">SMTP服务器</label>
                  <input
                    type="text"
                    value={settings?.smtp_server || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, smtp_server: e.target.value } : null)}
                    placeholder="smtp.qq.com"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">SMTP端口</label>
                  <input
                    type="number"
                    value={settings?.smtp_port || 587}
                    onChange={(e) => setSettings(s => s ? { ...s, smtp_port: parseInt(e.target.value) } : null)}
                    placeholder="587"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">加密方式</label>
                  <select
                    value={getSmtpEncryptionMode()}
                    onChange={(e) => handleSmtpEncryptionModeChange(e.target.value as 'none' | 'tls' | 'ssl')}
                    className="input-ios"
                  >
                    <option value="ssl">SSL（465）</option>
                    <option value="tls">STARTTLS（587）</option>
                    <option value="none">不加密（25）</option>
                  </select>
                </div>
                <div className="input-group">
                  <label className="input-label">SMTP登录用户名</label>
                  <input
                    type="text"
                    value={settings?.smtp_user || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, smtp_user: e.target.value } : null)}
                    placeholder="QQ邮箱填邮箱，Resend填resend"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">邮箱密码/授权码</label>
                  <PasswordInput
                    value={settings?.smtp_password || ''}
                    onChange={(v) => setSettings(s => s ? { ...s, smtp_password: v } : null)}
                    placeholder="输入密码或授权码"
                    inputBaseClassName="input-ios pr-20"
                    showLabel="显示"
                    hideLabel="隐藏"
                    rightSlot={
                      <button
                        type="button"
                        onClick={async () => {
                          if (!settings?.smtp_password) {
                            addToast({ type: 'warning', message: '密码为空，无内容可复制' })
                            return
                          }
                          const ok = await copyToClipboard(settings.smtp_password)
                          if (ok) {
                            addToast({ type: 'success', message: '已复制到剪贴板' })
                          } else {
                            addToast({ type: 'error', message: '复制失败，请手动选择文本复制' })
                          }
                        }}
                        className="p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 transition-colors"
                        title="复制"
                      >
                        <Copy className="w-4 h-4" />
                      </button>
                    }
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">发件邮箱</label>
                  <input
                    type="email"
                    value={settings?.smtp_from_email || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, smtp_from_email: e.target.value } : null)}
                    placeholder="your-email@qq.com"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">发件人显示名（可选）</label>
                  <input
                    type="text"
                    value={settings?.smtp_from || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, smtp_from: e.target.value } : null)}
                    placeholder="懒人铺货"
                    className="input-ios"
                  />
                </div>
              </div>
              <p className="text-xs text-slate-400">常用组合：QQ/网易通常使用 465 + SSL；Gmail/Outlook 通常使用 587 + STARTTLS；Resend 使用用户名 resend + API Key。</p>
              <button onClick={() => setShowTestEmailModal(true)} className="btn-ios-secondary">
                发送测试邮件
              </button>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'qrcode' && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card lg:col-span-2">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <MessageCircle className="w-4 h-4" />
                群二维码管理
              </h2>
            </div>
            <div className="vben-card-body">
              <p className="text-sm text-slate-500 dark:text-slate-400 mb-4">上传的二维码将显示在"关于"页面</p>
              <div className="grid grid-cols-5 gap-4">
                <div className="text-center">
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2 flex items-center justify-center gap-1">
                    <MessageCircle className="w-4 h-4 text-green-500" />
                    微信群
                  </p>
                  <div className="w-24 h-24 mx-auto mb-2 rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden bg-slate-50 dark:bg-slate-800">
                    {wechatQrcode ? (
                      <img src={wechatQrcode} alt="微信群" className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-slate-400 text-xs">未上传</div>
                    )}
                  </div>
                  <input
                    ref={wechatFileRef}
                    type="file"
                    accept="image/*"
                    onChange={handleUploadWechatQrcode}
                    className="hidden"
                  />
                  <button
                    onClick={() => wechatFileRef.current?.click()}
                    disabled={uploadingWechat}
                    className="btn-ios-secondary btn-sm"
                  >
                    {uploadingWechat ? <ButtonLoading /> : <Upload className="w-3 h-3" />}
                    上传
                  </button>
                </div>
                <div className="text-center">
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2 flex items-center justify-center gap-1">
                    <Users className="w-4 h-4 text-blue-500" />
                    QQ群
                  </p>
                  <div className="w-24 h-24 mx-auto mb-2 rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden bg-slate-50 dark:bg-slate-800">
                    {qqQrcode ? (
                      <img src={qqQrcode} alt="QQ群" className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-slate-400 text-xs">未上传</div>
                    )}
                  </div>
                  <input
                    ref={qqFileRef}
                    type="file"
                    accept="image/*"
                    onChange={handleUploadQqQrcode}
                    className="hidden"
                  />
                  <button
                    onClick={() => qqFileRef.current?.click()}
                    disabled={uploadingQq}
                    className="btn-ios-secondary btn-sm"
                  >
                    {uploadingQq ? <ButtonLoading /> : <Upload className="w-3 h-3" />}
                    上传
                  </button>
                </div>
                <div className="text-center">
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2 flex items-center justify-center gap-1">
                    <MessageCircle className="w-4 h-4 text-green-600" />
                    公众号
                  </p>
                  <div className="w-24 h-24 mx-auto mb-2 rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden bg-slate-50 dark:bg-slate-800">
                    {wechatOfficialQrcode ? (
                      <img src={wechatOfficialQrcode} alt="微信公众号" className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-slate-400 text-xs">未上传</div>
                    )}
                  </div>
                  <input
                    ref={wechatOfficialFileRef}
                    type="file"
                    accept="image/*"
                    onChange={handleUploadWechatOfficialQrcode}
                    className="hidden"
                  />
                  <button
                    onClick={() => wechatOfficialFileRef.current?.click()}
                    disabled={uploadingWechatOfficial}
                    className="btn-ios-secondary btn-sm"
                  >
                    {uploadingWechatOfficial ? <ButtonLoading /> : <Upload className="w-3 h-3" />}
                    上传
                  </button>
                </div>
                <div className="text-center">
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2 flex items-center justify-center gap-1">
                    <MessageCircle className="w-4 h-4 text-blue-400" />
                    Telegram
                  </p>
                  <div className="w-24 h-24 mx-auto mb-2 rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden bg-slate-50 dark:bg-slate-800">
                    {telegramQrcode ? (
                      <img src={telegramQrcode} alt="Telegram" className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-slate-400 text-xs">未上传</div>
                    )}
                  </div>
                  <input
                    ref={telegramFileRef}
                    type="file"
                    accept="image/*"
                    onChange={handleUploadTelegramQrcode}
                    className="hidden"
                  />
                  <button
                    onClick={() => telegramFileRef.current?.click()}
                    disabled={uploadingTelegram}
                    className="btn-ios-secondary btn-sm"
                  >
                    {uploadingTelegram ? <ButtonLoading /> : <Upload className="w-3 h-3" />}
                    上传
                  </button>
                </div>
                <div className="text-center">
                  <p className="text-sm font-medium text-slate-700 dark:text-slate-300 mb-2 flex items-center justify-center gap-1">
                    <Heart className="w-4 h-4 text-red-500" />
                    赞赏码
                  </p>
                  <div className="w-24 h-24 mx-auto mb-2 rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden bg-slate-50 dark:bg-slate-800">
                    {rewardQrcode ? (
                      <img src={rewardQrcode} alt="赞赏码" className="w-full h-full object-cover" />
                    ) : (
                      <div className="w-full h-full flex items-center justify-center text-slate-400 text-xs">未上传</div>
                    )}
                  </div>
                  <input
                    ref={rewardFileRef}
                    type="file"
                    accept="image/*"
                    onChange={handleUploadRewardQrcode}
                    className="hidden"
                  />
                  <button
                    onClick={() => rewardFileRef.current?.click()}
                    disabled={uploadingReward}
                    className="btn-ios-secondary btn-sm"
                  >
                    {uploadingReward ? <ButtonLoading /> : <Upload className="w-3 h-3" />}
                    上传
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'ai' && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <SettingsIcon className="w-4 h-4" />
                AI生成计费
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置 AI 生成的超时、失败切换与扣费单价。</p>
              <div className="flex items-center justify-between p-3 rounded-lg bg-slate-50 dark:bg-slate-800">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">启用备用通道</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">主通道失败后，按同一个AI任务ID顺序切换到账号备用通道。</p>
                </div>
                <label className="relative inline-flex items-center cursor-pointer">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.['ai.failover_enabled'] ?? true)}
                    onChange={(e) => setSettings(s => s ? { ...s, 'ai.failover_enabled': e.target.checked } : null)}
                    className="sr-only peer"
                  />
                  <div className="w-11 h-6 bg-slate-200 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-blue-600"></div>
                </label>
              </div>
              <div className="input-group">
                <label className="input-label">AI请求超时（秒）</label>
                <input
                  type="text"
                  value={(settings?.['ai.timeout_seconds'] as string) || '60'}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d*$/.test(val)) {
                      setSettings(s => s ? { ...s, 'ai.timeout_seconds': val } : null)
                    }
                  }}
                  placeholder="5-300"
                  className="input-ios"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="input-group">
                  <label className="input-label">标题/文案单价（元/次）</label>
                  <input
                    type="text"
                    value={(settings?.['ai.price.content'] as string) || '0'}
                    onChange={(e) => {
                      const val = e.target.value
                      if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                        setSettings(s => s ? { ...s, 'ai.price.content': val } : null)
                      }
                    }}
                    placeholder="0.00"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">图片生成单价（元/次）</label>
                  <input
                    type="text"
                    value={(settings?.['ai.price.image'] as string) || '0'}
                    onChange={(e) => {
                      const val = e.target.value
                      if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                        setSettings(s => s ? { ...s, 'ai.price.image': val } : null)
                      }
                    }}
                    placeholder="0.00"
                    className="input-ios"
                  />
                </div>
              </div>
              {(aiTestingChannel || aiTestOutput) && (
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
                  <div className="mb-1 text-xs text-slate-400">流式测试输出</div>
                  <div className="min-h-[40px] whitespace-pre-wrap break-words">{aiTestOutput || '等待模型返回...'}</div>
                </div>
              )}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="space-y-3 rounded-lg border border-slate-200 dark:border-slate-700 p-3">
                  <p className="font-medium text-slate-900 dark:text-slate-100">文案主通道</p>
                  <div className="input-group">
                    <label className="input-label">Base URL</label>
                    <input
                      type="text"
                      value={(settings?.['ai.text.base_url'] as string) || ''}
                      onChange={(e) => {
                        setSettings(s => s ? { ...s, 'ai.text.base_url': e.target.value } : null)
                        setAiModelOptionsByChannel(prev => ({ ...prev, 'ai.text': [] }))
                      }}
                      placeholder="https://api.openai.com/v1"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <div className="input-label flex items-center justify-between gap-2">
                      <span>模型</span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleAdminTestAIConnection('ai.text')}
                          disabled={Boolean(aiTestingChannel)}
                          className="text-xs text-blue-500 hover:text-blue-600 disabled:text-slate-400 disabled:cursor-not-allowed"
                        >
                          {aiTestingChannel === 'ai.text' ? '测试中...' : '测试链接'}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleAdminFetchAIModels('ai.text')}
                          disabled={Boolean(aiModelLoadingChannel)}
                          className="text-xs text-blue-500 hover:text-blue-600 disabled:text-slate-400 disabled:cursor-not-allowed"
                        >
                          {aiModelLoadingChannel === 'ai.text' ? '获取中...' : '获取模型'}
                        </button>
                      </div>
                    </div>
                    <input
                      type="text"
                      value={(settings?.['ai.text.model_name'] as string) || 'qwen-plus'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.text.model_name': e.target.value } : null)}
                      className="input-ios"
                    />
                    {(aiModelOptionsByChannel['ai.text'] || []).length > 0 && (
                      <select
                        value={(settings?.['ai.text.model_name'] as string) || 'qwen-plus'}
                        onChange={(e) => setSettings(s => s ? { ...s, 'ai.text.model_name': e.target.value } : null)}
                        className="input-ios mt-2"
                      >
                        <option value={(settings?.['ai.text.model_name'] as string) || 'qwen-plus'}>{(settings?.['ai.text.model_name'] as string) || 'qwen-plus'}</option>
                        {(aiModelOptionsByChannel['ai.text'] || []).filter(model => model.id !== ((settings?.['ai.text.model_name'] as string) || 'qwen-plus')).map(model => (
                          <option key={model.id} value={model.id}>{model.id}</option>
                        ))}
                      </select>
                    )}
                  </div>
                  <div className="input-group">
                    <label className="input-label">推理等级</label>
                    <select
                      value={(settings?.['ai.text.reasoning_effort'] as string) || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.text.reasoning_effort': e.target.value } : null)}
                      className="input-ios"
                    >
                      <option value="">不指定</option>
                      <option value="low">低</option>
                      <option value="medium">中</option>
                      <option value="high">高</option>
                    </select>
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Key</label>
                    <input
                      type="password"
                      value={(settings?.['ai.text.api_key'] as string) || ''}
                      onChange={(e) => {
                        setSettings(s => s ? { ...s, 'ai.text.api_key': e.target.value } : null)
                        setAiModelOptionsByChannel(prev => ({ ...prev, 'ai.text': [] }))
                      }}
                      placeholder="sk-..."
                      className="input-ios"
                    />
                  </div>
                </div>
                <div className="space-y-3 rounded-lg border border-slate-200 dark:border-slate-700 p-3">
                  <p className="font-medium text-slate-900 dark:text-slate-100">文案备用通道</p>
                  <div className="input-group">
                    <label className="input-label">Base URL</label>
                    <input
                      type="text"
                      value={(settings?.['ai.text.fallback.base_url'] as string) || ''}
                      onChange={(e) => {
                        setSettings(s => s ? { ...s, 'ai.text.fallback.base_url': e.target.value } : null)
                        setAiModelOptionsByChannel(prev => ({ ...prev, 'ai.text.fallback': [] }))
                      }}
                      placeholder="https://..."
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <div className="input-label flex items-center justify-between gap-2">
                      <span>模型</span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleAdminTestAIConnection('ai.text.fallback')}
                          disabled={Boolean(aiTestingChannel)}
                          className="text-xs text-blue-500 hover:text-blue-600 disabled:text-slate-400 disabled:cursor-not-allowed"
                        >
                          {aiTestingChannel === 'ai.text.fallback' ? '测试中...' : '测试链接'}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleAdminFetchAIModels('ai.text.fallback')}
                          disabled={Boolean(aiModelLoadingChannel)}
                          className="text-xs text-blue-500 hover:text-blue-600 disabled:text-slate-400 disabled:cursor-not-allowed"
                        >
                          {aiModelLoadingChannel === 'ai.text.fallback' ? '获取中...' : '获取模型'}
                        </button>
                      </div>
                    </div>
                    <input
                      type="text"
                      value={(settings?.['ai.text.fallback.model_name'] as string) || 'qwen-plus'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.text.fallback.model_name': e.target.value } : null)}
                      className="input-ios"
                    />
                    {(aiModelOptionsByChannel['ai.text.fallback'] || []).length > 0 && (
                      <select
                        value={(settings?.['ai.text.fallback.model_name'] as string) || 'qwen-plus'}
                        onChange={(e) => setSettings(s => s ? { ...s, 'ai.text.fallback.model_name': e.target.value } : null)}
                        className="input-ios mt-2"
                      >
                        <option value={(settings?.['ai.text.fallback.model_name'] as string) || 'qwen-plus'}>{(settings?.['ai.text.fallback.model_name'] as string) || 'qwen-plus'}</option>
                        {(aiModelOptionsByChannel['ai.text.fallback'] || []).filter(model => model.id !== ((settings?.['ai.text.fallback.model_name'] as string) || 'qwen-plus')).map(model => (
                          <option key={model.id} value={model.id}>{model.id}</option>
                        ))}
                      </select>
                    )}
                  </div>
                  <div className="input-group">
                    <label className="input-label">推理等级</label>
                    <select
                      value={(settings?.['ai.text.fallback.reasoning_effort'] as string) || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.text.fallback.reasoning_effort': e.target.value } : null)}
                      className="input-ios"
                    >
                      <option value="">不指定</option>
                      <option value="low">低</option>
                      <option value="medium">中</option>
                      <option value="high">高</option>
                    </select>
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Key</label>
                    <input
                      type="password"
                      value={(settings?.['ai.text.fallback.api_key'] as string) || ''}
                      onChange={(e) => {
                        setSettings(s => s ? { ...s, 'ai.text.fallback.api_key': e.target.value } : null)
                        setAiModelOptionsByChannel(prev => ({ ...prev, 'ai.text.fallback': [] }))
                      }}
                      placeholder="sk-..."
                      className="input-ios"
                    />
                  </div>
                </div>
              </div>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="space-y-3 rounded-lg border border-slate-200 dark:border-slate-700 p-3">
                  <p className="font-medium text-slate-900 dark:text-slate-100">图片主通道</p>
                  <div className="input-group">
                    <label className="input-label">Base URL</label>
                    <input
                      type="text"
                      value={(settings?.['ai.image.base_url'] as string) || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.image.base_url': e.target.value } : null)}
                      placeholder="https://api.openai.com/v1"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">模型</label>
                    <input
                      type="text"
                      value={(settings?.['ai.image.model_name'] as string) || 'gpt-image-1'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.image.model_name': e.target.value } : null)}
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Key</label>
                    <input
                      type="password"
                      value={(settings?.['ai.image.api_key'] as string) || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.image.api_key': e.target.value } : null)}
                      placeholder="sk-..."
                      className="input-ios"
                    />
                  </div>
                </div>
                <div className="space-y-3 rounded-lg border border-slate-200 dark:border-slate-700 p-3">
                  <p className="font-medium text-slate-900 dark:text-slate-100">图片备用通道</p>
                  <div className="input-group">
                    <label className="input-label">Base URL</label>
                    <input
                      type="text"
                      value={(settings?.['ai.image.fallback.base_url'] as string) || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.image.fallback.base_url': e.target.value } : null)}
                      placeholder="https://..."
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">模型</label>
                    <input
                      type="text"
                      value={(settings?.['ai.image.fallback.model_name'] as string) || 'gpt-image-1'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.image.fallback.model_name': e.target.value } : null)}
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Key</label>
                    <input
                      type="password"
                      value={(settings?.['ai.image.fallback.api_key'] as string) || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'ai.image.fallback.api_key': e.target.value } : null)}
                      placeholder="sk-..."
                      className="input-ios"
                    />
                  </div>
                </div>
              </div>
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleAiBillingSave}
                  disabled={aiBillingSaving}
                  className="btn-ios-primary"
                >
                  {aiBillingSaving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                  保存AI生成设置
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'version' && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <RefreshCw className="w-4 h-4" />
                版本提示
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置客户端检查更新返回的版本号、说明和下载地址。最新版本号留空时，继续沿用远程 version.json 检查。</p>

              {/* 热更包上传：上传后服务端自动校验、落盘并重写版本信息，
                  客户端下次启动即可收到强制更新弹窗。 */}
              <div className="rounded-lg border border-dashed border-slate-300 dark:border-slate-600 p-4 space-y-3">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium text-slate-700 dark:text-slate-200">上传热更包</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                      只含业务代码的增量包（约 7MB），上传后客户端启动即收到更新弹窗，无需重新下载完整安装包。
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => hotfixFileInputRef.current?.click()}
                    disabled={hotfixUploading}
                    className="btn-ios-primary whitespace-nowrap"
                  >
                    {hotfixUploading ? <ButtonLoading /> : <Upload className="w-4 h-4" />}
                    {hotfixUploading ? '上传中...' : '选择并上传'}
                  </button>
                  <input
                    ref={hotfixFileInputRef}
                    type="file"
                    accept=".zip,application/zip"
                    className="hidden"
                    onChange={(e) => {
                      const file = e.target.files?.[0]
                      if (file) void handleHotfixUpload(file)
                    }}
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">允许热更的来源版本（逗号分隔，留空=任意版本）</label>
                  <input
                    type="text"
                    value={hotfixFromVersions}
                    onChange={(e) => setHotfixFromVersions(e.target.value)}
                    placeholder="例如：3.0.0（留空则所有版本都能热更）"
                    className="input-ios"
                  />
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    填了具体版本后，不在列表里的客户端会被拒绝热更并提示下载完整包。
                    涉及 Python 运行时或数据库结构的改动必须填这里。
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="input-group">
                  <label className="input-label">最新版本号</label>
                  <input
                    type="text"
                    value={(settings?.['software.version.latest'] as string) || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, 'software.version.latest': e.target.value } : null)}
                    placeholder="例如：1.0.8"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">更新包文件名</label>
                  <input
                    type="text"
                    value={(settings?.['software.version.filename'] as string) || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, 'software.version.filename': e.target.value } : null)}
                    placeholder="例如：Xianyu-1.0.8.zip"
                    className="input-ios"
                  />
                </div>
              </div>
              <div className="input-group">
                <label className="input-label">下载地址</label>
                <input
                  type="text"
                  value={(settings?.['software.version.download_url'] as string) || ''}
                  onChange={(e) => setSettings(s => s ? { ...s, 'software.version.download_url': e.target.value } : null)}
                  placeholder="https://example.com/Xianyu-1.0.8.zip"
                  className="input-ios"
                />
              </div>
              <div className="input-group">
                <label className="input-label">更新说明</label>
                <textarea
                  value={(settings?.['software.version.description'] as string) || ''}
                  onChange={(e) => setSettings(s => s ? { ...s, 'software.version.description': e.target.value } : null)}
                  placeholder="请输入本次更新说明"
                  className="input-ios min-h-[92px]"
                />
              </div>
              <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
                <input
                  type="checkbox"
                  checked={Boolean(settings?.['software.version.force_update'])}
                  onChange={(e) => setSettings(s => s ? { ...s, 'software.version.force_update': e.target.checked } : null)}
                  className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                />
                强制更新
              </label>
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleVersionSettingsSave}
                  disabled={versionSaving}
                  className="btn-ios-primary"
                >
                  {versionSaving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                  保存版本提示
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'appearance' && (
        <div className="grid grid-cols-1 gap-4">
          <ThemeAppearanceSettingsCard
            settings={themeAppearanceSettings}
            saving={themeAppearanceSaving}
            onChange={handleThemeAppearanceChange}
            onSave={handleThemeAppearanceSave}
          />
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'font' && (
        <div className="grid grid-cols-1 gap-4">
          <ThemeFontSettingsCard
            settings={themeFontSettings}
            saving={themeFontSaving}
            onChange={handleThemeFontChange}
            onSave={handleThemeFontSave}
          />
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'branding' && (
        <LoginBrandingSettingsCard
          settings={loginBrandingSettings}
          saving={loginBrandingSaving}
          onChange={handleLoginBrandingChange}
          onSave={handleLoginBrandingSave}
        />
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'footerAd' && (
        <AuthFooterAdSettingsCard
          settings={authFooterAdSettings}
          saving={authFooterAdSaving}
          onChange={handleAuthFooterAdChange}
          onSave={handleAuthFooterAdSave}
        />
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'disclaimer' && (
        <DisclaimerSettingsCard
          settings={disclaimerSettings}
          saving={disclaimerSaving}
          onChange={handleDisclaimerChange}
          onSave={handleDisclaimerSave}
        />
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'menu' && (
        <MenuVisibilitySettings
          hiddenMenuKeys={getHiddenMenuKeysFromSettings(settings)}
          onChange={handleHiddenMenusChange}
          saving={hiddenMenuSaving}
        />
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'alipay' && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <CreditCard className="w-4 h-4" />
                支付配置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置默认收款方式和各支付服务商参数，用于余额充值和广告申请收款</p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="input-group">
                  <label className="input-label">默认收款方式</label>
                  <select
                    value={settings?.['payment.default_method'] || 'alipay'}
                    onChange={(e) => setSettings(s => s ? { ...s, 'payment.default_method': e.target.value as SystemSettings['payment.default_method'] } : null)}
                    className="input-ios"
                  >
                    <option value="alipay">支付宝</option>
                    <option value="wxpay">微信支付</option>
                    <option value="stripe">Stripe</option>
                    <option value="airwallex">Airwallex</option>
                  </select>
                </div>
                <div className="input-group">
                  <label className="input-label">支付宝来源</label>
                  <select
                    value={settings?.['payment.alipay_source'] || 'official_alipay'}
                    onChange={(e) => setSettings(s => s ? { ...s, 'payment.alipay_source': e.target.value as SystemSettings['payment.alipay_source'] } : null)}
                    className="input-ios"
                  >
                    <option value="official_alipay">原生支付宝</option>
                    <option value="easypay_alipay">易支付-支付宝</option>
                  </select>
                </div>
                <div className="input-group">
                  <label className="input-label">微信来源</label>
                  <select
                    value={settings?.['payment.wxpay_source'] || 'official_wxpay'}
                    onChange={(e) => setSettings(s => s ? { ...s, 'payment.wxpay_source': e.target.value as SystemSettings['payment.wxpay_source'] } : null)}
                    className="input-ios"
                  >
                    <option value="official_wxpay">原生微信支付</option>
                    <option value="easypay_wxpay">易支付-微信</option>
                  </select>
                </div>
                <div className="input-group">
                  <label className="input-label">订单超时时间（分钟）</label>
                  <input
                    type="number"
                    min={1}
                    max={1440}
                    value={settings?.['payment.order_timeout_minutes'] || '30'}
                    onChange={(e) => setSettings(s => s ? { ...s, 'payment.order_timeout_minutes': e.target.value } : null)}
                    className="input-ios"
                  />
                  <p className="text-xs text-slate-400 mt-1">单位：分钟，至少 1 分钟</p>
                </div>
                <div className="input-group">
                  <label className="input-label">第三方密钥显示</label>
                  <button
                    type="button"
                    onClick={() => setShowThirdPartyPaymentSecrets(!showThirdPartyPaymentSecrets)}
                    className="btn-ios-secondary w-fit"
                  >
                    {showThirdPartyPaymentSecrets ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    {showThirdPartyPaymentSecrets ? '隐藏密钥' : '显示密钥'}
                  </button>
                </div>
              </div>

              <div className="border-t border-slate-200 dark:border-slate-700 pt-4">
                <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-3">原生支付宝</h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="input-group">
                  <label className="input-label">应用ID（App ID）</label>
                  <input
                    type="text"
                    value={settings?.['alipay.app_id'] || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, 'alipay.app_id': e.target.value } : null)}
                    placeholder="请输入支付宝应用ID"
                    className="input-ios"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">网关地址</label>
                  <input
                    type="text"
                    value={settings?.['alipay.gateway_url'] || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, 'alipay.gateway_url': e.target.value } : null)}
                    placeholder="https://openapi.alipay.com/gateway.do"
                    className="input-ios"
                  />
                  <p className="text-xs text-slate-400 mt-1">正式环境：https://openapi.alipay.com/gateway.do，沙箱环境：https://openapi-sandbox.dl.alipaydev.com/gateway.do</p>
                </div>
                <div className="input-group md:col-span-2">
                  <label className="input-label">应用私钥</label>
                  <PasswordInput
                    multiline
                    value={settings?.['alipay.private_key'] || ''}
                    onChange={(v) => setSettings(s => s ? { ...s, 'alipay.private_key': v } : null)}
                    placeholder="请输入RSA2应用私钥"
                    inputBaseClassName="input-ios pr-10 min-h-[80px] resize-y"
                    buttonClassName="absolute right-2 top-2 p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 transition-colors"
                    showLabel="显示"
                    hideLabel="隐藏"
                  />
                </div>
                <div className="input-group md:col-span-2">
                  <label className="input-label">支付宝公钥</label>
                  <PasswordInput
                    multiline
                    value={settings?.['alipay.alipay_public_key'] || ''}
                    onChange={(v) => setSettings(s => s ? { ...s, 'alipay.alipay_public_key': v } : null)}
                    placeholder="请输入支付宝公钥"
                    inputBaseClassName="input-ios pr-10 min-h-[80px] resize-y"
                    buttonClassName="absolute right-2 top-2 p-1.5 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300 transition-colors"
                    showLabel="显示"
                    hideLabel="隐藏"
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">异步通知地址（Notify URL）</label>
                  <input
                    type="text"
                    value={settings?.['alipay.notify_url'] || ''}
                    onChange={(e) => setSettings(s => s ? { ...s, 'alipay.notify_url': e.target.value } : null)}
                    placeholder="例如：https://yourdomain.com/api/v1/payment/alipay/notify"
                    className="input-ios"
                  />
                  <p className="text-xs text-slate-400 mt-1">支付成功后支付宝回调的地址，需要外网可访问</p>
                </div>
              </div>
              </div>

              <div className="border-t border-slate-200 dark:border-slate-700 pt-4">
                <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-3">易支付（EasyPay）</h3>
                <p className="text-xs text-slate-500 dark:text-slate-400 mb-3">
                  接 7xf.cn 时，API Base 填支付平台根地址，例如 https://www.7xf.cn；若二维码接口不可用，支付模式切换为第三方收银台。
                </p>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="input-group">
                    <label className="input-label">PID</label>
                    <input
                      type="text"
                      value={settings?.['easypay.pid'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.pid': e.target.value } : null)}
                      placeholder="请输入易支付 PID"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">PKey</label>
                    <input
                      type={showThirdPartyPaymentSecrets ? 'text' : 'password'}
                      value={settings?.['easypay.pkey'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.pkey': e.target.value } : null)}
                      placeholder="请输入易支付 PKey"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Base</label>
                    <input
                      type="text"
                      value={settings?.['easypay.api_base'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.api_base': e.target.value } : null)}
                      placeholder="例如：https://www.7xf.cn"
                      className="input-ios"
                    />
                    <p className="text-xs text-slate-400 mt-1">可填写网关根地址，保存时后端会兼容 submit.php / mapi.php / api.php 后缀。</p>
                  </div>
                  <div className="input-group">
                    <label className="input-label">支付模式</label>
                    <div className="flex gap-2">
                      {([
                        ['qrcode', '二维码'],
                        ['popup', '弹窗'],
                      ] as const).map(([mode, label]) => {
                        const selected = (settings?.['easypay.payment_mode'] || 'qrcode') === mode
                        return (
                          <button
                            key={mode}
                            type="button"
                            onClick={() => setSettings(s => s ? { ...s, 'easypay.payment_mode': mode } : null)}
                            className={`h-10 px-4 rounded-lg text-sm font-medium transition-colors border ${
                              selected
                                ? 'border-blue-500 bg-blue-50 text-blue-600 dark:bg-blue-500/10 dark:text-blue-400'
                                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
                            }`}
                          >
                            {label}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                  <div className="input-group">
                    <label className="input-label">支付宝通道ID</label>
                    <input
                      type="text"
                      value={settings?.['easypay.cid_alipay'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.cid_alipay': e.target.value } : null)}
                      placeholder="可选"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">微信通道ID</label>
                    <input
                      type="text"
                      value={settings?.['easypay.cid_wxpay'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.cid_wxpay': e.target.value } : null)}
                      placeholder="可选"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">异步通知地址</label>
                    <input
                      type="text"
                      value={settings?.['easypay.notify_url'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.notify_url': e.target.value } : null)}
                      placeholder="例如：https://yourdomain.com/api/v1/payment/easypay/notify"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">同步返回地址</label>
                    <input
                      type="text"
                      value={settings?.['easypay.return_url'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'easypay.return_url': e.target.value } : null)}
                      placeholder="例如：https://yourdomain.com/payment/result"
                      className="input-ios"
                    />
                  </div>
                </div>
              </div>

              <div className="border-t border-slate-200 dark:border-slate-700 pt-4">
                <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-3">原生微信支付</h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="input-group">
                    <label className="input-label">App ID</label>
                    <input
                      type="text"
                      value={settings?.['wxpay.app_id'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.app_id': e.target.value } : null)}
                      placeholder="请输入微信支付 AppID"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">商户号</label>
                    <input
                      type="text"
                      value={settings?.['wxpay.mch_id'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.mch_id': e.target.value } : null)}
                      placeholder="请输入商户号"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group md:col-span-2">
                    <label className="input-label">商户私钥</label>
                    <textarea
                      value={settings?.['wxpay.private_key'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.private_key': e.target.value } : null)}
                      placeholder="请输入微信支付商户私钥"
                      className="input-ios min-h-[80px] resize-y"
                      style={{ WebkitTextSecurity: showThirdPartyPaymentSecrets ? 'none' : 'disc' } as React.CSSProperties}
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">APIv3 Key</label>
                    <input
                      type={showThirdPartyPaymentSecrets ? 'text' : 'password'}
                      value={settings?.['wxpay.api_v3_key'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.api_v3_key': e.target.value } : null)}
                      placeholder="32位 APIv3 Key"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">证书序列号</label>
                    <input
                      type="text"
                      value={settings?.['wxpay.cert_serial'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.cert_serial': e.target.value } : null)}
                      placeholder="请输入证书序列号"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group md:col-span-2">
                    <label className="input-label">平台公钥</label>
                    <textarea
                      value={settings?.['wxpay.public_key'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.public_key': e.target.value } : null)}
                      placeholder="请输入微信支付平台公钥"
                      className="input-ios min-h-[80px] resize-y"
                      style={{ WebkitTextSecurity: showThirdPartyPaymentSecrets ? 'none' : 'disc' } as React.CSSProperties}
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">平台公钥ID</label>
                    <input
                      type="text"
                      value={settings?.['wxpay.public_key_id'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.public_key_id': e.target.value } : null)}
                      placeholder="请输入平台公钥ID"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">异步通知地址</label>
                    <input
                      type="text"
                      value={settings?.['wxpay.notify_url'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'wxpay.notify_url': e.target.value } : null)}
                      placeholder="例如：https://yourdomain.com/api/v1/payment/wxpay/notify"
                      className="input-ios"
                    />
                  </div>
                </div>
              </div>

              <div className="border-t border-slate-200 dark:border-slate-700 pt-4">
                <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-3">Stripe</h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="input-group">
                    <label className="input-label">Secret Key</label>
                    <input
                      type={showThirdPartyPaymentSecrets ? 'text' : 'password'}
                      value={settings?.['stripe.secret_key'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'stripe.secret_key': e.target.value } : null)}
                      placeholder="sk_..."
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">Publishable Key</label>
                    <input
                      type="text"
                      value={settings?.['stripe.publishable_key'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'stripe.publishable_key': e.target.value } : null)}
                      placeholder="pk_..."
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">Webhook Secret</label>
                    <input
                      type={showThirdPartyPaymentSecrets ? 'text' : 'password'}
                      value={settings?.['stripe.webhook_secret'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'stripe.webhook_secret': e.target.value } : null)}
                      placeholder="whsec_..."
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">币种</label>
                    <input
                      type="text"
                      value={settings?.['stripe.currency'] || 'CNY'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'stripe.currency': e.target.value.toUpperCase() } : null)}
                      placeholder="CNY"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group md:col-span-2">
                    <label className="input-label">支付类型</label>
                    <div className="flex flex-wrap gap-4 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-2">
                      {[
                        ['card', '银行卡'],
                        ['link', 'Link'],
                        ['alipay', '支付宝'],
                        ['wechat_pay', '微信支付'],
                      ].map(([value, label]) => {
                        const selected = (settings?.['stripe.payment_methods'] || 'card,link,alipay,wechat_pay')
                          .split(',')
                          .map(item => item.trim())
                          .includes(value)
                        return (
                          <label key={value} className="inline-flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
                            <input
                              type="checkbox"
                              checked={selected}
                              onChange={(e) => {
                                const current = (settings?.['stripe.payment_methods'] || 'card,link,alipay,wechat_pay')
                                  .split(',')
                                  .map(item => item.trim())
                                  .filter(Boolean)
                                const next = e.target.checked
                                  ? [...current, value]
                                  : current.filter(item => item !== value)
                                setSettings(s => s ? { ...s, 'stripe.payment_methods': [...new Set(next)].join(',') } : null)
                              }}
                            />
                            {label}
                          </label>
                        )
                      })}
                    </div>
                  </div>
                </div>
              </div>

              <div className="border-t border-slate-200 dark:border-slate-700 pt-4">
                <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-200 mb-3">Airwallex</h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="input-group">
                    <label className="input-label">Client ID</label>
                    <input
                      type="text"
                      value={settings?.['airwallex.client_id'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.client_id': e.target.value } : null)}
                      placeholder="请输入 Client ID"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Key</label>
                    <input
                      type={showThirdPartyPaymentSecrets ? 'text' : 'password'}
                      value={settings?.['airwallex.api_key'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.api_key': e.target.value } : null)}
                      placeholder="请输入 API Key"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">Webhook Secret</label>
                    <input
                      type={showThirdPartyPaymentSecrets ? 'text' : 'password'}
                      value={settings?.['airwallex.webhook_secret'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.webhook_secret': e.target.value } : null)}
                      placeholder="请输入 Webhook Secret"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">API Base</label>
                    <input
                      type="text"
                      value={settings?.['airwallex.api_base'] || 'https://api.airwallex.com/api/v1'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.api_base': e.target.value } : null)}
                      placeholder="https://api.airwallex.com/api/v1"
                      className="input-ios"
                    />
                    <p className="text-xs text-slate-400 mt-1">正式环境：https://api.airwallex.com/api/v1，测试环境：https://api-demo.airwallex.com/api/v1</p>
                  </div>
                  <div className="input-group">
                    <label className="input-label">国家/地区代码</label>
                    <input
                      type="text"
                      value={settings?.['airwallex.country_code'] || 'CN'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.country_code': e.target.value.toUpperCase() } : null)}
                      placeholder="CN"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">币种</label>
                    <input
                      type="text"
                      value={settings?.['airwallex.currency'] || 'CNY'}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.currency': e.target.value.toUpperCase() } : null)}
                      placeholder="CNY"
                      className="input-ios"
                    />
                  </div>
                  <div className="input-group">
                    <label className="input-label">Account ID</label>
                    <input
                      type="text"
                      value={settings?.['airwallex.account_id'] || ''}
                      onChange={(e) => setSettings(s => s ? { ...s, 'airwallex.account_id': e.target.value } : null)}
                      placeholder="可选，单账号密钥可留空"
                      className="input-ios"
                    />
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'withdraw' && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <Mail className="w-4 h-4" />
                提现配置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置提现相关参数，用于接收提现审核通知邮件</p>
              <div className="input-group">
                <label className="input-label">提现通知邮箱</label>
                <input
                  type="email"
                  value={settings?.['withdraw.notify_email'] || ''}
                  onChange={(e) => setSettings(s => s ? { ...s, 'withdraw.notify_email': e.target.value } : null)}
                  placeholder="请输入接收提现申请通知的邮箱地址"
                  className="input-ios"
                />
                <p className="text-xs text-slate-400 mt-1">用户申请提现时，通知邮件将发送至此邮箱。未配置则禁止提现。</p>
              </div>
              <div className="input-group">
                <label className="input-label">最低提现金额（元）</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={settings?.['withdraw.min_amount'] || ''}
                  onChange={(e) => setSettings(s => s ? { ...s, 'withdraw.min_amount': e.target.value } : null)}
                  placeholder="不填则不限制最低金额"
                  className="input-ios"
                />
                <p className="text-xs text-slate-400 mt-1">用户每次提现金额不得低于此値，不填则不限制。</p>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'activationCardPrice' && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <Ticket className="w-4 h-4" />
                卡密价格
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <div className="flex flex-col gap-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="text-sm font-medium text-slate-700 dark:text-slate-200">客户端自助购买</div>
                </div>
                <label className="inline-flex items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.['activation_card.self_purchase_enabled'])}
                    onChange={(e) => setSettings(s => s ? { ...s, 'activation_card.self_purchase_enabled': e.target.checked } : null)}
                    className="h-4 w-4"
                  />
                  {settings?.['activation_card.self_purchase_enabled'] ? '已开启' : '已关闭'}
                </label>
              </div>
              <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-700">
                <table className="table-ios">
                  <thead>
                    <tr>
                      <th>卡密类型</th>
                      <th>价格（元）</th>
                      <th>开通时长</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ACTIVATION_CARD_PERIOD_OPTIONS.map((item) => (
                      <tr key={item.period_type}>
                        <td className="font-medium text-slate-700 dark:text-slate-200">{item.label}</td>
                        <td>
                          <input
                            type="text"
                            value={String(settings?.[`activation_card.price.${item.period_type}`] || '0')}
                            onChange={(e) => {
                              const val = e.target.value
                              if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                                setSettings(s => s ? { ...s, [`activation_card.price.${item.period_type}`]: val } : null)
                              }
                            }}
                            placeholder="0"
                            className="input-ios max-w-[180px]"
                          />
                        </td>
                        <td>
                          {item.fixedDurationText ? (
                            <input
                              type="text"
                              value={item.fixedDurationText}
                              disabled
                              className="input-ios max-w-[180px] bg-gray-50 dark:bg-gray-800"
                            />
                          ) : (
                            <input
                              type="text"
                              value={String(settings?.[`activation_card.days.${item.period_type}`] ?? item.defaultDays)}
                              onChange={(e) => {
                                const val = e.target.value
                                if (val === '' || /^\d{0,4}$/.test(val)) {
                                  setSettings(s => s ? { ...s, [`activation_card.days.${item.period_type}`]: val } : null)
                                }
                              }}
                              placeholder={String(item.defaultDays)}
                              className="input-ios max-w-[180px]"
                            />
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleActivationCardPriceSave}
                  disabled={activationCardPriceSaving}
                  className="btn-ios-primary"
                >
                  {activationCardPriceSaving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                  保存卡密价格
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'userExpiry' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <CalendarClock className="w-4 h-4" />
                用户到期设置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置用户续期单价与注册默认有效天数。注册默认天数留空时，新注册用户不设置到期日（永不过期）。</p>
              <div className="input-group">
                <label className="input-label">续期一个月的价格（元）</label>
                <input
                  type="text"
                  value={(settings?.['user.renew_month_price'] as string) || ''}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                      setSettings(s => s ? { ...s, 'user.renew_month_price': val } : null)
                    }
                  }}
                  placeholder="请输入续期一个月的价格，例如：30.00"
                  className="input-ios"
                />
                <p className="text-xs text-slate-400 mt-1">用户在个人设置中续期时，按「单价 × 续期月数」计算总价并扣减余额。留空则续期功能不可用。</p>
              </div>
              <div className="input-group">
                <label className="input-label">注册用户默认天数（天）</label>
                <input
                  type="text"
                  value={(settings?.['user.register_default_days'] as string) || ''}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d*$/.test(val)) {
                      setSettings(s => s ? { ...s, 'user.register_default_days': val } : null)
                    }
                  }}
                  placeholder="留空表示注册不设置到期日"
                  className="input-ios"
                />
                <p className="text-xs text-slate-400 mt-1">新用户注册时，到期日 = 注册时间 + 默认天数。留空则新用户永不过期。</p>
              </div>
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleUserExpirySave}
                  disabled={userExpirySaving}
                  className="btn-ios-primary"
                >
                  {userExpirySaving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                  保存到期设置
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'adFee' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <Megaphone className="w-4 h-4" />
                广告费用管理
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">按广告类型设置每月费用，用户申请广告时会根据此价格计算总费用</p>
              <div className="input-group">
                <label className="input-label">轮播图广告（元/月）</label>
                <input
                  type="text"
                  value={(settings?.['ad_price.carousel'] as string) || ''}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                      setSettings(s => s ? { ...s, 'ad_price.carousel': val } : null)
                    }
                  }}
                  placeholder="请输入轮播图广告每月价格"
                  className="input-ios"
                />
              </div>
              <div className="input-group">
                <label className="input-label">文字广告（元/月）</label>
                <input
                  type="text"
                  value={(settings?.['ad_price.text'] as string) || ''}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                      setSettings(s => s ? { ...s, 'ad_price.text': val } : null)
                    }
                  }}
                  placeholder="请输入文字广告每月价格"
                  className="input-ios"
                />
              </div>
            </div>
          </div>
        </div>
      )}

      {user?.is_admin && systemSettingsExpanded && activeAdminSettingsSection === 'distribution' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <Percent className="w-4 h-4" />
                分销设置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <div className="input-group">
                <label className="input-label">手续费类型</label>
                <select
                  value={settings?.['distribution.fee_type'] || 'fixed'}
                  onChange={(e) => setSettings(s => s ? { ...s, 'distribution.fee_type': e.target.value } : null)}
                  className="input-ios"
                >
                  <option value="fixed">固定金额（元）</option>
                  <option value="percent">按订单金额百分比（%）</option>
                </select>
              </div>
              <div className="input-group">
                <label className="input-label">
                  {settings?.['distribution.fee_type'] === 'percent' ? '手续费百分比（%）' : '手续费金额（元）'}
                </label>
                <input
                  type="text"
                  value={settings?.['distribution.fee_rate'] || ''}
                  onChange={(e) => {
                    const val = e.target.value
                    if (val === '' || /^\d*\.?\d{0,2}$/.test(val)) {
                      setSettings(s => s ? { ...s, 'distribution.fee_rate': val } : null)
                    }
                  }}
                  placeholder={settings?.['distribution.fee_type'] === 'percent' ? '请输入百分比，例如：5 表示 5%' : '请输入手续费金额，例如：2.00'}
                  className="input-ios"
                />
                <p className="text-xs text-slate-400 mt-1">
                  {settings?.['distribution.fee_type'] === 'percent'
                    ? '按订单金额的百分比收取手续费，例如输入 5 表示每笔收取订单金额的 5%'
                    : '分销交易时收取的固定手续费金额，例如输入 2.00 表示每笔收取 2 元'}
                </p>
              </div>
              {/* 独立保存按钮：只提交分销相关设置，不影响页面其他未改动字段 */}
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleDistributionSave}
                  disabled={distributionSaving}
                  className="btn-ios-primary"
                >
                  {distributionSaving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                  保存分销设置
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {showLocalExecutionSettings && (
        <div className="grid grid-cols-1 gap-4">
          <div className="vben-card">
            <div className="vben-card-header">
              <h2 className="vben-card-title">
                <Globe className="w-4 h-4" />
                代理设置
              </h2>
            </div>
            <div className="vben-card-body space-y-4">
              <p className="text-sm text-slate-500 dark:text-slate-400">配置网络请求的代理 API，启用后系统会通过该代理转发请求</p>
              <div className="flex items-center justify-between py-3 border-b border-slate-100 dark:border-slate-700">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">启用代理</p>
                  <p className="text-sm text-slate-500 dark:text-slate-400">开启后系统将通过下方配置的代理 API 转发网络请求</p>
                </div>
                <label className="switch-ios">
                  <input
                    type="checkbox"
                    checked={Boolean(settings?.['proxy.enabled'] ?? false)}
                    onChange={(e) => setSettings(s => s ? { ...s, 'proxy.enabled': e.target.checked } : null)}
                  />
                  <span className="switch-slider"></span>
                </label>
              </div>
              <div className="input-group">
                <label className="input-label">代理 API 的 URL</label>
                {/* 用 textarea 支持长 URL（包含较多查询参数时单行 input 显示不全） */}
                <textarea
                  value={(settings?.['proxy.api_url'] as string) || ''}
                  onChange={(e) => setSettings(s => s ? { ...s, 'proxy.api_url': e.target.value } : null)}
                  placeholder="请输入代理 API 的 URL，例如：https://example.com/proxy?token=xxx&region=cn"
                  className="input-ios min-h-[72px] resize-y break-all"
                />
                <p className="text-xs text-slate-400 mt-1">代理 API 的完整地址，支持长链接</p>
              </div>
              {/* 独立保存按钮：只提交代理两项设置，不影响页面其他未改动字段 */}
              <div className="flex justify-end pt-2">
                <button
                  onClick={handleProxySave}
                  disabled={proxySaving}
                  className="btn-ios-primary"
                >
                  {proxySaving ? <ButtonLoading /> : <Save className="w-4 h-4" />}
                  保存代理设置
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 测试邮件弹窗 */}
      {showTestEmailModal && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-slate-800 rounded-xl p-6 w-full max-w-md mx-4 shadow-xl">
            <h3 className="text-lg font-semibold text-slate-900 dark:text-slate-100 mb-4">发送测试邮件</h3>
            <div className="input-group mb-4">
              <label className="input-label">测试邮箱地址</label>
              <input
                type="email"
                value={testEmail}
                onChange={(e) => setTestEmail(e.target.value)}
                placeholder="请输入接收测试邮件的邮箱"
                className="input-ios"
                autoFocus
              />
            </div>
            <div className="flex gap-3 justify-end">
              <button
                onClick={() => {
                  setShowTestEmailModal(false)
                  setTestEmail('')
                }}
                className="btn-ios-secondary"
                disabled={sendingTestEmail}
              >
                取消
              </button>
              <button
                onClick={handleTestEmail}
                disabled={sendingTestEmail}
                className="btn-ios-primary"
              >
                {sendingTestEmail ? <ButtonLoading /> : <Mail className="w-4 h-4" />}
                发送
              </button>
            </div>
          </div>
        </div>
      )}

    </div>
  )
}
