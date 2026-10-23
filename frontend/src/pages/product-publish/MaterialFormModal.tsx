/**
 * 商品素材表单弹窗
 * 新建 / 编辑商品素材，支持图片上传（最多9张）
 */
import React, { useState, useRef } from 'react'
import { X, Loader2, Upload, Trash2, Sparkles, Plus } from 'lucide-react'
import { useUIStore } from '@/store/uiStore'
import {
  createMaterial, updateMaterial, uploadProductImages, generateMaterialAI, generateMaterialAIStream,
  type ProductMaterial, type MaterialCreateParams, type MaterialAIGenerateMode, type SkuConfig,
} from '@/api/productPublish'
import { toProductImagePreviewUrl } from '@/utils/productImage'
import { sanitizePriceInput } from '@/utils/priceInput'

const CONDITIONS = ['全新', '99新', '95新', '9成新', '8成新', '7成新以下']
const CATEGORIES = ['数码家电', '服饰鞋包', '家居日用', '图书音像', '美妆个护', '母婴用品', '运动户外', '食品生鲜', '虚拟商品', '其他']
const SPEC_TYPES = ['颜色', '尺码', '容量', '份数', '大小', '高度', '总量']

/**
 * 分类下拉的选项：预置中文分类 + 当前值。
 *
 * 搬家写入的是**闲鱼数字分类 ID**（如 50025461，发布时正是作为 catId 使用），
 * 而预置选项是中文名。若当前值不在选项里，`<select>` 会显示成空白，
 * 看起来像「没有分类」，用户随手选一个中文值还会把正确的数字 ID 覆盖掉。
 * 故把当前值补进选项并标注，让用户看到它确实存在、且不要误改。
 */
function buildCategoryOptions(current: string | undefined | null): Array<{ value: string; label: string }> {
  const value = String(current ?? '').trim()
  const options = CATEGORIES.map((c) => ({ value: c, label: c }))
  if (value && !CATEGORIES.includes(value)) {
    const isNumeric = /^\d+$/.test(value)
    options.unshift({
      value,
      label: isNumeric ? `闲鱼分类 ${value}（采集原值）` : value,
    })
  }
  return options
}

interface SkuSpecDraft {
  name: string
  values: string[]
  custom?: boolean
}

interface SkuRowDraft {
  specs: string[]
  price: number
  stock: number
}

function buildSkuRows(specs: SkuSpecDraft[], prev: SkuRowDraft[], defaultPrice = 0): SkuRowDraft[] {
  const valueLists = specs
    .filter((s) => s.name.trim())
    .map((s) => s.values.map((v) => v.trim()).filter(Boolean))
  if (valueLists.length === 0 || valueLists.some((list) => list.length === 0)) return []
  const combos: string[][] = valueLists.reduce(
    (acc, list) => acc.flatMap((a) => list.map((v) => [...a, v])),
    [[]] as string[][],
  )
  const prevMap = new Map(prev.map((r) => [r.specs.join('|'), r]))
  return combos.map((c) => prevMap.get(c.join('|')) ?? { specs: c, price: defaultPrice || 0, stock: 999 })
}

interface Props {
  initial: ProductMaterial | null
  onClose: () => void
  onSaved: () => void
}

export function MaterialFormModal({ initial, onClose, onSaved }: Props) {
  const { addToast } = useUIStore()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [aiGenerating, setAiGenerating] = useState(false)
  const [aiMode, setAiMode] = useState<MaterialAIGenerateMode>('content')
  const [aiPrompt, setAiPrompt] = useState('')
  const [aiPreviewText, setAiPreviewText] = useState('')
  // 用户手动改过价的 SKU 行（其余行价格跟随商品售价联动）
  const [manualSkuPrices, setManualSkuPrices] = useState<Set<string>>(new Set())
  // 售价/原价的输入原文。必须用字符串保存：用数字保存时 0 会被 value={x || ''}
  // 当成空值清空输入框，用户输「0.8」会变成「.8」（前导 0 被吃掉）。
  // 提交与联动时再转数字。
  const [priceText, setPriceText] = useState(() =>
    initial?.price != null ? String(initial.price) : '')
  const [originalPriceText, setOriginalPriceText] = useState(() =>
    initial?.original_price != null ? String(initial.original_price) : '')
  // SKU 行价格的输入原文，按行下标存（原因同售价：数字 state 会把 0 当空值）。
  const [skuPriceText, setSkuPriceText] = useState<Record<number, string>>({})
  const [form, setForm] = useState<MaterialCreateParams>({
    title: initial?.title ?? '',
    description: initial?.description ?? '',
    price: initial?.price ?? 0,
    stock: initial?.stock ?? 999,
    original_price: initial?.original_price ?? undefined,
    category: initial?.category ?? '',
    images: initial?.images ?? [],
    delivery_method: initial?.delivery_method ?? 'express',
    postage: initial?.postage ?? 0,
    address: initial?.address ?? '',
    brand: initial?.brand ?? '',
    condition: initial?.condition ?? '全新',
    remark: initial?.remark ?? '',
  })
  // SKU 草稿（发布时同步到闲鱼发布页商品规格步骤）
  const [specs, setSpecs] = useState<SkuSpecDraft[]>(() =>
    (Array.isArray(initial?.sku_config?.specs) ? initial!.sku_config!.specs : []).map((s) => ({
      name: s.name,
      // 兼容历史数据：values 可能存字符串数组或 {name} 对象数组
      values: (Array.isArray(s.values) ? s.values : []).map((v: any) => (typeof v === 'string' ? v : (v?.name ?? ''))),
      custom: !SPEC_TYPES.includes(s.name),
    })),
  )
  const [skus, setSkus] = useState<SkuRowDraft[]>(() =>
    (Array.isArray(initial?.sku_config?.skus) ? initial!.sku_config!.skus : []).map((s) => ({ specs: Array.isArray(s.specs) ? [...s.specs] : [], price: Number(s.price) || 0, stock: Number(s.stock) || 0 })),
  )

  const updateSpecs = (next: SkuSpecDraft[]) => {
    setSpecs(next)
    // 规格组合变化会重建 SKU 行，按行下标保存的输入原文随之失效，必须清空，
    // 否则旧下标会把上一组规格的价格显示到新行上。
    setSkuPriceText({})
    setSkus((prev) => buildSkuRows(next, prev, form.price))
  }

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || [])
    if (!files.length) return
    const curr = (form.images || []).length
    if (curr + files.length > 9) { addToast({ type: 'warning', message: '最多9张图片' }); return }
    setUploading(true)
    try {
      const res = await uploadProductImages(files)
      if (res.success && res.data) {
        setForm(f => ({ ...f, images: [...(f.images || []), ...res.data!.urls] }))
      } else {
        addToast({ type: 'error', message: res.message || '上传失败' })
      }
    } catch {
      addToast({ type: 'error', message: '图片上传失败' })
    } finally {
      setUploading(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const removeImage = (idx: number) => {
    setForm(f => ({ ...f, images: (f.images || []).filter((_, i) => i !== idx) }))
  }

  const handleAIGenerate = async () => {
    if (aiMode !== 'content' && aiMode !== 'text_to_image' && !(form.images || []).length) {
      addToast({ type: 'warning', message: '当前模式需要先添加商品图片' })
      return
    }
    setAiGenerating(true)
    setAiPreviewText('')
    try {
      const requestId = typeof crypto !== 'undefined' && crypto.randomUUID
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(16).slice(2)}`
      const params = {
        mode: aiMode,
        request_id: requestId,
        material_id: initial?.id,
        apply_to_material: Boolean(initial),
        prompt: aiPrompt.trim(),
        product_type: form.category || undefined,
        title: form.title || undefined,
        description: form.description || undefined,
        price: form.price > 0 ? form.price : undefined,
        category: form.category || undefined,
        brand: form.brand || undefined,
        condition: form.condition || undefined,
        images: form.images || [],
      }
      const res = aiMode === 'content'
        ? await generateMaterialAIStream(params, chunk => setAiPreviewText(current => current + chunk))
        : await generateMaterialAI(params)
      if (!res.success || !res.data) {
        addToast({ type: 'error', message: res.message || 'AI生成失败' })
        return
      }
      setForm(current => ({
        ...current,
        title: res.data?.title || current.title,
        description: res.data?.description || current.description,
        images: res.data?.images?.length
          ? [...new Set([...(current.images || []), ...res.data.images])].slice(0, 9)
          : current.images,
      }))
      addToast({ type: 'success', message: initial ? 'AI结果已回填素材' : 'AI结果已填入表单' })
      setAiPreviewText('')
    } catch {
      addToast({ type: 'error', message: 'AI生成失败，请重试' })
    } finally {
      setAiGenerating(false)
    }
  }

  const handleSave = async () => {
    if (!form.title.trim()) { addToast({ type: 'warning', message: '请填写商品标题' }); return }
    if (!form.description.trim()) { addToast({ type: 'warning', message: '请填写商品描述' }); return }
    if (!form.price || form.price <= 0) { addToast({ type: 'warning', message: '请填写有效价格' }); return }
    setSaving(true)
    try {
      const skuConfig: SkuConfig | undefined = specs.some((s) => s.name.trim() && s.values.some((v) => v.trim()))
        ? {
            specs: specs
              .filter((s) => s.name.trim() && s.values.some((v) => v.trim()))
              .map((s) => ({
                name: s.name.trim(),
                values: s.values.filter((v) => v.trim()).map((v) => ({ name: v.trim() })),
              })),
            // 保存前重算组合，保证 skus 与 specs 严格一致（保留已编辑行的价格库存）
            skus: buildSkuRows(specs, skus, form.price).map((r) => ({ specs: [...r.specs], price: r.price, stock: r.stock })),
          }
        : undefined
      const payload: MaterialCreateParams = { ...form, sku_config: skuConfig ?? null }
      if (initial) {
        const res = await updateMaterial(initial.id, payload)
        if (!res.success) { addToast({ type: 'error', message: res.message || '更新失败' }); return }
        addToast({ type: 'success', message: '素材更新成功' })
      } else {
        const res = await createMaterial(payload)
        if (!res.success) { addToast({ type: 'error', message: res.message || '创建失败' }); return }
        addToast({ type: 'success', message: '素材创建成功' })
      }
      onSaved()
    } catch {
      addToast({ type: 'error', message: '操作失败，请重试' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="modal-overlay">
      <div className="modal-content max-w-2xl">
        <div className="modal-header">
          <h2 className="modal-title">{initial ? '编辑素材' : '新建素材'}</h2>
          <button className="modal-close" onClick={onClose}><X className="w-5 h-5" /></button>
        </div>
        <div className="modal-body">
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="sm:col-span-2 input-group">
                <label className="input-label">商品标题 <span className="text-red-500">*</span></label>
                <input className="input-ios" placeholder="请输入商品标题"
                  value={form.title} onChange={e => setForm(f => ({ ...f, title: e.target.value }))} />
              </div>
              <div className="input-group">
                <label className="input-label">售价（元）<span className="text-red-500">*</span></label>
                <input type="text" inputMode="decimal" className="input-ios" placeholder="0.00"
                  value={priceText} onChange={e => {
                    const raw = sanitizePriceInput(e.target.value)
                    setPriceText(raw)
                    const next = parseFloat(raw) || 0
                    setForm(f => ({ ...f, price: next }))
                    // 未手动改过价的 SKU 行联动跟随新售价
                    setSkus(prev => prev.map((r) => {
                      const key = r.specs.join('|')
                      return manualSkuPrices.has(key) ? r : { ...r, price: next }
                    }))
                  }} />
              </div>
              <div className="input-group">
                <label className="input-label">原价（划线价，选填）</label>
                <input type="text" inputMode="decimal" className="input-ios" placeholder="0.00"
                  value={originalPriceText} onChange={e => {
                    const raw = sanitizePriceInput(e.target.value)
                    setOriginalPriceText(raw)
                    setForm(f => ({ ...f, original_price: raw === '' ? undefined : (parseFloat(raw) || undefined) }))
                  }} />
              </div>
              <div className="input-group">
                <label className="input-label">库存数量</label>
                <input type="number" className="input-ios" placeholder="默认 999" min="1" step="1"
                  value={form.stock ?? ''} onChange={e => setForm(f => ({ ...f, stock: e.target.value ? parseInt(e.target.value, 10) : undefined }))} />
                {skus.length > 0 && (
                  <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    已配置规格，库存以各规格库存之和为准（此处填写无效）。
                  </p>
                )}
              </div>
              <div className="input-group">
                <label className="input-label">商品分类</label>
                <select className="input-ios" value={form.category}
                  onChange={e => setForm(f => ({ ...f, category: e.target.value }))}>
                  <option value="">请选择分类</option>
                  {buildCategoryOptions(form.category).map(c => (
                    <option key={c.value} value={c.value}>{c.label}</option>
                  ))}
                </select>
              </div>
              <div className="input-group">
                <label className="input-label">成色</label>
                <select className="input-ios" value={form.condition}
                  onChange={e => setForm(f => ({ ...f, condition: e.target.value }))}>
                  {CONDITIONS.map(c => <option key={c} value={c}>{c}</option>)}
                </select>
              </div>
              <div className="input-group">
                <label className="input-label">品牌（选填）</label>
                <input className="input-ios" placeholder="请输入品牌"
                  value={form.brand} onChange={e => setForm(f => ({ ...f, brand: e.target.value }))} />
              </div>
              <div className="input-group">
                <label className="input-label">发货方式</label>
                <select className="input-ios" value={form.delivery_method}
                  onChange={e => setForm(f => ({ ...f, delivery_method: e.target.value as 'express' | 'pickup' }))}>
                  <option value="express">快递发货</option>
                  <option value="pickup">自提</option>
                </select>
              </div>
              {form.delivery_method === 'express' && (
                <div className="input-group">
                  <label className="input-label">邮费（元，0=包邮）</label>
                  <input type="number" className="input-ios" placeholder="0" min="0" step="0.01"
                    value={form.postage || ''} onChange={e => setForm(f => ({ ...f, postage: parseFloat(e.target.value) || 0 }))} />
                </div>
              )}
              <div className="input-group">
                <label className="input-label">宝贝所在地</label>
                <input className="input-ios" placeholder="如：北京市朝阳区；仅做素材记录，发布时统一走随机地址"
                  value={form.address} onChange={e => setForm(f => ({ ...f, address: e.target.value }))} />
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                  这里填写的地址仅做素材记录，实际发布时会自动从随机地址库分配宝贝所在地。
                </p>
              </div>
              <div className="sm:col-span-2 input-group">
                <label className="input-label">商品描述 <span className="text-red-500">*</span></label>
                <textarea className="input-ios" rows={4} placeholder="请详细描述商品状态、配件、使用情况等"
                  value={form.description} onChange={e => setForm(f => ({ ...f, description: e.target.value }))} />
              </div>
              <div className="sm:col-span-2 input-group">
                <label className="input-label">备注（内部使用，不公开）</label>
                <input className="input-ios" placeholder="选填"
                  value={form.remark} onChange={e => setForm(f => ({ ...f, remark: e.target.value }))} />
              </div>
            </div>
            {/* 商品规格（与闲鱼发布页一致的填写方式） */}
            <div className="border border-slate-200 dark:border-slate-700 rounded-lg p-3 space-y-3">
              <div className="flex items-center justify-between">
                <span className="font-medium text-slate-800 dark:text-slate-100">商品规格</span>
                <button
                  type="button"
                  disabled={specs.length >= 2}
                  onClick={() => updateSpecs([...specs, { name: '', values: [] }])}
                  className="btn-ios-secondary btn-sm flex items-center gap-1 disabled:opacity-50"
                >
                  <Plus className="w-3.5 h-3.5" />
                  添加规格类型（{specs.length}/2）
                </button>
              </div>
              {specs.length === 0 && (
                <p className="text-xs text-slate-400 dark:text-slate-500">单规格商品无需配置，可直接保存。</p>
              )}
              {specs.map((spec, idx) => (
                <div key={idx} className="space-y-1.5 border-b border-slate-100 dark:border-slate-700/60 pb-2 last:border-0">
                  {/* 第一行：规格类型 */}
                  <div className="flex items-center gap-2">
                    <select
                      value={!spec.name ? '' : (spec.custom ? '__custom__' : (SPEC_TYPES.includes(spec.name) ? spec.name : '__custom__'))}
                      onChange={(e) => updateSpecs(specs.map((s, i) => (
                        i === idx
                          ? (e.target.value === '__custom__' ? { ...s, custom: true, name: '' } : { ...s, custom: false, name: e.target.value })
                          : s
                      )))}
                      className="input-ios w-40 shrink-0"
                    >
                      <option value="">请选择规格类型</option>
                      {SPEC_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                      <option value="__custom__">无合适选项？输入自定义类型</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => updateSpecs(specs.filter((_, i) => i !== idx))}
                      className="text-rose-500 hover:text-rose-600 text-sm shrink-0 ml-auto"
                    >
                      删除
                    </button>
                  </div>
                  {/* 第二行：自定义类型名（独立一行，与其他类型上下结构一致） */}
                  {spec.custom && (
                    <div className="flex items-center gap-2 pl-1">
                      <input
                        value={spec.name}
                        placeholder="输入自定义类型名，如：套餐"
                        className="input-ios w-64"
                        onChange={(e) => updateSpecs(specs.map((s, i) => (i === idx ? { ...s, name: e.target.value } : s)))}
                      />
                    </div>
                  )}
                  {/* 第三行：规格值（选完类型才出现，与闲鱼一致） */}
                  {spec.name && (
                    <div className="flex flex-wrap items-center gap-2 pl-1">
                      {spec.values.map((v, vi) => (
                        <div key={vi} className="flex items-center gap-1">
                          <input
                            value={v}
                            placeholder={`请输入具体的${spec.name}`}
                            className="input-ios w-36"
                            onChange={(e) => updateSpecs(specs.map((s, i) => (i === idx ? { ...s, values: s.values.map((val, j) => (j === vi ? e.target.value : val)) } : s)))}
                          />
                          <button
                            type="button"
                            onClick={() => updateSpecs(specs.map((s, i) => (i === idx ? { ...s, values: s.values.filter((_, j) => j !== vi) } : s)))}
                            className="text-slate-400 hover:text-rose-500 text-sm shrink-0"
                            title="删除该值"
                          >
                            ×
                          </button>
                        </div>
                      ))}
                      {/* 下一个值：输入后回车或失焦自动新增（与闲鱼一致，不限数量） */}
                      <input
                        key={`new-value-${idx}-${spec.values.length}`}
                        id={`new-sku-value-${idx}`}
                        defaultValue=""
                        placeholder={`请输入具体的${spec.name}`}
                        className="input-ios w-36 shrink-0"
                        onKeyDown={(e) => {
                          if (e.key !== 'Enter') return
                          e.preventDefault()
                          const el = e.target as HTMLInputElement
                          const v = el.value.trim()
                          if (v) {
                            updateSpecs(specs.map((s, i) => (i === idx ? { ...s, values: [...s.values, v] } : s)))
                            // 提交后重建了空位输入框，恢复焦点保持连续录入
                            requestAnimationFrame(() => document.getElementById(`new-sku-value-${idx}`)?.focus())
                          }
                          el.value = ''
                        }}
                        onBlur={(e) => {
                          const el = e.target as HTMLInputElement
                          const v = el.value.trim()
                          if (v) updateSpecs(specs.map((s, i) => (i === idx ? { ...s, values: [...s.values, v] } : s)))
                          el.value = ''
                        }}
                      />
                    </div>
                  )}
                </div>
              ))}
              {skus.length > 0 && (
                <div className="border-t border-slate-100 dark:border-slate-700 pt-2">
                  <p className="text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                    SKU价格库存（发布时同步到闲鱼；价格填 0 = 跟随商品售价，库存填 0 = 默认 999，可逐行修改）
                  </p>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-left text-xs text-slate-400 dark:text-slate-500">
                          <th className="py-1.5 font-medium">规格</th>
                          <th className="py-1.5 font-medium">价格（元）</th>
                          <th className="py-1.5 font-medium">库存</th>
                        </tr>
                      </thead>
                      <tbody>
                        {skus.map((row, ri) => (
                          <tr key={ri}>
                            <td className="py-1.5 pr-2 text-slate-600 dark:text-slate-300">{row.specs.join(' / ') || '-'}</td>
                            <td className="py-1.5 pr-2">
                              <input
                                type="text"
                                inputMode="decimal"
                                placeholder="0.00"
                                className="input-ios w-24"
                                value={skuPriceText[ri] ?? (row.price ? String(row.price) : '')}
                                onChange={(e) => {
                                  // 用 text + 清洗而非 type="number"：数字框在「0.」这种
                                  // 中间态会把 value 读成空串，导致小数点被吃掉。
                                  const raw = sanitizePriceInput(e.target.value)
                                  // 输入原文单独存：用数字存时 0 会被当成空值清空输入框，
                                  // 输「0.8」会变成「.8」。提交时仍写数字到 row.price。
                                  setSkuPriceText((prev) => ({ ...prev, [ri]: raw }))
                                  const next = Math.max(0, parseFloat(raw) || 0)
                                  setSkus(skus.map((r, i) => (i === ri ? { ...r, price: next } : r)))
                                  // 手动改价后该行不再跟随商品售价
                                  setManualSkuPrices((prev) => {
                                    const nextSet = new Set(prev)
                                    nextSet.add(row.specs.join('|'))
                                    return nextSet
                                  })
                                }}
                              />
                            </td>
                            <td className="py-1.5">
                              <input
                                type="number"
                                min="0"
                                step="1"
                                placeholder="0"
                                className="input-ios w-24"
                                value={row.stock || ''}
                                onChange={(e) => setSkus(skus.map((r, i) => (i === ri ? { ...r, stock: Math.max(0, Math.floor(parseInt(e.target.value, 10) || 0)) } : r)))}
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
            <div className="border border-slate-200 dark:border-slate-700 rounded-lg p-3 space-y-3">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-blue-500" />
                <span className="font-medium text-slate-800 dark:text-slate-100">AI生成</span>
              </div>
              <div className="grid grid-cols-1 gap-3">
                <div className="input-group">
                  <label className="input-label">生成类型</label>
                  <select
                    className="input-ios"
                    value={aiMode}
                    onChange={e => setAiMode(e.target.value as MaterialAIGenerateMode)}
                    disabled={aiGenerating}
                  >
                    <option value="content">标题和商品文案</option>
                    <option value="text_to_image">文生图</option>
                    <option value="image_to_image">图生图</option>
                    <option value="white_bg">白底图</option>
                    <option value="scrape_optimize">扒图二次优化</option>
                  </select>
                </div>
              </div>
              <textarea
                className="input-ios"
                rows={2}
                placeholder="补充商品类型、风格、使用场景或图片优化要求（选填）"
                value={aiPrompt}
                onChange={e => setAiPrompt(e.target.value)}
                disabled={aiGenerating}
              />
              <button
                type="button"
                className="btn-ios-secondary"
                onClick={handleAIGenerate}
                disabled={aiGenerating || uploading}
              >
                {aiGenerating ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                {aiGenerating ? '生成中...' : '开始生成'}
              </button>
              {aiMode === 'content' && (aiGenerating || aiPreviewText) && (
                <textarea
                  className="input-ios text-xs font-mono"
                  rows={4}
                  value={aiPreviewText}
                  readOnly
                  placeholder="AI文案流式输出"
                />
              )}
            </div>
            <div className="input-group">
              <label className="input-label">商品图片（最多9张）</label>
              <div className="flex flex-wrap gap-2 mt-1.5">
                {(form.images || []).map((url, i) => (
                  <div key={i} className="relative w-20 h-20 rounded-lg overflow-hidden border border-slate-200 dark:border-slate-600 group">
                    <img src={toProductImagePreviewUrl(url)} alt="" className="w-full h-full object-cover" />
                    {i === 0 && (
                      <span className="absolute bottom-0 left-0 right-0 bg-blue-500/80 text-white text-[10px] text-center py-0.5">封面</span>
                    )}
                    <button type="button" onClick={() => removeImage(i)}
                      className="absolute top-0.5 right-0.5 bg-black/60 hover:bg-red-500 text-white rounded p-0.5 opacity-0 group-hover:opacity-100 transition-opacity">
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                ))}
                {(form.images || []).length < 9 && (
                  <button type="button" onClick={() => fileInputRef.current?.click()} disabled={uploading}
                    className="w-20 h-20 border-2 border-dashed border-slate-300 dark:border-slate-600 rounded-lg flex flex-col items-center justify-center text-slate-400 hover:border-blue-400 hover:text-blue-500 transition-colors disabled:opacity-50">
                    {uploading ? <Loader2 className="w-5 h-5 animate-spin" /> : <Upload className="w-5 h-5" />}
                    <span className="text-xs mt-1">{uploading ? '上传中' : '添加图片'}</span>
                  </button>
                )}
              </div>
              <input ref={fileInputRef} type="file" accept="image/*" multiple className="hidden" onChange={handleUpload} />
            </div>
          </div>
        </div>
        <div className="modal-footer">
          <button className="btn-ios-secondary" onClick={onClose} disabled={saving}>取消</button>
          <button className="btn-ios-primary" onClick={handleSave} disabled={saving || uploading}>
            {saving && <Loader2 className="w-4 h-4 animate-spin" />}
            {initial ? '保存修改' : '创建素材'}
          </button>
        </div>
      </div>
    </div>
  )
}

export default MaterialFormModal
