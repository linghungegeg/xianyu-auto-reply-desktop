import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Loader2 } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import type { Stripe, StripeElements } from '@stripe/stripe-js'

export interface PaymentCheckoutData {
  order_no: string
  amount: string
  qr_code: string
  pay_url?: string | null
  client_secret?: string | null
  intent_id?: string | null
  publishable_key?: string | null
  currency?: string | null
  country_code?: string | null
  payment_env?: string | null
  payment_type?: string | null
  payment_method?: string | null
  result_type?: string | null
}

interface PaymentCheckoutPanelProps {
  payment: PaymentCheckoutData
  amountLabel: string
}

function getMethodLabel(method?: string | null): string {
  switch ((method || '').toLowerCase()) {
    case 'wxpay':
      return '微信支付'
    case 'stripe':
      return 'Stripe'
    case 'airwallex':
      return 'Airwallex'
    case 'alipay':
    default:
      return '支付宝'
  }
}

export function PaymentCheckoutPanel({ payment, amountLabel }: PaymentCheckoutPanelProps) {
  const [sdkError, setSdkError] = useState('')
  const [stripeReady, setStripeReady] = useState(false)
  const [stripeSubmitting, setStripeSubmitting] = useState(false)
  const [stripeWaiting, setStripeWaiting] = useState(false)
  const stripeRef = useRef<Stripe | null>(null)
  const elementsRef = useRef<StripeElements | null>(null)
  const elementIdRef = useRef(`stripe-payment-element-${payment.order_no}`)
  const openedPayUrlRef = useRef('')
  const method = (payment.payment_type || payment.payment_method || '').toLowerCase()
  const isStripe = Boolean(payment.client_secret) && method === 'stripe'
  const isAirwallex = Boolean(payment.client_secret) && method === 'airwallex'
  const isRedirect = payment.result_type === 'redirect' || (
    Boolean(payment.pay_url) && !payment.qr_code && !isStripe && !isAirwallex
  )
  const qrValue = payment.qr_code && payment.qr_code !== payment.client_secret ? payment.qr_code : ''

  useEffect(() => {
    if (!isAirwallex) return
    let cancelled = false
    const launch = async () => {
      setSdkError('')
      if (!payment.intent_id || !payment.client_secret) {
        setSdkError('Airwallex 支付参数缺失')
        return
      }
      try {
        const airwallex = await import('@airwallex/components-sdk')
        const result = await airwallex.init({
          env: payment.payment_env === 'prod' ? 'prod' : 'demo',
          enabledElements: ['payments'],
          locale: navigator.language?.toLowerCase().startsWith('zh') ? 'zh' : 'en',
        })
        if (cancelled) return
        if (!result.payments) {
          setSdkError('Airwallex 支付组件加载失败')
          return
        }
        const redirectResult = result.payments.redirectToCheckout({
          intent_id: payment.intent_id,
          client_secret: payment.client_secret,
          currency: payment.currency || 'CNY',
          country_code: payment.country_code || 'CN',
          successUrl: window.location.href,
        })
        if (typeof redirectResult === 'string' && redirectResult) {
          window.location.assign(redirectResult)
        }
      } catch (err) {
        if (!cancelled) {
          setSdkError(err instanceof Error && err.message ? err.message : 'Airwallex 支付组件加载失败')
        }
      }
    }
    launch()
    return () => {
      cancelled = true
    }
  }, [isAirwallex, payment.client_secret, payment.country_code, payment.currency, payment.intent_id, payment.payment_env])

  useEffect(() => {
    if (!isStripe) return
    let cancelled = false
    const mountStripe = async () => {
      setSdkError('')
      setStripeReady(false)
      if (!payment.publishable_key || !payment.client_secret) {
        setSdkError('Stripe 支付参数缺失')
        return
      }
      try {
        const { loadStripe } = await import('@stripe/stripe-js/pure')
        const stripe = await loadStripe(payment.publishable_key)
        if (cancelled) return
        if (!stripe) {
          setSdkError('Stripe 支付组件加载失败')
          return
        }
        stripeRef.current = stripe
        const elements = stripe.elements({
          clientSecret: payment.client_secret,
          appearance: {
            theme: document.documentElement.classList.contains('dark') ? 'night' : 'stripe',
            variables: { borderRadius: '8px' },
          },
        })
        elementsRef.current = elements
        const element = elements.create('payment', { layout: 'tabs' })
        element.mount(`#${elementIdRef.current}`)
        element.on('ready', () => setStripeReady(true))
      } catch (err) {
        if (!cancelled) {
          setSdkError(err instanceof Error && err.message ? err.message : 'Stripe 支付组件加载失败')
        }
      }
    }
    mountStripe()
    return () => {
      cancelled = true
      stripeRef.current = null
      elementsRef.current = null
    }
  }, [isStripe, payment.client_secret, payment.publishable_key])

  useEffect(() => {
    if (!isRedirect || !payment.pay_url || openedPayUrlRef.current === payment.pay_url) return
    openedPayUrlRef.current = payment.pay_url
    window.open(payment.pay_url, 'paymentPopup', 'width=980,height=720,noopener,noreferrer')
  }, [isRedirect, payment.pay_url])

  const handleStripePay = async () => {
    if (!stripeRef.current || !elementsRef.current || stripeSubmitting) return
    setStripeSubmitting(true)
    setSdkError('')
    try {
      const { error } = await stripeRef.current.confirmPayment({
        elements: elementsRef.current,
        confirmParams: { return_url: window.location.href },
        redirect: 'if_required',
      })
      if (error) {
        setSdkError(error.message || '支付失败')
      } else {
        setStripeWaiting(true)
      }
    } catch (err) {
      setSdkError(err instanceof Error && err.message ? err.message : '支付失败')
    } finally {
      setStripeSubmitting(false)
    }
  }

  if (isStripe) {
    return (
      <div className="space-y-4">
        <div id={elementIdRef.current} className="min-h-[180px] text-left" />
        {sdkError && <p className="text-sm text-red-500">{sdkError}</p>}
        {stripeWaiting && (
          <div className="flex items-center justify-center gap-2 text-sm text-blue-500">
            <Loader2 className="w-4 h-4 animate-spin" />
            支付确认中...
          </div>
        )}
        <button
          type="button"
          onClick={handleStripePay}
          disabled={!stripeReady || stripeSubmitting}
          className="btn-ios-primary w-full"
        >
          {stripeSubmitting ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
          确认支付
        </button>
      </div>
    )
  }

  if (isAirwallex) {
    return (
      <div className="space-y-4 text-center py-4">
        <Loader2 className="w-10 h-10 animate-spin text-blue-500 mx-auto" />
        <p className="text-sm text-slate-500 dark:text-slate-400">正在打开 Airwallex 收银台...</p>
        {sdkError && <p className="text-sm text-red-500">{sdkError}</p>}
      </div>
    )
  }

  return (
    <div className="space-y-4 text-center">
      <p className="text-sm text-slate-500 dark:text-slate-400">
        {isRedirect ? `请在${getMethodLabel(method)}收银台完成支付` : `请使用${getMethodLabel(method)}扫描下方二维码完成支付`}
      </p>
      {qrValue && !isRedirect ? (
        <div className="flex justify-center">
          <div className="p-4 bg-white rounded-xl inline-block">
            <QRCodeSVG value={qrValue} size={200} />
          </div>
        </div>
      ) : null}
      {isRedirect && payment.pay_url ? (
        <button
          type="button"
          onClick={() => window.open(payment.pay_url || '', 'paymentPopup', 'width=980,height=720,noopener,noreferrer')}
          className="btn-ios-secondary mx-auto"
        >
          <ExternalLink className="w-4 h-4" />
          打开收银台
        </button>
      ) : null}
      <div className="text-2xl font-bold text-amber-600 dark:text-amber-400">
        {amountLabel}
      </div>
      <p className="text-xs text-slate-400 break-all">
        订单号: {payment.order_no}
      </p>
      <div className="flex items-center justify-center gap-2 text-sm text-blue-500">
        <Loader2 className="w-4 h-4 animate-spin" />
        等待支付中...
      </div>
    </div>
  )
}
