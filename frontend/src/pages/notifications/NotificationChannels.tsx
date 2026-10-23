import { useState, useEffect } from 'react'
import type { FormEvent } from 'react'
import { motion } from 'framer-motion'
import { Bell, RefreshCw, Plus, Edit2, Trash2, Send, Settings, MessageCircle, Mail, Link, Smartphone, X, Loader2 } from 'lucide-react'
import { getNotificationChannels, deleteNotificationChannel, updateNotificationChannel, testNotificationChannel, addNotificationChannel } from '@/api/notifications'
import { useUIStore } from '@/store/uiStore'
import { useAuthStore } from '@/store/authStore'
import { PageLoading } from '@/components/common/Loading'
import { ConfirmModal } from '@/components/common/ConfirmModal'
import type { NotificationChannel } from '@/types'

// 所有支持的渠道类型配置
const channelTypes = [
  { 
    type: 'dingtalk', 
    label: '钉钉通知', 
    desc: '钉钉机器人消息', 
    icon: Bell, 
    placeholder: '{"webhook_url": "https://oapi.dingtalk.com/robot/send?access_token=..."}',
    defaultConfig: {
      webhook_url: "https://oapi.dingtalk.com/robot/send?access_token=你的access_token",
      secret: ""
    }
  },
  { 
    type: 'feishu', 
    label: '飞书通知', 
    desc: '应用机器人支持双向对话；自定义机器人仅推送', 
    icon: Send, 
    placeholder: '{"app_id": "cli_xxx", "app_secret": "xxx", "receive_id": "ou_xxx"}',
    defaultConfig: {
      app_id: "",
      app_secret: "",
      receive_id: "",
      receive_id_type: "open_id",
      webhook_url: ""
    }
  },
  { 
    type: 'bark', 
    label: 'Bark通知', 
    desc: 'iOS推送通知', 
    icon: Smartphone, 
    placeholder: '{"device_key": "xxx", "server_url": "https://api.day.app"}',
    defaultConfig: {
      device_key: "你的设备密钥",
      server_url: "https://api.day.app"
    }
  },
  { 
    type: 'email', 
    label: '邮件通知', 
    desc: 'SMTP邮件发送', 
    icon: Mail, 
    placeholder: '{"smtp_server": "...", "smtp_port": 587, "email_user": "...", "email_password": "...", "recipient_email": "..."}',
    defaultConfig: {
      smtp_server: "smtp.qq.com",
      smtp_port: 587,
      email_user: "你的邮箱@qq.com",
      email_password: "你的授权码",
      recipient_email: "接收邮箱@example.com"
    }
  },
  { 
    type: 'webhook', 
    label: 'Webhook', 
    desc: '自定义HTTP请求', 
    icon: Link, 
    defaultConfig: {
      webhook_url: "https://你的webhook地址",
      http_method: "POST",
      header_name_1: "",
      header_value_1: "",
      header_name_2: "",
      header_value_2: "",
      header_name_3: "",
      header_value_3: ""
    }
  },
  { 
    type: 'wechat', 
    label: '微信通知', 
    desc: '企业微信机器人', 
    icon: MessageCircle, 
    placeholder: '{"webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."}',
    defaultConfig: {
      webhook_url: "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=你的key"
    }
  },
  {
    type: 'telegram',
    label: 'Telegram',
    desc: 'Telegram机器人',
    icon: Send,
    placeholder: '{"bot_token": "...", "chat_id": "..."}',
    defaultConfig: {
      bot_token: "你的Bot_Token",
      chat_id: "你的Chat_ID"
    }
  },
  {
    type: 'pushplus',
    label: 'PushPlus',
    desc: '微信公众号推送',
    icon: MessageCircle,
    placeholder: '{"token": "...", "topic": "", "template": "txt"}',
    defaultConfig: {
      token: "你的token",
      topic: "",
      template: "txt"
    }
  },
] as const

type ChannelType = typeof channelTypes[number]['type']

const channelTypeLabels: Record<string, string> = Object.fromEntries(
  channelTypes.map(c => [c.type, c.label])
)

type ChannelConfigValue = string | number | boolean
type ChannelConfigForm = Record<string, ChannelConfigValue>

interface ChannelConfigField {
  key: string
  label: string
  type?: 'text' | 'password' | 'number' | 'textarea' | 'select' | 'checkbox'
  placeholder?: string
  required?: boolean
  options?: Array<{ value: string; label: string }>
}

const channelConfigFields: Record<ChannelType, ChannelConfigField[]> = {
  dingtalk: [
    { key: 'webhook_url', label: 'Webhook URL', placeholder: 'https://oapi.dingtalk.com/robot/send?access_token=...', required: true },
    { key: 'secret', label: '加签密钥', type: 'password', placeholder: '可选' },
  ],
  feishu: [
    { key: 'app_id', label: '应用 App ID', placeholder: 'cli_xxx（填了才支持双向对话）' },
    { key: 'app_secret', label: '应用 App Secret', type: 'password', placeholder: '飞书应用的密钥' },
    { key: 'receive_id', label: '默认接收者', placeholder: 'ou_xxx / 邮箱 / chat_id' },
    { key: 'receive_id_type', label: '接收者类型', placeholder: 'open_id（默认）/ email / chat_id' },
    { key: 'webhook_url', label: 'Webhook URL（可选）', placeholder: '仅单向推送时使用' },
    { key: 'secret', label: '加签密钥（可选）', type: 'password', placeholder: '仅 webhook 需要' },
  ],
  bark: [
    { key: 'device_key', label: '设备密钥', placeholder: 'Bark device key', required: true },
    { key: 'server_url', label: '服务地址', placeholder: 'https://api.day.app' },
    { key: 'title', label: '标题', placeholder: '闲鱼自动回复通知' },
    { key: 'sound', label: '提示音', placeholder: 'default' },
    { key: 'group', label: '分组', placeholder: 'xianyu' },
    { key: 'icon', label: '图标 URL', placeholder: '可选' },
    { key: 'url', label: '跳转 URL', placeholder: '可选' },
  ],
  email: [
    { key: 'smtp_server', label: 'SMTP 服务器', placeholder: 'smtp.qq.com', required: true },
    { key: 'smtp_port', label: 'SMTP 端口', type: 'number', placeholder: '587', required: true },
    { key: 'smtp_use_tls', label: '启用 TLS', type: 'checkbox' },
    { key: 'email_user', label: '发送邮箱', placeholder: 'your@qq.com', required: true },
    { key: 'email_password', label: '邮箱授权码', type: 'password', placeholder: 'SMTP 授权码', required: true },
    { key: 'recipient_email', label: '接收邮箱', placeholder: 'receiver@example.com', required: true },
  ],
  webhook: [
    { key: 'webhook_url', label: 'Webhook URL', placeholder: 'https://...', required: true },
    {
      key: 'http_method',
      label: '请求方式',
      type: 'select',
      options: [
        { value: 'POST', label: 'POST' },
        { value: 'PUT', label: 'PUT' },
      ],
    },
    { key: 'header_name_1', label: '请求头1名称', placeholder: 'Authorization' },
    { key: 'header_value_1', label: '请求头1内容', placeholder: 'Bearer token' },
    { key: 'header_name_2', label: '请求头2名称', placeholder: '可选' },
    { key: 'header_value_2', label: '请求头2内容', placeholder: '可选' },
    { key: 'header_name_3', label: '请求头3名称', placeholder: '可选' },
    { key: 'header_value_3', label: '请求头3内容', placeholder: '可选' },
  ],
  wechat: [
    { key: 'webhook_url', label: 'Webhook URL', placeholder: 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...', required: true },
  ],
  telegram: [
    { key: 'bot_token', label: 'Bot Token', type: 'password', placeholder: '123456:ABC...', required: true },
    { key: 'chat_id', label: 'Chat ID', placeholder: '123456789', required: true },
  ],
  pushplus: [
    { key: 'token', label: 'Token', type: 'password', placeholder: 'PushPlus token', required: true },
    { key: 'topic', label: '群组编码', placeholder: '可选' },
    { key: 'template', label: '模板', placeholder: 'txt' },
    { key: 'title', label: '标题', placeholder: '闲鱼自动回复通知' },
    { key: 'server_url', label: '服务地址', placeholder: 'https://www.pushplus.plus' },
  ],
}

const normalizeConfigForForm = (config: unknown): ChannelConfigForm => {
  if (config && typeof config === 'object' && !Array.isArray(config)) {
    return { ...(config as ChannelConfigForm) }
  }
  return {}
}

const getDefaultConfigForm = (type: ChannelType): ChannelConfigForm => {
  const typeConfig = channelTypes.find(c => c.type === type)
  return normalizeConfigForForm(typeConfig?.defaultConfig)
}

const normalizeWebhookConfigForForm = (config: unknown): ChannelConfigForm => {
  const form = normalizeConfigForForm(config)
  const rawHeaders = form.headers
  delete form.headers

  if (!rawHeaders || form.header_name_1 || form.header_name_2 || form.header_name_3) {
    return form
  }

  let headers: Record<string, unknown> = {}
  if (typeof rawHeaders === 'string') {
    try {
      const parsed = JSON.parse(rawHeaders)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        headers = parsed as Record<string, unknown>
      }
    } catch {
      return form
    }
  } else if (typeof rawHeaders === 'object') {
    headers = rawHeaders as Record<string, unknown>
  }

  Object.entries(headers).slice(0, 3).forEach(([name, value], index) => {
    const fieldIndex = index + 1
    form[`header_name_${fieldIndex}`] = name
    form[`header_value_${fieldIndex}`] = String(value ?? '')
  })
  return form
}

const normalizeChannelConfigForForm = (type: ChannelType, config: unknown): ChannelConfigForm => {
  if (type === 'webhook') {
    return normalizeWebhookConfigForForm(config)
  }
  return normalizeConfigForForm(config)
}

const buildWebhookHeadersConfig = (config: Record<string, ChannelConfigValue>): void => {
  const headers: Record<string, string> = {}
  for (let index = 1; index <= 3; index += 1) {
    const name = String(config[`header_name_${index}`] ?? '').trim()
    const value = String(config[`header_value_${index}`] ?? '').trim()
    delete config[`header_name_${index}`]
    delete config[`header_value_${index}`]
    if (name && value) {
      headers[name] = value
    }
  }
  if (Object.keys(headers).length > 0) {
    config.headers = JSON.stringify(headers)
  }
}

export function NotificationChannels() {
  const { addToast } = useUIStore()
  const { isAuthenticated, token, _hasHydrated } = useAuthStore()
  const [loading, setLoading] = useState(true)
  const [channels, setChannels] = useState<NotificationChannel[]>([])
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [editingChannel, setEditingChannel] = useState<NotificationChannel | null>(null)
  const [selectedType, setSelectedType] = useState<ChannelType | null>(null)
  const [formName, setFormName] = useState('')
  const [formConfig, setFormConfig] = useState<ChannelConfigForm>({})
  const [formEnabled, setFormEnabled] = useState(true)
  const [saving, setSaving] = useState(false)

  // 删除确认弹窗状态
  const [deleteConfirm, setDeleteConfirm] = useState<{ open: boolean; id: string | null }>({ open: false, id: null })
  const [deleting, setDeleting] = useState(false)

  const loadChannels = async () => {
    if (!_hasHydrated || !isAuthenticated || !token) {
      setLoading(false)
      return
    }
    try {
      setLoading(true)
      const result = await getNotificationChannels()
      if (result.success) {
        setChannels(result.data || [])
      }
    } catch (err) {
      if (err && typeof err === 'object' && 'response' in err) {
        const axiosErr = err as { response?: { status?: number } }
        if (axiosErr.response?.status === 401) {
          return
        }
      }
      addToast({ type: 'error', message: '加载通知渠道失败' })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!_hasHydrated) return
    if (!isAuthenticated || !token) {
      setLoading(false)
      return
    }
    loadChannels()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [_hasHydrated, isAuthenticated, token])

  // 统计某类型已配置的渠道数量
  const getChannelCountByType = (type: string) => {
    return channels.filter(c => c.type === type).length
  }

  const handleToggleEnabled = async (channel: NotificationChannel) => {
    try {
      await updateNotificationChannel(channel.id, {
        name: channel.name,
        config: channel.config,
        enabled: !channel.enabled,
      })
      addToast({ type: 'success', message: channel.enabled ? '渠道已禁用' : '渠道已启用' })
      loadChannels()
    } catch {
      addToast({ type: 'error', message: '操作失败' })
    }
  }

  const handleTest = async (id: string) => {
    try {
      const result = await testNotificationChannel(id)
      if (result.success) {
        addToast({ type: 'success', message: '测试消息发送成功' })
      } else {
        addToast({ type: 'error', message: result.message || '测试失败' })
      }
    } catch {
      addToast({ type: 'error', message: '测试失败' })
    }
  }

  const handleDelete = async (id: string) => {
    setDeleting(true)
    try {
      await deleteNotificationChannel(id)
      addToast({ type: 'success', message: '删除成功' })
      setDeleteConfirm({ open: false, id: null })
      loadChannels()
    } catch {
      addToast({ type: 'error', message: '删除失败' })
    } finally {
      setDeleting(false)
    }
  }

  // 打开配置弹窗（新建）
  const openConfigModal = (type: ChannelType) => {
    const typeConfig = channelTypes.find(c => c.type === type)
    setSelectedType(type)
    setEditingChannel(null)
    // 同类型已存在时，默认名称追加序号以便区分
    const count = getChannelCountByType(type)
    const baseName = typeConfig?.label || ''
    setFormName(count > 0 ? `${baseName} ${count + 1}` : baseName)
    setFormConfig(getDefaultConfigForm(type))
    setFormEnabled(true)
    setIsModalOpen(true)
  }

  // 打开编辑弹窗
  const openEditModal = (channel: NotificationChannel) => {
    const typeConfig = channelTypes.find(c => c.type === channel.type)
    setSelectedType(channel.type as ChannelType)
    setEditingChannel(channel)
    setFormName(channel.name)
    setFormConfig(
      channel.config && Object.keys(channel.config).length > 0
        ? normalizeChannelConfigForForm(typeConfig?.type || (channel.type as ChannelType), channel.config)
        : getDefaultConfigForm(typeConfig?.type || (channel.type as ChannelType))
    )
    setFormEnabled(channel.enabled)
    setIsModalOpen(true)
  }

  const closeModal = () => {
    setIsModalOpen(false)
    setEditingChannel(null)
    setSelectedType(null)
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!formName.trim()) {
      addToast({ type: 'warning', message: '请输入渠道名称' })
      return
    }
    if (!selectedType) return

    setSaving(true)
    try {
      const fields = channelConfigFields[selectedType] || []
      const missingField = fields.find((field) => field.required && !String(formConfig[field.key] ?? '').trim())
      if (missingField) {
        addToast({ type: 'warning', message: `请填写${missingField.label}` })
        setSaving(false)
        return
      }

      const config = fields.reduce<Record<string, ChannelConfigValue>>((acc, field) => {
        const value = formConfig[field.key]
        if (field.type === 'checkbox') {
          acc[field.key] = Boolean(value)
          return acc
        }
        if (field.type === 'number') {
          const numericValue = Number(value)
          if (!Number.isNaN(numericValue)) {
            acc[field.key] = numericValue
          }
          return acc
        }
        const textValue = String(value ?? '').trim()
        if (textValue || field.required) {
          acc[field.key] = textValue
        }
        return acc
      }, {})
      if (selectedType === 'webhook') {
        buildWebhookHeadersConfig(config)
      }

      const data = {
        name: formName.trim(),
        type: selectedType,
        config,
        enabled: formEnabled,
      }

      if (editingChannel) {
        await updateNotificationChannel(editingChannel.id, data)
        addToast({ type: 'success', message: '渠道已更新' })
      } else {
        await addNotificationChannel(data)
        addToast({ type: 'success', message: '渠道已添加' })
      }

      closeModal()
      loadChannels()
    } catch {
      addToast({ type: 'error', message: '保存失败' })
    } finally {
      setSaving(false)
    }
  }

  // 获取当前类型的配置提示
  const getConfigHint = (type: ChannelType) => {
    switch (type) {
      case 'bark': return 'Bark是iOS推送通知服务，需要填写设备密钥'
      case 'dingtalk': return '请设置钉钉机器人Webhook URL，可选填加签密钥'
      case 'feishu': return '请设置飞书机器人Webhook URL'
      case 'email': return '需要填写SMTP服务器、端口、发送邮箱、密码和接收邮箱'
      case 'wechat': return '请设置企业微信机器人Webhook URL'
      case 'telegram': return '需要填写Bot Token和Chat ID'
      case 'pushplus': return '需要填写PushPlus的token，topic为群组编码（可选）'
      case 'webhook': return '填写自定义Webhook URL'
      default: return ''
    }
  }

  if (loading) {
    return <PageLoading />
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="page-title">通知渠道</h1>
          <p className="page-description">管理消息通知渠道，支持钉钉、飞书、邮件等多种方式</p>
        </div>
        <button onClick={loadChannels} className="btn-ios-secondary">
          <RefreshCw className="w-4 h-4" />
          刷新
        </button>
      </div>

      {/* 渠道类型网格 */}
      <div className="vben-card">
        <div className="vben-card-header">
          <h2 className="vben-card-title">
            <Settings className="w-4 h-4" />
            选择通知方式
          </h2>
        </div>
        <div className="vben-card-body">
          <p className="text-sm text-slate-500 dark:text-slate-400 mb-4">点击下方按钮选择通知渠道类型新建，同一类型可创建多个</p>
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-4">
            {channelTypes.map((ct, index) => {
              const configuredCount = getChannelCountByType(ct.type)
              const Icon = ct.icon
              return (
                <motion.div
                  key={ct.type}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: index * 0.03 }}
                  className={`relative p-4 rounded-xl border-2 transition-all ${
                    configuredCount > 0
                      ? 'border-blue-200 dark:border-blue-800 bg-blue-50/50 dark:bg-blue-900/20'
                      : 'border-slate-200 dark:border-slate-700 hover:border-blue-300 dark:hover:border-blue-600'
                  }`}
                >
                  {configuredCount > 0 && (
                    <span className="absolute top-2 right-2 min-w-[1.25rem] h-5 px-1.5 inline-flex items-center justify-center text-xs font-medium rounded-full bg-blue-100 dark:bg-blue-900/50 text-blue-600 dark:text-blue-400">
                      {configuredCount}
                    </span>
                  )}
                  <div className="text-center">
                    <div className={`w-10 h-10 mx-auto mb-2 rounded-lg flex items-center justify-center ${
                      configuredCount > 0 ? 'bg-blue-100 dark:bg-blue-900/50 text-blue-600 dark:text-blue-400' : 'bg-slate-100 dark:bg-slate-700 text-slate-500'
                    }`}>
                      <Icon className="w-5 h-5" />
                    </div>
                    <h3 className="font-medium text-slate-900 dark:text-slate-100 text-sm">{ct.label}</h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{ct.desc}</p>

                    <button
                      onClick={() => openConfigModal(ct.type)}
                      className="mt-3 text-xs px-3 py-1 rounded border border-blue-300 dark:border-blue-600 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-900/30"
                    >
                      <Plus className="w-3 h-3 inline mr-1" />
                      {configuredCount > 0 ? '新建' : '配置'}
                    </button>
                  </div>
                </motion.div>
              )
            })}
          </div>
        </div>
      </div>

      {/* 已配置的渠道列表 */}
      {channels.length > 0 && (
        <div className="vben-card">
          <div className="vben-card-header">
            <h2 className="vben-card-title">
              <Bell className="w-4 h-4" />
              已配置渠道
            </h2>
          </div>
          <div className="vben-card-body">
            <div className="divide-y divide-slate-100 dark:divide-slate-700">
              {channels.map(channel => (
                <div key={channel.id} className="flex items-center justify-between py-3">
                  <div className="flex items-center gap-3">
                    <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${
                      channel.enabled ? 'bg-blue-100 dark:bg-blue-900/50 text-blue-600' : 'bg-slate-100 dark:bg-slate-700 text-slate-500'
                    }`}>
                      <Bell className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="font-medium text-slate-900 dark:text-slate-100">{channel.name}</p>
                      <p className="text-xs text-slate-500">{channelTypeLabels[channel.type] || channel.type}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => handleToggleEnabled(channel)}
                      title={channel.enabled ? '点击禁用' : '点击启用'}
                      className={`text-xs px-2 py-0.5 rounded transition-colors ${
                        channel.enabled
                          ? 'bg-green-100 text-green-700 dark:bg-green-900/50 dark:text-green-400 hover:bg-green-200 dark:hover:bg-green-800'
                          : 'bg-slate-100 text-slate-500 dark:bg-slate-700 hover:bg-slate-200 dark:hover:bg-slate-600'
                      }`}
                    >
                      {channel.enabled ? '启用' : '禁用'}
                    </button>
                    <button
                      onClick={() => handleTest(channel.id)}
                      className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-500"
                      title="测试"
                    >
                      <Send className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => openEditModal(channel)}
                      className="p-1.5 rounded hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-500"
                      title="编辑"
                    >
                      <Edit2 className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => setDeleteConfirm({ open: true, id: channel.id })}
                      className="p-1.5 rounded hover:bg-red-50 dark:hover:bg-red-900/30 text-red-500"
                      title="删除"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 配置弹窗 */}
      {isModalOpen && selectedType && (
        <div className="modal-overlay">
          <div className="modal-content max-w-lg">
            <div className="modal-header flex items-center justify-between">
              <h2 className="text-lg font-semibold">
                {editingChannel ? '编辑' : '配置'}{channelTypeLabels[selectedType]}
              </h2>
              <button onClick={closeModal} className="p-1 hover:bg-slate-100 dark:hover:bg-slate-700 rounded-lg">
                <X className="w-4 h-4 text-slate-500" />
              </button>
            </div>
            <form onSubmit={handleSubmit}>
              <div className="modal-body space-y-4">
                <div>
                  <label className="input-label">渠道名称</label>
                  <input
                    type="text"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    className="input-ios"
                    placeholder={`如：我的${channelTypeLabels[selectedType]}`}
                  />
                </div>
                <div className="space-y-3">
                  {channelConfigFields[selectedType].map((field) => {
                    const fieldValue = formConfig[field.key]
                    const commonLabel = (
                      <label className="input-label">
                        {field.label}{field.required && <span className="text-red-500"> *</span>}
                      </label>
                    )

                    if (field.type === 'checkbox') {
                      return (
                        <div key={field.key} className="flex items-center justify-between">
                          <span className="text-sm font-medium text-slate-700 dark:text-slate-200">{field.label}</span>
                          <button
                            type="button"
                            onClick={() => setFormConfig((prev) => ({ ...prev, [field.key]: !Boolean(prev[field.key]) }))}
                            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                              fieldValue ? 'bg-blue-600' : 'bg-slate-300 dark:bg-slate-600'
                            }`}
                          >
                            <span
                              className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                                fieldValue ? 'translate-x-6' : 'translate-x-1'
                              }`}
                            />
                          </button>
                        </div>
                      )
                    }

                    if (field.type === 'select') {
                      return (
                        <div key={field.key}>
                          {commonLabel}
                          <select
                            value={String(fieldValue ?? field.options?.[0]?.value ?? '')}
                            onChange={(e) => setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))}
                            className="input-ios"
                          >
                            {field.options?.map((option) => (
                              <option key={option.value} value={option.value}>{option.label}</option>
                            ))}
                          </select>
                        </div>
                      )
                    }

                    if (field.type === 'textarea') {
                      return (
                        <div key={field.key}>
                          {commonLabel}
                          <textarea
                            value={String(fieldValue ?? '')}
                            onChange={(e) => setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))}
                            className="input-ios h-20 resize-none font-mono text-sm"
                            placeholder={field.placeholder}
                          />
                        </div>
                      )
                    }

                    return (
                      <div key={field.key}>
                        {commonLabel}
                        <input
                          type={field.type || 'text'}
                          value={String(fieldValue ?? '')}
                          onChange={(e) => setFormConfig((prev) => ({ ...prev, [field.key]: e.target.value }))}
                          className="input-ios"
                          placeholder={field.placeholder}
                        />
                      </div>
                    )
                  })}
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    {getConfigHint(selectedType)}
                  </p>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium text-slate-700 dark:text-slate-200">启用此渠道</span>
                  <button
                    type="button"
                    onClick={() => setFormEnabled(!formEnabled)}
                    className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                      formEnabled ? 'bg-blue-600' : 'bg-slate-300 dark:bg-slate-600'
                    }`}
                  >
                    <span
                      className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                        formEnabled ? 'translate-x-6' : 'translate-x-1'
                      }`}
                    />
                  </button>
                </div>
              </div>
              <div className="modal-footer">
                <button type="button" onClick={closeModal} className="btn-ios-secondary" disabled={saving}>
                  取消
                </button>
                <button type="submit" className="btn-ios-primary" disabled={saving}>
                  {saving ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      保存中...
                    </>
                  ) : (
                    '保存'
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* 删除确认弹窗 */}
      <ConfirmModal
        isOpen={deleteConfirm.open}
        title="删除确认"
        message="确定要删除这个通知渠道吗？删除后无法恢复。"
        confirmText="删除"
        cancelText="取消"
        type="danger"
        loading={deleting}
        onConfirm={() => deleteConfirm.id && handleDelete(deleteConfirm.id)}
        onCancel={() => setDeleteConfirm({ open: false, id: null })}
      />
    </div>
  )
}
