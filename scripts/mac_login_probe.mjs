// 通过 CDP 驱动已运行的「懒人铺货」窗口，验证登录链路：
// 1) 填入假账号密码并提交；2) 抓取应用真实发出的云端请求与响应。
// 用法: node scripts/mac_login_probe.mjs <cdpPort>
const port = process.argv[2] || '62362'

const list = await fetch(`http://127.0.0.1:${port}/json/list`).then((r) => r.json())
const page = list.find((t) => t.type === 'page')
if (!page) throw new Error('未找到页面 target')

const ws = new WebSocket(page.webSocketDebuggerUrl)
let id = 0
const pending = new Map()
const netEvents = []
const bodies = new Map()

const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const msgId = ++id
    pending.set(msgId, { resolve, reject })
    ws.send(JSON.stringify({ id: msgId, method, params }))
  })

ws.addEventListener('message', (event) => {
  const msg = JSON.parse(event.data)
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id)
    pending.delete(msg.id)
    msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result)
    return
  }
  if (msg.method === 'Network.requestWillBeSent') {
    const { request } = msg.params
    if (request.url.includes('/auth/') || request.url.includes('/captcha/')) {
      netEvents.push({ kind: 'request', method: request.method, url: request.url, body: request.postData })
    }
  }
  if (msg.method === 'Network.responseReceived') {
    const { response, requestId } = msg.params
    if (response.url.includes('/auth/') || response.url.includes('/captcha/')) {
      netEvents.push({ kind: 'response', status: response.status, url: response.url })
      bodies.set(requestId, response.url)
    }
  }
  if (msg.method === 'Runtime.consoleAPICalled') {
    const text = (msg.params.args || []).map((a) => a.value ?? a.description ?? '').join(' ')
    if (text) netEvents.push({ kind: 'console', text: String(text).slice(0, 300) })
  }
})

await new Promise((resolve) => ws.addEventListener('open', resolve))
await send('Network.enable')
await send('Runtime.enable')
await send('Page.enable')
// 每次探测都从干净的登录页开始，避免上一次残留的 toast/禁用态影响结论。
await send('Page.reload', { ignoreCache: false })
await new Promise((resolve) => setTimeout(resolve, 5000))

// React 受控输入必须走原生 setter + input 事件，否则 React 收不到变更。
const fill = `(() => {
  const setVal = (el, value) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
    setter.call(el, value)
    el.dispatchEvent(new Event('input', { bubbles: true }))
  }
  const inputs = Array.from(document.querySelectorAll('input'))
  const visible = inputs.filter((el) => el.offsetParent !== null)
  const user = visible.find((el) => /手机|账号|用户名|邮箱/.test(el.placeholder || '')) || visible[0]
  const pass = visible.find((el) => el.type === 'password')
  if (!user) return { ok: false, reason: 'no-username-input', inputs: inputs.length }
  setVal(user, 'macprobe_not_exist_user')
  if (pass) setVal(pass, 'wrong-password-probe')
  return { ok: true, username: user.placeholder, hasPassword: !!pass, visible: visible.length }
})()`
const fillResult = await send('Runtime.evaluate', { expression: fill, returnByValue: true })
console.log('填写结果:', JSON.stringify(fillResult.result.value))

const click = `(() => {
  const btns = Array.from(document.querySelectorAll('button')).filter((b) => b.offsetParent !== null)
  const target = btns.find((b) => /登录|登 录|login/i.test(b.innerText || ''))
  if (!target) return { ok: false, buttons: btns.map((b) => b.innerText).slice(0, 8) }
  target.click()
  return { ok: true, label: target.innerText, disabled: target.disabled }
})()`
const clickResult = await send('Runtime.evaluate', { expression: click, returnByValue: true })
console.log('提交结果:', JSON.stringify(clickResult.result.value))

await new Promise((resolve) => setTimeout(resolve, 12000))

const toast = await send('Runtime.evaluate', {
  expression: `(() => {
    const body = document.body.innerText || ''
    const lines = body.split('\\n').map((s) => s.trim()).filter(Boolean)
    return lines.filter((s) => /失败|错误|验证|密码|账号|网络|登录/.test(s)).slice(0, 6)
  })()`,
  returnByValue: true,
})
console.log('页面提示:', JSON.stringify(toast.result.value))

console.log('\n--- 响应正文 ---')
for (const requestId of bodies.keys()) {
  try {
    const body = await send('Network.getResponseBody', { requestId })
    const text = body.base64Encoded ? Buffer.from(body.body, 'base64').toString('utf8') : body.body
    console.log(`${bodies.get(requestId)} => ${text.slice(0, 300)}`)
  } catch (error) {
    console.log(`(取正文失败: ${error.message.slice(0, 60)})`)
  }
}

console.log('\n--- 网络事件 ---')
for (const item of netEvents) {
  if (item.kind === 'request') console.log(`→ ${item.method} ${item.url}  body=${(item.body || '').slice(0, 120)}`)
  else if (item.kind === 'response') console.log(`← ${item.status} ${item.url}`)
  else console.log(`[console] ${item.text}`)
}
ws.close()
