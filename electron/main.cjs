const { app, BrowserWindow, ipcMain, shell, dialog, Tray, Menu, Notification, nativeImage, session } = require('electron')
const crypto = require('crypto')
const fs = require('fs')
const net = require('net')
const path = require('path')
const { spawn, spawnSync } = require('child_process')
const http = require('http')

const frontendPort = Number.parseInt(process.env.FRONTEND_PORT || '9000', 10)
const frontendUrl = `http://127.0.0.1:${frontendPort}/login?exe=1`
const smokeMode = process.env.XIANYU_ELECTRON_SMOKE === '1'
const LOCAL_CLIENT_STARTUP_TIMEOUT_MS = 120_000
const appName = '懒人铺货'

// 内置浏览器自动化入口。
//
// 端口不能交给 Chromium 自选（remote-debugging-port=0）：那样主进程只能事后读
// userData/DevToolsActivePort，而该文件跨进程重启**不会清理**。实例退出后文件仍在，
// 新实例写入之前若被读到，就会拿到无人监听的旧端口 —— 连接被拒（WinError 10061），
// 表现为「过滑块失败」，而实际连浏览器都没启动。
//
// 改为：主进程先取一个空闲端口，再交给 Chromium 绑定。端口由主进程自己持有，
// 任何时刻都能准确回答「我的调试端口是多少」。
//
// 必须**同步**完成：appendSwitch 只在 app ready 之前生效，异步取端口会与 ready 竞态。
function pickFreePortSync() {
  try {
    const script =
      "const net=require('net');const s=net.createServer();" +
      "s.once('error',()=>{process.exit(1)});" +
      "s.listen(0,'127.0.0.1',()=>{const p=s.address().port;" +
      "s.close(()=>{process.stdout.write(String(p))})});"
    const result = spawnSync(process.execPath, ['-e', script], {
      env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' },
      encoding: 'utf-8',
      timeout: 5000,
      windowsHide: true,
    })
    const port = Number.parseInt(String(result.stdout || '').trim(), 10)
    return Number.isInteger(port) && port > 0 && port < 65536 ? port : null
  } catch {
    return null
  }
}

let mainWindow = null
let runtimeProcess = null
let tray = null
let isQuitting = false
let accountBridgeServer = null
let accountBridgePort = null
let accountBridgeToken = null
const accountWindows = new Map()
const accountWindowIds = new Map()
const accountImStreams = new Map()

const ACCOUNT_CONTEXT_IM_URL = 'https://seller.goofish.com/?site=COMMONPRO#/im'

const ACCOUNT_CONTEXT_ALLOWED_HOST_SUFFIXES = [
  'goofish.com',
  'taobao.com',
  'tmall.com',
  'alibaba.com',
]

function isAllowedAccountContextUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl)
    if (parsed.protocol !== 'https:') return false
    return ACCOUNT_CONTEXT_ALLOWED_HOST_SUFFIXES.some((suffix) => (
      parsed.hostname === suffix || parsed.hostname.endsWith(`.${suffix}`)
    ))
  } catch {
    return false
  }
}

function validateAccountContextRequest(accountId, rawUrl) {
  if (typeof accountId !== 'string' || !/^[A-Za-z0-9._:-]{1,80}$/.test(accountId)) {
    throw new Error('账号标识不合法')
  }
  if (rawUrl && !isAllowedAccountContextUrl(rawUrl)) {
    throw new Error('账号浏览器仅允许打开闲鱼登录相关页面')
  }
}

function closeAccountContextWindows() {
  for (const accountId of [...accountImStreams.keys()]) {
    stopAccountContextImStream(accountId)
  }
  for (const browserWindow of accountWindows.values()) {
    if (!browserWindow.isDestroyed()) {
      browserWindow.destroy()
    }
  }
  accountWindows.clear()
  accountWindowIds.clear()
}

function createAccountBrowserWindow(accountId, { show = true } = {}) {
  validateAccountContextRequest(accountId)
  const browserWindow = new BrowserWindow({
    title: `${appName} · 账号浏览器 · ${accountId}`,
    width: 1260,
    height: 860,
    minWidth: 980,
    minHeight: 680,
    show,
    icon: resolveAppIconPath(),
    webPreferences: {
      partition: `persist:${accountId}`,
      preload: path.join(__dirname, 'account_context_preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
    },
  })
  browserWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isAllowedAccountContextUrl(url)) {
      if (!browserWindow.isDestroyed()) {
        browserWindow.loadURL(url).catch((error) => appendElectronLog(`[account-context:navigate] ${error.message || error}`))
      }
    }
    return { action: 'deny' }
  })
  browserWindow.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedAccountContextUrl(url)) {
      event.preventDefault()
      appendElectronLog(`[account-context:blocked-navigation] account=${accountId} url=${url}`)
    }
  })
  return browserWindow
}

function getOrCreateAccountWindow(accountId, { show = true } = {}) {
  validateAccountContextRequest(accountId)
  const existing = accountWindows.get(accountId)
  if (existing && !existing.isDestroyed()) {
    if (show) {
      existing.show()
      existing.focus()
    }
    return existing
  }

  const browserWindow = createAccountBrowserWindow(accountId, { show })
  accountWindows.set(accountId, browserWindow)
  // webContents 随窗口一起销毁，其 id 必须先取出，否则在 closed 里访问会抛
  // "Object has been destroyed"。
  const webContentsId = browserWindow.webContents.id
  accountWindowIds.set(webContentsId, accountId)
  browserWindow.on('closed', () => {
    stopAccountContextImStream(accountId)
    accountWindows.delete(accountId)
    accountWindowIds.delete(webContentsId)
  })
  return browserWindow
}

async function getAccountContextTargetId(browserWindow) {
  const debuggerInstance = browserWindow.webContents.debugger
  const attachedByUs = !debuggerInstance.isAttached()
  if (attachedByUs) debuggerInstance.attach('1.3')
  try {
    const info = await debuggerInstance.sendCommand('Target.getTargetInfo')
    if (!info?.targetInfo?.targetId) throw new Error('无法确认账号窗口所属目标')
    return info.targetInfo.targetId
  } finally {
    if (attachedByUs && debuggerInstance.isAttached()) debuggerInstance.detach()
  }
}

async function openAccountContext({ accountId, url, show = true }) {
  validateAccountContextRequest(accountId, url)
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  if (url && browserWindow.webContents.getURL() !== url) {
    await browserWindow.loadURL(url)
  }
  if (browserWindow.isDestroyed()) {
    throw new Error('账号浏览器窗口已关闭')
  }
  return {
    account_id: accountId,
    partition: `persist:${accountId}`,
    target_id: await getAccountContextTargetId(browserWindow),
    url: browserWindow.webContents.getURL(),
    title: browserWindow.getTitle(),
    visible: browserWindow.isVisible(),
  }
}

const ACCOUNT_CONTEXT_HTTP_ONLY_COOKIES = new Set([
  'cookie2',
  '_samesite_flag_',
  'sgcookie',
  'havana_lgc2_77',
  '_hvn_lgc_',
  'XSRF-TOKEN',
  'last_cc',
])

async function applyAccountContextCookies({ accountId, cookies }) {
  validateAccountContextRequest(accountId)
  if (!Array.isArray(cookies)) {
    throw new Error('账号 Cookie 内容不合法')
  }
  const partitionSession = session.fromPartition(`persist:${accountId}`)
  // 排查串线：记录本批 cookie 携带的闲鱼身份（unb），与目标分区账号对照
  const incomingUnb = (cookies.find((c) => c && c.name === 'unb') || {}).value || ''
  appendElectronLog(`[account-context:cookie] account_id=${accountId} 注入unb=${incomingUnb} 条数=${cookies.length}` +
    (incomingUnb && incomingUnb !== accountId ? ' ★身份与目标分区不一致' : ''))
  let applied = 0
  for (const cookie of cookies) {
    const name = String(cookie?.name || '').trim()
    if (!name) continue
    const domain = String(cookie?.domain || '.goofish.com').trim() || '.goofish.com'
    const cookiePath = String(cookie?.path || '/').trim() || '/'
    try {
      await partitionSession.cookies.set({
        url: `https://${domain.replace(/^\./, '')}${cookiePath}`,
        name,
        value: String(cookie?.value ?? ''),
        domain,
        path: cookiePath,
        secure: true,
        httpOnly: ACCOUNT_CONTEXT_HTTP_ONLY_COOKIES.has(name),
        // 必须给过期时间：不设的话 Chromium 按「会话 cookie」处理，只留在内存，
        // 客户端一关（或异常退出）登录态就丢，下次打开账号窗口直接落登录页。
        expirationDate: Math.floor(Date.now() / 1000) + 30 * 24 * 3600,
      })
      applied += 1
    } catch (error) {
      appendElectronLog(`[account-context:cookie] ${name} ${error.message || error}`)
    }
  }
  return { account_id: accountId, applied }
}

const ACCOUNT_CONTEXT_IM_SOCKET_TRACKER = String.raw`(() => {
  if (globalThis.__xianyuAccountContextImSockets) return
  const OriginalWebSocket = globalThis.WebSocket
  if (typeof OriginalWebSocket !== 'function') return
  const sockets = new Set()
  function track(socket, url) {
    if (!String(url || '').includes('wss-goofish.dingtalk.com')) return
    sockets.add(socket)
    socket.addEventListener('close', () => sockets.delete(socket), { once: true })
  }
  function sendLocal(payload) {
    const active = [...sockets].filter((socket) => socket.readyState === OriginalWebSocket.OPEN)
    if (active.length !== 1) {
      return { success: false, message: '账号 IM WebSocket 未准备完成' }
    }
    active[0].send(payload)
    return { success: true }
  }
  function AccountContextWebSocket(...args) {
    const socket = new OriginalWebSocket(...args)
    track(socket, args[0])
    return socket
  }
  AccountContextWebSocket.prototype = OriginalWebSocket.prototype
  Object.setPrototypeOf(AccountContextWebSocket, OriginalWebSocket)
  globalThis.WebSocket = AccountContextWebSocket
  globalThis.__xianyuAccountContextImSockets = {
    send: sendLocal,
    isReady: () => sockets.size > 0 && [...sockets].some((socket) => socket.readyState === OriginalWebSocket.OPEN),
  }
})()`

async function installAccountContextImSocketTracker(debuggerInstance, context = {}) {
  const params = {
    expression: ACCOUNT_CONTEXT_IM_SOCKET_TRACKER,
    returnByValue: true,
    awaitPromise: true,
  }
  if (Number.isInteger(context.contextId)) {
    params.contextId = context.contextId
  }
  if (context.sessionId) {
    await debuggerInstance.sendCommand('Runtime.evaluate', params, context.sessionId)
    return
  }
  await debuggerInstance.sendCommand('Runtime.evaluate', params)
}

async function waitForAccountContextImSocket(debuggerInstance, executionContexts, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    for (const context of executionContexts.values()) {
      try {
        const params = {
          expression: 'Boolean(globalThis.__xianyuAccountContextImSockets?.isReady?.())',
          returnByValue: true,
          awaitPromise: true,
          contextId: context.contextId,
        }
        const result = context.sessionId
          ? await debuggerInstance.sendCommand('Runtime.evaluate', params, context.sessionId)
          : await debuggerInstance.sendCommand('Runtime.evaluate', params)
        if (result?.result?.value === true) return
      } catch {
        // The page can replace an execution context while its IM socket initializes.
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error('账号 IM WebSocket 未准备完成')
}

function stopAccountContextImStream(accountId, { detach = true } = {}) {
  const stream = accountImStreams.get(accountId)
  if (!stream) return
  if (stream.response) {
    stream.response.removeListener('close', stream.onResponseClose)
  }
  if (!detach) {
    stream.response = null
    return
  }
  accountImStreams.delete(accountId)
  stream.debuggerInstance.removeListener('message', stream.onMessage)
  stream.executionContexts.clear()
  // 窗口销毁后 debuggerInstance 已失效，isAttached/detach 会抛
  // "Object has been destroyed"，故整体包住。
  try {
    if (stream.attachedByUs && stream.debuggerInstance.isAttached()) {
      stream.debuggerInstance.detach()
    }
  } catch {
    // Browser shutdown can detach the debugger before the stream closes.
  }
  if (stream.response && !stream.response.writableEnded && !stream.response.destroyed) {
    stream.response.end()
  }
}

async function openAccountContextImStream({ accountId, response, show = true }) {
  validateAccountContextRequest(accountId, ACCOUNT_CONTEXT_IM_URL)
  let existingStream = accountImStreams.get(accountId)
  // 调试器被其他功能占用后会分离，此后的流再也收不到帧，必须重建。
  if (existingStream && !existingStream.debuggerInstance.isAttached()) {
    stopAccountContextImStream(accountId)
    existingStream = null
  }
  if (existingStream) {
    if (!existingStream.initialized) {
      throw new Error('账号 IM 事件流正在初始化')
    }
    if (existingStream.response && !existingStream.response.writableEnded && !existingStream.response.destroyed) {
      throw new Error('账号 IM 事件流已连接')
    }
    try {
      await waitForAccountContextImSocket(existingStream.debuggerInstance, existingStream.executionContexts)
    } catch {
      stopAccountContextImStream(accountId)
      return await openAccountContextImStream({ accountId, response, show })
    }
    const onResponseClose = () => stopAccountContextImStream(accountId, { detach: false })
    existingStream.response = response
    existingStream.onResponseClose = onResponseClose
    response.writeHead(200, {
      'Content-Type': 'application/x-ndjson; charset=utf-8',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
      'X-Accel-Buffering': 'no',
    })
    response.write(`${JSON.stringify({ event: 'ready' })}\n`)
    response.once('close', onResponseClose)
    return
  }
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const debuggerInstance = browserWindow.webContents.debugger
  if (debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }

  if (!browserWindow.webContents.getURL() || browserWindow.webContents.getURL() === 'about:blank') {
    await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
  }

  let attachedByUs = false
  const executionContexts = new Map()
  const contextKey = (context) => `${context.sessionId || 'root'}:${context.contextId}`
  const removeSessionContexts = (sessionId) => {
    for (const [key, context] of executionContexts) {
      if (context.sessionId === sessionId) executionContexts.delete(key)
    }
  }
  const trackExecutionContext = (description, sessionId) => {
    if (!description || !Number.isInteger(description.id) || description.auxData?.isDefault === false) return
    const context = { sessionId, contextId: description.id }
    executionContexts.set(contextKey(context), context)
    void installAccountContextImSocketTracker(debuggerInstance, context).catch(() => {})
  }
  const initializeAttachedTarget = async (sessionId) => {
    if (!sessionId || !accountImStreams.has(accountId)) return
    try {
      await debuggerInstance.sendCommand('Runtime.enable', {}, sessionId)
      await debuggerInstance.sendCommand('Network.enable', {}, sessionId)
      await installAccountContextImSocketTracker(debuggerInstance, { sessionId })
    } catch {
      // A target can close while its context is being initialized.
    } finally {
      try {
        await debuggerInstance.sendCommand('Runtime.runIfWaitingForDebugger', {}, sessionId)
      } catch {
        // The target may already be running or detached.
      }
    }
  }
  const onMessage = (_event, method, params = {}, sessionId) => {
    if (method === 'Runtime.executionContextCreated') {
      trackExecutionContext(params.context, sessionId)
      return
    }
    if (method === 'Runtime.executionContextDestroyed') {
      executionContexts.delete(contextKey({ sessionId, contextId: params.executionContextId }))
      return
    }
    if (method === 'Runtime.executionContextsCleared') {
      removeSessionContexts(sessionId)
      return
    }
    if (method === 'Target.attachedToTarget') {
      void initializeAttachedTarget(params.sessionId)
      return
    }
    if (method === 'Target.detachedFromTarget') {
      removeSessionContexts(params.sessionId)
      return
    }
    if (method !== 'Network.webSocketFrameReceived') return
    const payload = params.response?.payloadData
    if (typeof payload !== 'string' || !payload.trim().startsWith('{')) return
    const stream = accountImStreams.get(accountId)
    if (!stream?.response || stream.response.writableEnded || stream.response.destroyed) return
    stream.response.write(`${JSON.stringify({ event: 'frame', payload })}\n`)
  }
  const onResponseClose = () => stopAccountContextImStream(accountId, { detach: false })

  try {
    debuggerInstance.attach('1.3')
    attachedByUs = true
    debuggerInstance.on('message', onMessage)
    accountImStreams.set(accountId, {
      response: null,
      debuggerInstance,
      attachedByUs,
      executionContexts,
      onMessage,
      onResponseClose,
      initialized: false,
    })
    await debuggerInstance.sendCommand('Page.addScriptToEvaluateOnNewDocument', {
      source: ACCOUNT_CONTEXT_IM_SOCKET_TRACKER,
    })
    await debuggerInstance.sendCommand('Runtime.enable')
    await debuggerInstance.sendCommand('Network.enable')
    await debuggerInstance.sendCommand('Target.setAutoAttach', {
      autoAttach: true,
      waitForDebuggerOnStart: true,
      flatten: true,
    })
    await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
    await waitForAccountContextImSocket(debuggerInstance, executionContexts)
    const stream = accountImStreams.get(accountId)
    if (!stream || response.destroyed) {
      throw new Error('账号 IM 事件流初始化已取消')
    }
    stream.response = response
    stream.initialized = true
    response.writeHead(200, {
      'Content-Type': 'application/x-ndjson; charset=utf-8',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
      'X-Accel-Buffering': 'no',
    })
    response.write(`${JSON.stringify({ event: 'ready' })}\n`)
    response.once('close', onResponseClose)
  } catch (error) {
    stopAccountContextImStream(accountId)
    // 初始化失败常见原因就是闲鱼要求人机验证（滑块）。窗口默认是隐藏打开的，
    // 用户看不到滑块也无从接管 —— 这里主动把窗口显示出来，让人工能完成验证。
    try {
      if (browserWindow && !browserWindow.isDestroyed()) {
        browserWindow.show()
        browserWindow.focus()
        appendElectronLog(`[account-context:im] 初始化失败，已显示账号窗口供人工完成验证: ${error.message}`)
      }
    } catch {
      // 窗口可能已被销毁，忽略
    }
    throw error
  }
}

async function sendAccountContextImFrame({ accountId, payload }) {
  validateAccountContextRequest(accountId)
  if (typeof payload !== 'string' || !payload || payload.length > 65536) {
    throw new Error('账号 IM 消息内容不合法')
  }
  const stream = accountImStreams.get(accountId)
  if (!stream) {
    throw new Error('账号 IM 事件流未连接')
  }
  let failureMessage = '账号 IM WebSocket 未准备完成'
  for (const context of stream.executionContexts.values()) {
    try {
      const evaluateParams = {
        expression: `(async () => {
          const transport = globalThis.__xianyuAccountContextImSockets
          if (!transport) return { success: false, message: '账号 IM WebSocket 未准备完成' }
          try {
            return await transport.send(${JSON.stringify(payload)})
          } catch (error) {
            return { success: false, message: String(error?.message || error) }
          }
        })()`,
        returnByValue: true,
        awaitPromise: true,
        contextId: context.contextId,
      }
      const result = context.sessionId
        ? await stream.debuggerInstance.sendCommand('Runtime.evaluate', evaluateParams, context.sessionId)
        : await stream.debuggerInstance.sendCommand('Runtime.evaluate', evaluateParams)
      const data = result?.result?.value
      if (data?.success) return { success: true }
      if (typeof data?.message === 'string' && data.message) failureMessage = data.message
    } catch (error) {
      failureMessage = String(error?.message || error)
    }
  }
  stopAccountContextImStream(accountId)
  throw new Error(failureMessage)
}

function detectAccountDetailCaptcha(rawUrl, body) {
  let parsed = null
  try {
    parsed = JSON.parse(body || '')
  } catch {
    parsed = null
  }
  const data = parsed && parsed.data && typeof parsed.data === 'object' ? parsed.data : {}
  const ret = Array.isArray(parsed && parsed.ret) ? parsed.ret.join(' ') : String((parsed && parsed.ret) || '')
  const punishUrl = typeof data.url === 'string' ? data.url : ''
  const message = typeof parsed?.message === 'string' ? parsed.message : ''
  const marker = `${rawUrl} ${ret} ${punishUrl} ${message}`
  if (!/(punish|captcha|滑块|验证)/i.test(marker) && !/FAIL_SYS_USER_VALIDATE/i.test(ret)) {
    return null
  }
  return punishUrl || rawUrl
}

/**
 * 用闲鱼 mtop 接口搜索商品。
 *
 * 之前是打开搜索页、填搜索框、监听 XHR 抓包——依赖页面 DOM 与翻页控件。
 * 现在直接调 idlemtopsearch.pc.search，参数与页面实际发出的请求一致
 * （CDP 抓包确认：pageNumber + rowsPerPage，不是 page/pageSize）。
 */
async function searchAccountContextItems({
  accountId,
  keyword,
  page = 1,
  pageSize = 20,
  show = false,
}) {
  const cleanKeyword = String(keyword || '').trim()
  const cleanPage = Number(page)
  const cleanPageSize = Number(pageSize)
  if (!cleanKeyword || cleanKeyword.length > 100) throw new Error('搜索关键词无效')
  if (!Number.isInteger(cleanPage) || cleanPage < 1 || cleanPage > 20) throw new Error('搜索页码无效')
  if (!Number.isInteger(cleanPageSize) || cleanPageSize < 1 || cleanPageSize > 100) throw new Error('搜索每页数量无效')
  validateAccountContextRequest(accountId)

  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const debuggerInstance = browserWindow.webContents.debugger
  const existingStream = accountImStreams.get(accountId)
  const reuseStream = Boolean(
    existingStream?.initialized && existingStream.debuggerInstance === debuggerInstance,
  )
  if (!reuseStream && debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }
  let attachedByUs = false
  try {
    if (!reuseStream) {
      debuggerInstance.attach('1.3')
      attachedByUs = true
    }
    if (!browserWindow.webContents.getURL().startsWith('https://seller.goofish.com/')) {
      await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
      await waitForAccountContextPage(2500)
    }
    const result = await callAccountContextMtop(
      debuggerInstance,
      'mtop.taobao.idlemtopsearch.pc.search',
      {
        pageNumber: cleanPage,
        keyword: cleanKeyword,
        fromFilter: false,
        rowsPerPage: cleanPageSize,
        sortValue: '',
        sortField: '',
        customDistance: '',
        gps: '',
        propValueStr: {},
        customGps: '',
        searchReqFromPage: 'pcSearch',
        extraFilterValue: '{}',
        userPositionJson: '{}',
      },
    )
    const currentUrl = browserWindow.webContents.getURL()
    if (!result?.ok) {
      return {
        account_id: accountId,
        keyword: cleanKeyword,
        page: cleanPage,
        page_size: cleanPageSize,
        url: currentUrl,
        items: [],
        search_response_captured: false,
        search_response_errors: 1,
        captcha: false,
        captcha_url: null,
        ret: result?.ret,
        message: `搜索接口调用失败: ${(result?.ret || []).join('、') || result?.message || '未知错误'}`,
      }
    }
    const payload = result.data || {}
    const items = (Array.isArray(payload.resultList) ? payload.resultList : [])
      .slice(0, cleanPageSize)
    const control = ((payload.resultInfo || {}).searchResControlFields) || {}
    return {
      account_id: accountId,
      keyword: cleanKeyword,
      page: cleanPage,
      page_size: cleanPageSize,
      url: currentUrl,
      items,
      has_next_page: control.nextPage !== false,
      search_response_captured: true,
      search_response_errors: 0,
      captcha: false,
      captcha_url: null,
    }
  } finally {
    if (attachedByUs) {
      try {
        debuggerInstance.detach()
      } catch {
        // The window may be closed while the search is in flight.
      }
    }
  }
}

/**
 * 读取商品详情。
 *
 * 之前是打开商品页、Fetch 拦截 idle.pc.detail 响应——依赖页面加载。
 * 现在直接调 mtop.taobao.idle.pc.detail，返回结构与页面响应一致
 * （data.itemDO 里含 skuList / idleItemSkuList），SKU 回填无需改动。
 */
async function readAccountContextItemDetail({
  accountId,
  itemId,
  show = true,
}) {
  const cleanItemId = String(itemId || '').trim()
  if (!cleanItemId) {
    throw new Error('商品标识不能为空')
  }
  validateAccountContextRequest(accountId)
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const debuggerInstance = browserWindow.webContents.debugger
  const existingStream = accountImStreams.get(accountId)
  const reuseStream = Boolean(
    existingStream?.initialized && existingStream.debuggerInstance === debuggerInstance,
  )
  if (!reuseStream && debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }
  let attachedByUs = false
  try {
    if (!reuseStream) {
      debuggerInstance.attach('1.3')
      attachedByUs = true
    }
    if (!browserWindow.webContents.getURL().startsWith('https://seller.goofish.com/')) {
      await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
      await waitForAccountContextPage(2500)
    }
    const result = await callAccountContextMtop(
      debuggerInstance,
      'mtop.taobao.idle.pc.detail',
      { itemId: cleanItemId },
    )
    const currentUrl = browserWindow.webContents.getURL()
    // 接口也可能返回风控（FAIL_SYS_USER_VALIDATE），必须原样上报给上层，
    // 否则会被当成「商品不存在」而误判。
    const captchaUrl = detectAccountDetailCaptcha(
      'mtop.taobao.idle.pc.detail',
      JSON.stringify({ ret: result?.ret, data: result?.data, message: result?.message }),
    )
    if (captchaUrl) {
      return {
        account_id: accountId,
        item_id: cleanItemId,
        url: currentUrl,
        responses: [],
        detail_response_captured: false,
        detail_response_errors: 0,
        captcha: true,
        captcha_url: captchaUrl,
      }
    }
    if (!result?.ok) {
      return {
        account_id: accountId,
        item_id: cleanItemId,
        url: currentUrl,
        responses: [],
        detail_response_captured: false,
        detail_response_errors: 1,
        captcha: false,
        captcha_url: null,
        ret: result?.ret,
        message: `商品详情接口调用失败: ${(result?.ret || []).join('、') || result?.message || '未知错误'}`,
      }
    }
    // Python 侧按 body.data.itemDO 取值，这里包成同样的形状。
    const body = JSON.stringify({ data: result.data || {} })
    return {
      account_id: accountId,
      item_id: cleanItemId,
      url: currentUrl,
      responses: [{
        url: `mtop.taobao.idle.pc.detail?itemId=${cleanItemId}`,
        status: 200,
        body,
      }],
      detail_response_captured: true,
      detail_response_errors: 0,
      captcha: false,
      captcha_url: null,
    }
  } finally {
    if (attachedByUs) {
      try {
        debuggerInstance.detach()
      } catch {
        // The window may be closed while the detail request is in flight.
      }
    }
  }
}

async function inspectAccountContextPage({ accountId, show = true }) {
  validateAccountContextRequest(accountId)
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const sellerUrl = 'https://seller.goofish.com/?site=COMMONPRO#/seller-data/data'
  if (!browserWindow.webContents.getURL().startsWith('https://seller.goofish.com/')) {
    await browserWindow.loadURL(sellerUrl)
  }
  const debuggerInstance = browserWindow.webContents.debugger
  if (debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }

  let attachedByUs = false
  try {
    debuggerInstance.attach('1.3')
    attachedByUs = true
    const result = await debuggerInstance.sendCommand('Runtime.evaluate', {
      expression: `(() => {
        const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim().slice(0, 240)
        const controls = Array.from(document.querySelectorAll('a,button,[role="button"],input,select,textarea,[data-placeholder],[contenteditable="true"],[role="textbox"]'))
          .map((element) => {
            let href = ''
            if (element instanceof HTMLAnchorElement && element.href) {
              try {
                const parsed = new URL(element.href)
                href = parsed.origin + parsed.pathname
              } catch {
                href = ''
              }
            }
            return {
              tag: element.tagName.toLowerCase(),
              text: clean(element.innerText || element.textContent),
              aria_label: clean(element.getAttribute('aria-label')),
              placeholder: clean(element.getAttribute('placeholder')),
              name: clean(element.getAttribute('name')),
              type: clean(element.getAttribute('type')),
              id: clean(element.id),
              role: clean(element.getAttribute('role')),
              test_id: clean(element.getAttribute('data-testid')),
              content_editable: element.getAttribute('contenteditable') === 'true',
              disabled: Boolean(element.disabled),
              value: clean(element.value || element.innerText || element.textContent),
              context_text: clean(element.parentElement?.innerText),
              href,
            }
          })
          .filter((control) => (
            control.text || control.aria_label || control.placeholder || control.name || control.href
          ))
          .slice(0, 150)
        const labels = Array.from(document.querySelectorAll('label,legend,h1,h2,h3,h4'))
          .map((element) => clean(element.innerText || element.textContent))
          .filter(Boolean)
          .slice(0, 100)
        const frames = Array.from(document.querySelectorAll('iframe')).map((element) => ({
          src: clean(element.getAttribute('src')),
          title: clean(element.getAttribute('title')),
          name: clean(element.getAttribute('name')),
        })).slice(0, 20)
        const description_context = Array.from(document.querySelectorAll('*'))
          .filter((element) => {
            const text = clean(element.innerText || element.textContent)
            return text === '宝贝描述 *' || text === '0/1500'
          })
          .slice(0, 2)
          .map((element) => clean(element.parentElement?.outerHTML).slice(0, 4000))
        return {
          url: location.href,
          title: document.title,
          page_text: clean(document.body?.innerText).slice(0, 4000),
          labels,
          frames,
          description_context,
          controls,
        }
      })()`,
      returnByValue: true,
    })
    const snapshot = result?.result?.value
    if (!snapshot || typeof snapshot !== 'object') {
      throw new Error('未能读取账号浏览器当前页面')
    }
    const accessibilityTree = await debuggerInstance.sendCommand('Accessibility.getFullAXTree')
    const accessibility = (accessibilityTree.nodes || [])
      .map((node) => ({
        role: String(node.role?.value || ''),
        name: String(node.name?.value || ''),
        value: String(node.value?.value || ''),
        description: String(node.description?.value || ''),
        disabled: Boolean(node.properties?.some((property) => (
          property.name === 'disabled' && property.value?.value
        ))),
      }))
      .filter((node) => (
        ['button', 'textbox', 'combobox', 'radio', 'checkbox'].includes(node.role)
        && (node.name || node.value || node.description)
      ))
      .slice(0, 200)
    return {
      account_id: accountId,
      partition: `persist:${accountId}`,
      ...snapshot,
      accessibility,
    }
  } finally {
    if (attachedByUs) {
      try {
        debuggerInstance.detach()
      } catch {
        // The window may have been closed while the page inspection was active.
      }
    }
  }
}

/**
 * 打开账号页面并调用闲鱼官方 mtop 接口。
 *
 * 页面自带 lib.mtop（含登录态与签名），直接调用比模拟填表稳定。
 */
async function runAccountContextMtop({ accountId, api, data = {}, version = '1.0', show = false }) {
  validateAccountContextRequest(accountId)
  if (typeof api !== 'string' || !/^mtop\.[A-Za-z0-9._]{4,120}$/.test(api)) {
    throw new Error('闲鱼接口名不合法')
  }
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const debuggerInstance = browserWindow.webContents.debugger
  // IM 事件流会长期 attach 调试器；此时复用它，避免两处争抢。
  const existingStream = accountImStreams.get(accountId)
  if (existingStream?.initialized && existingStream.debuggerInstance === debuggerInstance) {
    return await callAccountContextMtop(debuggerInstance, api, data, version)
  }
  if (debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }
  let attachedByUs = false
  try {
    debuggerInstance.attach('1.3')
    attachedByUs = true
    if (!browserWindow.webContents.getURL().startsWith('https://seller.goofish.com/')) {
      await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
      await waitForAccountContextPage(2500)
    }
    return await callAccountContextMtop(debuggerInstance, api, data, version)
  } finally {
    if (attachedByUs) {
      try {
        debuggerInstance.detach()
      } catch {
        // 窗口可能在调用期间被关闭
      }
    }
  }
}

function waitForAccountContextPage(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))}

function buildPublishDescription(itemData) {
  const title = String(itemData?.title || '').trim()
  const description = String(itemData?.description || '').trim()
  const text = title && description ? `${title}\n\n${description}` : (title || description)
  if (!text) {
    throw new Error('商品标题和描述不能为空')
  }
  if (text.length > 1500) {
    throw new Error('商品标题和描述合计超过闲鱼发布页 1500 字限制')
  }
  return text
}


async function evaluateAccountContextPage(debuggerInstance, expression, argument) {
  const response = await debuggerInstance.sendCommand('Runtime.evaluate', {
    expression: `(${expression})(${JSON.stringify(argument)})`,
    awaitPromise: true,
    returnByValue: true,
  })
  return response?.result?.value
}

/**
 * 在账号页面里调用闲鱼官方 mtop 接口。
 *
 * 页面自带 lib.mtop（带登录态与签名），直接调用比模拟填表稳定：
 * 不依赖页面 DOM 结构，闲鱼改版也不会失效。
 *
 * 卖家侧接口需要三个额外参数，缺任一个都会返回
 * ``FAIL_BIZ_IDLE_USER_UNAUTHORIZED::无权限访问``（站点CODE不能为空）：
 *   appKey=34839810、accountSite=xianyu、ext_headers.idle_site_biz_code=COMMONPRO
 */
const ACCOUNT_CONTEXT_SELLER_APP_KEY = '34839810'
const ACCOUNT_CONTEXT_SITE_BIZ_CODE = 'COMMONPRO'

async function callAccountContextMtop(debuggerInstance, api, data = {}, version = '1.0') {
  const payload = JSON.stringify({
    api,
    data,
    version,
    appKey: ACCOUNT_CONTEXT_SELLER_APP_KEY,
    siteBizCode: ACCOUNT_CONTEXT_SITE_BIZ_CODE,
  })
  const result = await evaluateAccountContextPage(
    debuggerInstance,
    `(args) => (async () => {
      const lib = globalThis.lib && globalThis.lib.mtop
      if (!lib || typeof lib.request !== 'function') {
        return { ok: false, message: '页面未提供 mtop 调用能力' }
      }
      try {
        const response = await lib.request({
          api: args.api,
          data: args.data,
          type: 'post',
          v: args.version,
          dataType: 'json',
          valueType: ['mtop.taobao.idle.trade.merchant.sold.get', 'mtop.taobao.idle.merchant.refund.list'].includes(args.api) ? 'string' : undefined,
          appKey: args.appKey,
          accountSite: 'xianyu',
          needLoginPC: true,
          sessionOption: 'AutoLoginOnly',
          ext_headers: { idle_site_biz_code: args.siteBizCode },
        })
        const ret = Array.isArray(response && response.ret) ? response.ret : []
        const failed = ret.some((item) => typeof item === 'string' && /^FAIL|^ABORT/i.test(item))
        return { ok: !failed, ret, data: (response && response.data) || null }
      } catch (error) {
        const detail = error && (error.ret || error.message)
        return { ok: false, ret: Array.isArray(detail) ? detail : [], message: String(detail || error) }
      }
    })()`,
    JSON.parse(payload),
  )
  if (!result || typeof result !== 'object') {
    throw new Error(`闲鱼接口 ${api} 调用无响应`)
  }
  return result
}


/**
 * 解析宝贝所在地。
 *
 * 闲鱼要求 itemAddrDTO 是可定位的行政区对象，只给文本会报
 * FAIL_BIZ_ITEM_EDIT_INVALID_MAP_LOCATION。
 *
 * 解析顺序：
 *   1. 素材/地址库给的关键词 -> lbs.address 解析成省市区 + 经纬度
 *   2. 关键词解析不出来 -> poi.get 取账号在闲鱼上的默认地址
 *   3. 都失败 -> 内置兜底，保证发布不被地址阻断
 */
const ACCOUNT_CONTEXT_FALLBACK_ADDRESS = {
  prov: '北京',
  city: '北京',
  area: '东城区',
  divisionId: 110101,
  gps: '39.919858,116.403942',
  poiId: 'B0FFHULPKN',
  poiName: '东城区',
}

// lbs.address 的 location 是 "经度,纬度"，itemAddrDTO.gps 要 "纬度,经度"。
function formatAccountContextGps(location) {
  const parts = String(location || '').split(',').map((part) => part.trim())
  if (parts.length !== 2 || !parts.every((part) => part && Number.isFinite(Number(part)))) {
    return null
  }
  return `${parts[1]},${parts[0]}`
}

async function resolveAccountContextAddress(debuggerInstance, addressText) {
  const keyword = String(addressText || '').trim()
  if (keyword) {
    const result = await callAccountContextMtop(
      debuggerInstance,
      'mtop.taobao.idle.pc.item.publish.lbs.address',
      { requestJson: JSON.stringify({ keyword }) },
    )
    const dto = result?.data?.data?.lbsAddressDTO
    const gps = formatAccountContextGps(dto?.location)
    if (result?.ok && dto?.province && gps) {
      return {
        prov: dto.province,
        city: dto.city || dto.province,
        area: dto.area || dto.city || dto.province,
        divisionId: Number(dto.divisionId) || ACCOUNT_CONTEXT_FALLBACK_ADDRESS.divisionId,
        gps,
        poiName: dto.area || dto.city || dto.province,
      }
    }
  }
  const poi = await callAccountContextMtop(
    debuggerInstance,
    'mtop.taobao.idle.local.poi.get',
    { longitude: 116.403324, latitude: 39.919353 },
  )
  const selected = poi?.data?.selectedPoi
  const poiGps = selected?.latitude && selected?.longitude
    ? `${selected.latitude},${selected.longitude}`
    : null
  if (poi?.ok && selected?.prov && poiGps) {
    return {
      prov: selected.prov,
      city: selected.city || selected.prov,
      area: selected.area || selected.city || selected.prov,
      divisionId: Number(selected.divisionId) || ACCOUNT_CONTEXT_FALLBACK_ADDRESS.divisionId,
      gps: poiGps,
      poiId: selected.poiId,
      poiName: selected.poi || selected.area,
    }
  }
  return { ...ACCOUNT_CONTEXT_FALLBACK_ADDRESS }
}

/**
 * 把素材的 sku_config 转成发布接口要的规格结构。
 *
 * 发布接口用两个成对字段描述多规格（从发布页 bundle 挖出，实测有效）：
 *   itemProperties  规格定义  [{propertyName, propertyValues:[{propertyValue}]}]
 *   itemSkuList     价格库存  [{priceInCent, quantity, propertyList:[{propertyText,valueText}]}]
 * 注意 priceInCent 是「分」的字符串，且带规格时商品 quantity 要等于各规格库存之和。
 *
 * sku_config 结构：{specs:[{name, values:[{name}]}], skus:[{specs:[值名], price, stock}]}
 */
function buildAccountContextSkuPayload(itemData) {
  const config = itemData?.sku_config
  const specs = Array.isArray(config?.specs) ? config.specs : []
  const skus = Array.isArray(config?.skus) ? config.skus : []
  if (!specs.length || !skus.length) return null

  const itemProperties = specs
    .filter((spec) => spec?.name && Array.isArray(spec.values) && spec.values.length)
    .map((spec) => ({
      propertyName: String(spec.name),
      supportImage: false,
      propertyValues: spec.values
        .filter((value) => value?.name)
        .map((value) => ({ propertyValue: String(value.name) })),
    }))
  if (!itemProperties.length) return null

  const itemSkuList = []
  for (const sku of skus) {
    const valueNames = Array.isArray(sku?.specs) ? sku.specs.map((name) => String(name)) : []
    const price = Number(sku?.price)
    const quantity = Number.isFinite(Number(sku?.stock)) && Number(sku.stock) > 0
      ? Math.floor(Number(sku.stock))
      : 999
    if (!valueNames.length || !Number.isFinite(price) || price <= 0) continue
    itemSkuList.push({
      priceInCent: String(Math.round(price * 100)),
      quantity,
      propertyList: itemProperties.map((property, index) => ({
        propertyText: property.propertyName,
        valueText: valueNames[index] || '',
      })).filter((entry) => entry.valueText),
    })
  }
  if (!itemSkuList.length) return null
  return {
    itemProperties,
    itemSkuList,
    totalStock: itemSkuList.reduce((sum, sku) => sum + sku.quantity, 0),
  }
}

/**
 * 通过闲鱼 mtop 接口发布商品。
 *
 * 与页面填表相比：不依赖 DOM 结构，库存/价格等字段直接传参，
 * 闲鱼前端改版也不会失效。
 */
async function publishAccountContextItemViaApi({ accountId, itemData, show = false }) {
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const debuggerInstance = browserWindow.webContents.debugger
  const existingStream = accountImStreams.get(accountId)
  const reuseStream = Boolean(
    existingStream?.initialized && existingStream.debuggerInstance === debuggerInstance,
  )
  if (!reuseStream && debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }
  let attachedByUs = false
  try {
    if (!reuseStream) {
      debuggerInstance.attach('1.3')
      attachedByUs = true
    }
    if (!browserWindow.webContents.getURL().startsWith('https://seller.goofish.com/')) {
      await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
      await waitForAccountContextPage(2500)
    }
    const price = Number(itemData.price)
    const originalPrice = Number(itemData.original_price)
    const stock = Number.isFinite(Number(itemData.stock)) && Number(itemData.stock) > 0
      ? Math.floor(Number(itemData.stock))
      : 999
    // 结构与闲鱼发布页实际发出的请求一致（CDP 抓包确认）。
    // 发布页的 catId 必须是闲鱼类目数字 ID。素材/前端传来的 category 是
    // 中文分类名（如「其他」「数码家电」），直接当 catId 发出去会被闲鱼
    // 判为非法 JSON（FAIL_BIZ_JSON_ERROR），所以非纯数字一律回退默认类目。
    const rawCategory = String(itemData.category || '').trim()
    const categoryId = /^\d+$/.test(rawCategory) ? rawCategory : '50023914'
    const channelCatId = String(itemData.channel_category_id || '201461105')
    const tbCatId = String(itemData.tb_category_id || '5008733')
    const categoryName = String(itemData.category_name || rawCategory || '其他服务')
    // 闲鱼要求提供可定位的行政区，缺失会报
    // FAIL_BIZ_ITEM_EDIT_INVALID_MAP_LOCATION。素材里的 address 是
    // 文本关键词，必须先解析成结构化地址才能塞进 itemAddrDTO。
    const resolvedAddress = await resolveAccountContextAddress(debuggerInstance, itemData.address)
    // 带规格时闲鱼用 itemProperties + itemSkuList 描述多规格，
    // 商品级 quantity 要等于各规格库存之和（发布页就是这么算的）。
    const skuPayload = buildAccountContextSkuPayload(itemData)
    const inputJson = {
      freebies: false,
      itemTypeStr: 'b',
      quantity: skuPayload ? skuPayload.totalStock : stock,
      simpleItem: skuPayload ? 'false' : 'true',
      ...(skuPayload
        ? { itemProperties: skuPayload.itemProperties, itemSkuList: skuPayload.itemSkuList }
        : {}),
      imageInfoDOList: (itemData.image_urls || []).map((image, index) => ({
        extraInfo: { isH: 'false', isT: 'false', raw: 'false' },
        isQrCode: false,
        url: typeof image === 'string' ? image : String(image?.url || ''),
        heightSize: Number(itemData.image_height) || 800,
        widthSize: Number(itemData.image_width) || 800,
        major: index === 0,
        type: 0,
        status: 'done',
      })),
      itemTextDTO: {
        desc: buildPublishDescription(itemData),
        title: String(itemData.title || '').trim(),
        titleDescSeparate: false,
      },
      itemLabelExtList: [
        {
          channelCateName: categoryName,
          valueId: null,
          channelCateId: channelCatId,
          valueName: null,
          tbCatId,
          subPropertyId: null,
          labelType: 'common',
          subValueId: null,
          labelId: null,
          propertyName: '分类',
          isUserClick: '0',
          isUserCancel: null,
          from: 'newPublishChoice',
          propertyId: '-10000',
          labelFrom: 'newPublish',
          text: categoryName,
          properties: `-10000##分类:${channelCatId}##${categoryName}`,
        },
      ],
      itemPriceDTO: {
        priceInCent: String(Math.round(price * 100)),
        ...(Number.isFinite(originalPrice) && originalPrice > 0
          ? { origPriceInCent: String(Math.round(originalPrice * 100)) }
          : {}),
      },
      userRightsProtocols: [
        { enable: false, serviceCode: 'FAST_DELIVERY_48_HOUR' },
        { enable: false, serviceCode: 'FAST_DELIVERY_24_HOUR' },
        { enable: false, serviceCode: 'VIRTUAL_NONCONFORMITY_FREE_REFUND_SERVICE' },
        { enable: false, serviceCode: 'SKILL_PLAY_NO_MIND' },
      ],
      itemPostFeeDTO: {
        canFreeShipping: true,
        supportFreight: true,
        onlyTakeSelf: false,
        ...(Number(itemData.postage) > 0
          ? { postPriceInCent: String(Math.round(Number(itemData.postage) * 100)) }
          : {}),
      },
      itemAddrDTO: resolvedAddress,
      _bizField: { '665109163': {} },
      leadCard: String(itemData.lead_card || '0'),
      defaultPrice: false,
      itemCatDTO: {
        catId: categoryId,
        catName: categoryName,
        channelCatId,
        tbCatId,
      },
      uniqueCode: `${Date.now()}${Math.floor(Math.random() * 1000)}`,
      sourceId: 'pcBackendPublish',
      bizcode: 'pcMainPublish',
      publishScene: 'pcBackendPublish',
    }
    const result = await callAccountContextMtop(
      debuggerInstance,
      'mtop.idle.pc.backend.idleitem.publish',
      { inputJson: JSON.stringify(inputJson) },
    )
    const itemId = result?.data?.itemId || result?.data?.id || null
    return {
      success: Boolean(result?.ok),
      account_id: accountId,
      item_id: itemId,
      ret: result?.ret,
      address: resolvedAddress,
      message: result?.ok
        ? '商品已通过接口发布'
        : `接口发布失败: ${(result?.ret || []).join('、') || result?.message || '未知错误'}`,
    }
  } finally {
    if (attachedByUs) {
      try {
        debuggerInstance.detach()
      } catch {
        // 窗口可能在发布期间被关闭
      }
    }
  }
}
async function updateAccountContextProduct({
  accountId,
  productId,
  price = null,
  originalPrice = null,
  stock = null,
  skuItems = null,
  contactCard = null,
  show = true,
}) {
  validateAccountContextRequest(accountId, 'https://seller.goofish.com/')
  if (typeof productId !== 'string' || !productId.trim()) {
    throw new Error('商品标识不能为空')
  }
  if (price === null && originalPrice === null && stock === null && (!Array.isArray(skuItems) || !skuItems.length) && typeof contactCard !== 'boolean') {
    throw new Error('至少提供一个待更新的平台字段')
  }
  const browserWindow = getOrCreateAccountWindow(accountId, { show })
  const debuggerInstance = browserWindow.webContents.debugger
  const existingStream = accountImStreams.get(accountId)
  const reuseStream = Boolean(
    existingStream?.initialized && existingStream.debuggerInstance === debuggerInstance,
  )
  if (!reuseStream && debuggerInstance.isAttached()) {
    throw new Error('账号浏览器调试器正在被其他功能使用')
  }
  const itemId = productId.trim()
  let attachedByUs = false
  try {
    if (!reuseStream) {
      debuggerInstance.attach('1.3')
      attachedByUs = true
    }
    if (!browserWindow.webContents.getURL().startsWith('https://seller.goofish.com/')) {
      await browserWindow.loadURL(ACCOUNT_CONTEXT_IM_URL)
      await waitForAccountContextPage(2500)
    }
    const current = await callAccountContextMtop(
      debuggerInstance,
      'mtop.idle.pc.backend.idleitem.editdetail',
      { itemId },
    )
    if (!current?.ok) {
      return {
        success: false,
        manual_update_required: true,
        ret: current?.ret,
        message: `读取商品编辑详情失败: ${(current?.ret || []).join('、') || current?.message || '未知错误'}`,
      }
    }
    const inputJson = { ...(current.data || {}) }
    const applied = []
    if (price !== null && price !== undefined) {
      inputJson.itemPriceDTO = {
        ...(inputJson.itemPriceDTO || {}),
        priceInCent: String(Math.round(Number(price) * 100)),
      }
      applied.push('价格')
    }
    if (originalPrice !== null && originalPrice !== undefined) {
      inputJson.itemPriceDTO = {
        ...(inputJson.itemPriceDTO || {}),
        origPriceInCent: String(Math.round(Number(originalPrice) * 100)),
      }
      applied.push('原价')
    }
    if (stock !== null && stock !== undefined) {
      inputJson.quantity = String(Math.floor(Number(stock)))
      applied.push('库存')
    }
    if (typeof contactCard === 'boolean') {
      inputJson.leadCard = contactCard ? '1' : '0'
      applied.push('留资卡')
    }
    if (Array.isArray(skuItems) && skuItems.length) {
      // SKU 结构来自 editdetail 的 itemSkuList，按 sku_text 匹配后改价与库存。
      const rows = Array.isArray(inputJson.itemSkuList) ? inputJson.itemSkuList : []
      const missing = []
      for (const [index, sku] of skuItems.entries()) {
        const label = String(sku?.sku_text || '').replace(/\s+/g, '')
        const row = rows.find((candidate) => {
          const texts = (candidate?.propertyList || [])
            .map((property) => property?.valueText || property?.propertyText || '')
            .join('')
          return label && texts.replace(/\s+/g, '').includes(label)
        }) || rows[index]
        if (!row) {
          missing.push(label || String(index + 1))
          continue
        }
        if (sku?.price !== null && sku?.price !== undefined) {
          row.price = String(Math.round(Number(sku.price) * 100))
        }
        if (sku?.stock !== null && sku?.stock !== undefined) {
          row.quantity = String(Math.floor(Number(sku.stock)))
          row.features = { ...(row.features || {}), idleOriginalQuantity: String(Math.floor(Number(sku.stock))) }
        }
      }
      if (missing.length) {
        return {
          success: false,
          manual_update_required: true,
          message: `商品编辑详情里找不到这些规格: ${missing.join('、')}`,
        }
      }
      applied.push('规格')
    }
    inputJson.sourceId = 'pcBackendPublish'
    inputJson.bizcode = 'pcMainPublish'
    inputJson.publishScene = 'pcBackendPublish'
    const result = await callAccountContextMtop(
      debuggerInstance,
      'mtop.idle.pc.backend.idleitem.edit',
      { inputJson: JSON.stringify(inputJson) },
    )
    if (!result?.ok) {
      return {
        success: false,
        ret: result?.ret,
        message: `接口编辑失败: ${(result?.ret || []).join('、') || result?.message || '未知错误'}`,
      }
    }
    // 接口返回 ok 即视为改成功。
    //
    // 这里曾有一道「回读校验」：拿 edit 响应的 data 与期望值比对，不一致就判失败并
    // 提示「需人工操作」。但该响应未必携带 itemPriceDTO/quantity，`Number(undefined)
    // === Number(1000)` 为假，于是**即使闲鱼侧已改成功也会被判失败**，还把用户引向
    // 「手动去改」这条没有实际动作的空路径。改价/改库存是接口调用，成功即成功。
    const readback = result.data || {}
    return {
      success: true,
      account_id: accountId,
      partition: `persist:${accountId}`,
      product_id: itemId,
      applied,
      readback,
      message: `商品平台字段已通过接口更新: ${applied.join('、')}`,
    }
  } finally {
    if (attachedByUs) {
      try {
        debuggerInstance.detach()
      } catch {
        // The window may be closed while the update is in flight.
      }
    }
  }
}

function writeAccountBridgeResponse(response, statusCode, body) {
  response.writeHead(statusCode, { 'Content-Type': 'application/json; charset=utf-8' })
  response.end(JSON.stringify(body))
}

async function readJsonRequest(request) {
  const chunks = []
  let size = 0
  for await (const chunk of request) {
    size += chunk.length
    if (size > 65536) {
      throw new Error('请求体超过账号浏览器 bridge 限制')
    }
    chunks.push(chunk)
  }
  if (!chunks.length) return {}
  return JSON.parse(Buffer.concat(chunks).toString('utf-8'))
}

function readDevToolsActivePort() {
  // 兜底路径：只在预选端口不可用时才走。该文件跨重启残留，读到的可能是
  // 已退出实例的旧端口，所以调用方必须再确认端口真的可连（见 resolveDevtoolsPort）。
  const portFile = path.join(app.getPath('userData'), 'DevToolsActivePort')
  try {
    const [port] = fs.readFileSync(portFile, 'utf-8').split('\n')
    const parsed = Number.parseInt(port, 10)
    return Number.isInteger(parsed) && parsed > 0 ? parsed : null
  } catch {
    return null
  }
}

function probePort(port) {
  return new Promise((resolve) => {
    if (!port) {
      resolve(false)
      return
    }
    const socket = net.createConnection({ host: '127.0.0.1', port }, () => {
      socket.destroy()
      resolve(true)
    })
    socket.once('error', () => {
      socket.destroy()
      resolve(false)
    })
    socket.setTimeout(1500, () => {
      socket.destroy()
      resolve(false)
    })
  })
}

async function resolveDevtoolsPort() {
  // 优先用主进程自己选定的端口（它一定属于本实例）。
  if (devtoolsPort && await probePort(devtoolsPort)) {
    return { port: devtoolsPort, source: 'self' }
  }
  // 预选失败或端口尚未就绪：等待 Chromium 起来（新实例会覆盖文件）。
  const deadline = Date.now() + 10000
  while (Date.now() < deadline) {
    const candidate = devtoolsPort || readDevToolsActivePort()
    if (candidate && await probePort(candidate)) {
      return { port: candidate, source: devtoolsPort ? 'self' : 'file' }
    }
    await new Promise((resolve) => setTimeout(resolve, 500))
  }
  // 都没就绪：如实返回失败，让调用方报「浏览器未就绪」而不是「过滑块失败」。
  return { port: null, source: 'none' }
}

function startAccountContextBridge() {
  if (accountBridgeServer) return Promise.resolve()
  accountBridgeToken = crypto.randomBytes(32).toString('hex')
  accountBridgeServer = http.createServer(async (request, response) => {
    if (!request.url?.startsWith('/v1/account-context/')) {
      writeAccountBridgeResponse(response, 404, { success: false, message: '账号浏览器 bridge 路径不存在' })
      return
    }
    const providedToken = request.headers['x-xianyu-account-bridge']
    if (providedToken !== accountBridgeToken) {
      writeAccountBridgeResponse(response, 401, { success: false, message: '账号浏览器 bridge 鉴权失败' })
      return
    }
    try {
      const requestUrl = new URL(request.url, 'http://127.0.0.1')
      if (request.method === 'GET' && requestUrl.pathname === '/v1/account-context/cdp') {
        // 只返回**确认可连**的端口：宁可如实报未就绪，也不能把失效端口交出去
        // （那会让滑块连不上，再被误报成「过滑块失败」）。
        const resolved = await resolveDevtoolsPort()
        writeAccountBridgeResponse(response, 200, {
          success: Boolean(resolved.port),
          data: {
            port: resolved.port,
            address: resolved.port ? `127.0.0.1:${resolved.port}` : null,
            source: resolved.source,
          },
          message: resolved.port
            ? undefined
            : '内置浏览器调试端口尚未就绪（端口未响应，请确认客户端窗口已打开）',
        })
        return
      }
      if (request.method === 'GET' && requestUrl.pathname === '/v1/account-context/im-events') {
        try {
          await openAccountContextImStream({
            accountId: requestUrl.searchParams.get('account_id') || '',
            response,
            show: requestUrl.searchParams.get('show') !== 'false',
          })
        } catch (error) {
          console.error('[IM Stream Error]', error.message, error.stack)
          writeAccountBridgeResponse(response, 400, {
            success: false,
            message: `IM 事件流初始化失败: ${error.message}`
          })
        }
        return
      }
      if (request.method !== 'POST') {
        writeAccountBridgeResponse(response, 405, { success: false, message: '账号浏览器 bridge 请求方法不支持' })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/restart') {
        writeAccountBridgeResponse(response, 200, { success: true, data: { restarting: true } })
        setTimeout(() => { app.relaunch(); app.quit() }, 1000)
        return
      }
      const payload = await readJsonRequest(request)
      const accountId = payload.account_id
      if (requestUrl.pathname === '/v1/account-context/cookies') {
        const data = await applyAccountContextCookies({ accountId, cookies: payload.cookies })
        writeAccountBridgeResponse(response, 200, { success: true, data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/open') {
        const data = await openAccountContext({
          accountId,
          url: payload.url,
          show: payload.show !== false,
        })
        writeAccountBridgeResponse(response, 200, { success: true, data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/state') {
        validateAccountContextRequest(accountId)
        const browserWindow = accountWindows.get(accountId)
        writeAccountBridgeResponse(response, 200, {
          success: true,
          data: browserWindow && !browserWindow.isDestroyed()
            ? {
                account_id: accountId,
                partition: `persist:${accountId}`,
                target_id: await getAccountContextTargetId(browserWindow),
                url: browserWindow.webContents.getURL(),
                title: browserWindow.getTitle(),
                visible: browserWindow.isVisible(),
              }
            : { account_id: accountId, partition: `persist:${accountId}`, active: false },
        })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/read-detail') {
        const data = await readAccountContextItemDetail({
          accountId,
          itemId: payload.item_id,
          timeoutMs: payload.timeout_ms,
          show: payload.show !== false,
        })
        writeAccountBridgeResponse(response, 200, { success: true, data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/mtop') {
        const data = await runAccountContextMtop({
          accountId,
          api: payload.api,
          data: payload.data,
          version: payload.version,
          show: payload.show === true,
        })
        writeAccountBridgeResponse(response, 200, { success: Boolean(data.ok), data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/search') {
        const data = await searchAccountContextItems({
          accountId,
          keyword: payload.keyword,
          page: payload.page,
          pageSize: payload.page_size,
          timeoutMs: payload.timeout_ms,
          show: payload.show === true,
        })
        writeAccountBridgeResponse(response, 200, { success: true, data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/inspect') {
        const data = await inspectAccountContextPage({
          accountId,
          show: payload.show !== false,
        })
        writeAccountBridgeResponse(response, 200, { success: true, data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/publish') {
        const data = await publishAccountContextItemViaApi({
          accountId,
          itemData: payload.item_data,
          show: payload.show === true,
        })
        writeAccountBridgeResponse(response, 200, { success: Boolean(data.success), data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/product-update') {
        const data = await updateAccountContextProduct({
          accountId,
          productId: payload.product_id,
          price: payload.price,
          originalPrice: payload.original_price,
          stock: payload.stock,
          skuItems: payload.sku_items,
          contactCard: payload.contact_card,
          show: payload.show !== false,
        })
        writeAccountBridgeResponse(response, 200, { success: Boolean(data.success), data })
        return
      }
      if (requestUrl.pathname === '/v1/account-context/im-send') {
        const data = await sendAccountContextImFrame({ accountId, payload: payload.payload })
        writeAccountBridgeResponse(response, 200, { success: true, data })
        return
      }
      writeAccountBridgeResponse(response, 404, { success: false, message: '账号浏览器 bridge 操作不存在' })
    } catch (error) {
      appendElectronLog(`[account-context:bridge] ${error.message || error}`)
      writeAccountBridgeResponse(response, 400, { success: false, message: error.message || '账号浏览器 bridge 请求失败' })
    }
  })
  return new Promise((resolve, reject) => {
    accountBridgeServer.once('error', reject)
    accountBridgeServer.listen(0, '127.0.0.1', () => {
      accountBridgeServer.off('error', reject)
      const address = accountBridgeServer.address()
      accountBridgePort = typeof address === 'object' && address ? address.port : null
      appendElectronLog(`[account-context:started] port=${accountBridgePort}`)
      resolve()
    })
  })
}

function stopAccountContextBridge() {
  closeAccountContextWindows()
  if (accountBridgeServer) {
    accountBridgeServer.close()
    accountBridgeServer = null
  }
  accountBridgePort = null
  accountBridgeToken = null
}

function pathExists(targetPath) {
  try {
    return fs.existsSync(targetPath)
  } catch {
    return false
  }
}

function resolveProjectRoot() {
  if (process.env.XIANYU_PROJECT_ROOT && pathExists(process.env.XIANYU_PROJECT_ROOT)) {
    return process.env.XIANYU_PROJECT_ROOT
  }

  if (app.isPackaged) {
    const candidates = [
      path.join(process.resourcesPath, 'app'),
      path.join(process.resourcesPath, 'runtime'),
      path.dirname(process.execPath),
    ]
    const packagedRoot = candidates.find((candidate) => (
      pathExists(path.join(candidate, 'launcher')) &&
      pathExists(path.join(candidate, 'frontend', 'dist', 'index.html'))
    ))
    if (packagedRoot) {
      return packagedRoot
    }
  }

  return path.resolve(__dirname, '..')
}

const projectRoot = resolveProjectRoot()
app.setName(appName)
if (process.platform === 'win32') {
  app.setAppUserModelId(appName)
}

// 在 ready 之前把调试端口定下来交给 Chromium（appendSwitch 只在 ready 前生效）。
// 拿不到空闲端口时退回 Chromium 自选（'0'），此时 /cdp 会读 DevToolsActivePort 兜底。
devtoolsPort = pickFreePortSync()
app.commandLine.appendSwitch('remote-debugging-port', devtoolsPort ? String(devtoolsPort) : '0')
// 记下端口来源，便于排查「连不上内置浏览器」类问题。
appendElectronLog(
  devtoolsPort
    ? `[devtools] 已选定调试端口 ${devtoolsPort}`
    : '[devtools] 未能预选端口，回退 Chromium 自选（/cdp 将读 DevToolsActivePort）'
)

const gotSingleInstanceLock = app.requestSingleInstanceLock()
if (!gotSingleInstanceLock) {
  app.quit()
}

function resolveAppIconPath() {
  const candidates = process.platform === 'win32'
    ? [
        path.join(projectRoot, 'launcher', 'assets', 'app-icon.ico'),
        path.join(projectRoot, 'frontend', 'public', 'static', 'app-icon.ico'),
      ]
    : [
        path.join(projectRoot, 'launcher', 'assets', 'app-logo.png'),
        path.join(projectRoot, 'frontend', 'public', 'static', 'app-logo-256.png'),
      ]
  return candidates.find(pathExists)
}

// 日志目录：macOS 用 ~/Library/Logs/<app>（系统惯例，且不往签名过的 .app 里写文件，
// 写包内会破坏 codesign 校验）。其它平台维持原来的 包内/工程内 logs/。
function resolveElectronLogDir() {
  if (process.platform === 'darwin') {
    try {
      const dir = app.getPath('logs')
      fs.mkdirSync(dir, { recursive: true })
      return dir
    } catch {
      // 拿不到系统日志目录时回退到工程目录，不能因为日志挂掉主流程
    }
  }
  const dir = path.join(projectRoot, 'logs')
  fs.mkdirSync(dir, { recursive: true })
  return dir
}

function appendElectronLog(message) {
  try {
    fs.appendFileSync(
      path.join(resolveElectronLogDir(), 'electron-main.log'),
      `[${new Date().toISOString()}] ${message}\n`,
      'utf-8',
    )
  } catch {
    // Electron must still fail normally if logging itself is unavailable.
  }
}

function resolvePythonExecutable() {
  if (process.env.XIANYU_PYTHON_EXECUTABLE) {
    return process.env.XIANYU_PYTHON_EXECUTABLE
  }

  const bundledCandidates = process.platform === 'win32'
    ? ['pythonw.exe', 'python.exe', 'python3.exe', 'python']
    : ['python3', 'python']
  for (const name of bundledCandidates) {
    const candidate = path.join(projectRoot, name)
    if (pathExists(candidate)) {
      return candidate
    }
  }

  const candidates = process.platform === 'win32'
    ? ['py', 'python.exe', 'pythonw.exe', 'python']
    : ['python3', 'python']
  return candidates[0]
}

function resolvePythonScript(...pathParts) {
  const pyPath = path.join(projectRoot, ...pathParts)
  if (pathExists(pyPath)) {
    return pyPath
  }
  if (pyPath.endsWith('.py')) {
    const pycPath = `${pyPath.slice(0, -3)}.pyc`
    if (pathExists(pycPath)) {
      return pycPath
    }
  }
  return pyPath
}

// macOS 专用：把数据目录放到 ~/Library/Application Support/<app>/data。
// .app 内部是只读的绑定路径（且改包内文件会让签名失效），不能沿用 projectRoot/data。
// 同时把监听地址收敛到 127.0.0.1：桌面端不需要对局域网暴露，也能避开 macOS 防火墙弹窗。
function ensureMacLocalDataEnv() {
  if (process.platform !== 'darwin') {
    return {}
  }
  const dataDir = path.join(app.getPath('userData'), 'data')
  fs.mkdirSync(dataDir, { recursive: true })
  const staticDir = path.join(dataDir, 'static')
  if (!fs.existsSync(staticDir)) {
    const bundledStatic = path.join(projectRoot, 'backend-web', 'static')
    if (fs.existsSync(bundledStatic)) {
      fs.cpSync(bundledStatic, staticDir, { recursive: true })
      appendElectronLog(`[mac-data] 已初始化静态资源目录: ${staticDir}`)
    }
  }
  const sqlitePath = path.join(dataDir, 'app.sqlite')
  if (!fs.existsSync(sqlitePath)) {
    const templatePath = path.join(projectRoot, 'data', 'app.sqlite.template')
    if (fs.existsSync(templatePath)) {
      fs.copyFileSync(templatePath, sqlitePath)
      appendElectronLog(`[mac-data] 已用模板初始化本地数据库: ${sqlitePath}`)
    } else {
      appendElectronLog(`[mac-data] 模板数据库缺失: ${templatePath}`)
    }
  }
  return {
    LOCAL_CLIENT_DATA_DIR: dataDir,
    LOCAL_SQLITE_PATH: sqlitePath,
    LOCAL_BROWSER_PROFILE_DIR: path.join(dataDir, 'browser_profile'),
    // 包体只读：三个服务的日志与 stdout 统一落到 ~/Library/Logs/<app>。
    LOCAL_LOG_DIR: resolveElectronLogDir(),
    // 运行时不要再往包里写 __pycache__（会破坏 .app 的签名封印）。
    PYTHONDONTWRITEBYTECODE: '1',
    // 自动备份默认落到 <包内>/backups，同样要挪到用户目录。
    BACKUP_DIR: path.join(dataDir, 'backups'),
    // 上传目录与热更包目录同理；launcher 进程自己在导入期也会建这两个目录，
    // 只靠子进程环境来不及，必须在这里就指到用户目录。
    STATIC_DIR: path.join(dataDir, 'static'),
    HOTFIX_RELEASE_DIR: path.join(dataDir, 'hotfix_releases'),
    HOST: '127.0.0.1',
  }
}

function startLocalRuntime() {
  if (runtimeProcess) {
    return
  }

  const scriptPath = resolvePythonScript('launcher', 'electron_runtime.py')
  runtimeProcess = spawn(resolvePythonExecutable(), [scriptPath], {
    cwd: projectRoot,
    env: {
      ...process.env,
      ...ensureMacLocalDataEnv(),
      LOCAL_CLIENT_MODE: 'true',
      DATABASE_BACKEND: 'sqlite',
      FRONTEND_PORT: String(frontendPort),
      PYTHONPATH: projectRoot,
      ELECTRON_ACCOUNT_BRIDGE_URL: `http://127.0.0.1:${accountBridgePort}/v1/account-context`,
      ELECTRON_ACCOUNT_BRIDGE_TOKEN: accountBridgeToken || '',
      AUTO_START_WEBSOCKET: 'false',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  })

  runtimeProcess.stdout.on('data', (chunk) => {
    appendElectronLog(`[runtime:stdout] ${chunk.toString('utf-8').trimEnd()}`)
  })
  runtimeProcess.stderr.on('data', (chunk) => {
    appendElectronLog(`[runtime:stderr] ${chunk.toString('utf-8').trimEnd()}`)
  })
  runtimeProcess.on('error', (error) => {
    appendElectronLog(`[runtime:error] ${error.message || error}`)
  })
  runtimeProcess.on('exit', () => {
    appendElectronLog('[runtime:exit]')
    runtimeProcess = null
  })
}

function stopLocalRuntime() {
  if (!runtimeProcess) {
    return
  }
  const processToStop = runtimeProcess
  runtimeProcess = null
  if (process.platform === 'win32' && processToStop.pid) {
    try {
      const killResult = spawnSync('taskkill', ['/F', '/T', '/PID', String(processToStop.pid)], {
        stdio: 'ignore',
        windowsHide: true,
        timeout: 5000,
      })
      // 超时（error=ETIMEDOUT）或非零退出都不会 throw，需显式检查并走 kill 兜底
      if (!killResult.error && killResult.status === 0) {
        return
      }
      appendElectronLog(
        `[runtime:taskkill:fallback] error=${(killResult.error && killResult.error.message) || ''} status=${killResult.status}`
      )
    } catch (error) {
      appendElectronLog(`[runtime:taskkill:error] ${error.message || error}`)
    }
  }
  processToStop.kill()
}

function runActivationAction(action, payload = {}) {
  const scriptPath = resolvePythonScript('launcher', 'electron_activation.py')
  const requestBody = JSON.stringify(payload)

  return new Promise((resolve) => {
    let settled = false
    const child = spawn(resolvePythonExecutable(), [scriptPath, action], {
      cwd: projectRoot,
      env: {
        ...process.env,
        // 激活/续期会把 license.dat 写到 LOCAL_CLIENT_DATA_DIR：不注入的话在 macOS 上
        // 会退回 <包内>/data（写进只读包体且后端读不到 → 所有业务接口 403）。
        ...ensureMacLocalDataEnv(),
        LOCAL_CLIENT_MODE: 'true',
        PYTHONPATH: projectRoot,
      },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    })
    const timeout = setTimeout(() => {
      if (settled) {
        return
      }
      settled = true
      child.kill()
      resolve({ success: false, message: '激活接口请求超时', data: null })
    }, 15000)

    let stdout = ''
    let stderr = ''
    child.stdout.on('data', (chunk) => {
      stdout += chunk.toString('utf-8')
    })
    child.stderr.on('data', (chunk) => {
      stderr += chunk.toString('utf-8')
    })
    child.on('error', (error) => {
      if (settled) {
        return
      }
      settled = true
      clearTimeout(timeout)
      resolve({ success: false, message: error.message || '激活助手启动失败', data: null })
    })
    child.on('close', (code) => {
      if (settled) {
        return
      }
      settled = true
      clearTimeout(timeout)
      try {
        const parsed = JSON.parse(stdout || '{}')
        resolve(parsed)
      } catch {
        resolve({ success: false, message: code === 0 ? '激活助手返回异常' : (stderr.trim() || '激活助手执行失败'), data: null })
      }
    })
    child.stdin.end(requestBody)
  })
}

function registerActivationIpc() {
  ipcMain.handle('xianyu:activation:get-machine-id', () => runActivationAction('machine-id'))
  ipcMain.handle('xianyu:activation:status', () => runActivationAction('status'))
  ipcMain.handle('xianyu:activation:identity', () => runActivationAction('identity'))
  ipcMain.handle('xianyu:activation:redeem', (_event, payload) => runActivationAction('redeem', payload))
  ipcMain.handle('xianyu:activation:rebind', (_event, payload) => runActivationAction('rebind', payload))
}

function registerAccountContextIpc() {
  ipcMain.handle('xianyu:account-context:get-info', (event) => {
    const accountId = accountWindowIds.get(event.sender.id)
    if (!accountId) {
      return { success: false, message: '当前页面不是账号浏览器上下文' }
    }
    return { success: true, data: { account_id: accountId, partition: `persist:${accountId}` } }
  })
}

function waitForFrontend(timeoutMs = LOCAL_CLIENT_STARTUP_TIMEOUT_MS) {
  const startedAt = Date.now()
  const healthUrl = `http://127.0.0.1:${frontendPort}/`

  return new Promise((resolve, reject) => {
    const probe = () => {
      const req = http.get(healthUrl, (res) => {
        res.resume()
        if (res.statusCode && res.statusCode >= 200 && res.statusCode < 500) {
          resolve()
          return
        }
        schedule()
      })
      req.on('error', schedule)
      req.setTimeout(1500, () => {
        req.destroy()
        schedule()
      })
    }

    const schedule = () => {
      if (Date.now() - startedAt > timeoutMs) {
        reject(new Error('本地客户端界面启动超时'))
        return
      }
      setTimeout(probe, 500)
    }

    probe()
  })
}

function isAllowedLocalUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl)
    return parsed.hostname === '127.0.0.1' && Number.parseInt(parsed.port || '80', 10) === frontendPort
  } catch {
    return false
  }
}

function resolveTrayIconPath() {
  // macOS 的 nativeImage 不支持 .ico，必须优先命中 PNG，否则托盘是空图标。
  // （app-logo-256.png 是历史候选，仓库里实际只有 app-logo.png / app-icon.ico。）
  const candidates = [
    path.join(projectRoot, 'launcher', 'assets', 'app-logo-256.png'),
    path.join(projectRoot, 'frontend', 'public', 'static', 'app-logo-256.png'),
    path.join(projectRoot, 'launcher', 'assets', 'app-logo.png'),
    path.join(projectRoot, 'frontend', 'public', 'static', 'app-logo.png'),
    path.join(projectRoot, 'launcher', 'assets', 'app-icon.ico'),
  ]
  return candidates.find(pathExists)
}

function showMainWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}

/** 关闭窗口：直接最小化到状态栏（像微信/QQ 的体验），托盘气泡提示后台仍在运行 */
function handleWindowClose() {
  if (isQuitting || !mainWindow || mainWindow.isDestroyed()) return
  mainWindow.hide()
  if (tray) {
    try {
      tray.displayBalloon({ title: appName, content: '已最小化到状态栏，自动回复/发货照常运行\n右键托盘图标可打开或退出' })
    } catch {
      // 忽略气泡失败
    }
  }
}

function createTray() {
  if (tray) return
  try {
    const iconPath = resolveTrayIconPath()
    let trayIcon = nativeImage.createEmpty()
    if (iconPath) {
      const image = nativeImage.createFromPath(iconPath)
      if (!image.isEmpty()) {
        // Windows 托盘用 16x16 小图标，256px 原图直接渲染会模糊/过大；
        // macOS 菜单栏固定高度，18x18 才能在状态栏里显示正常。
        if (process.platform === 'win32') {
          trayIcon = image.resize({ width: 16, height: 16 })
        } else if (process.platform === 'darwin') {
          trayIcon = image.resize({ width: 18, height: 18 })
        } else {
          trayIcon = image
        }
      }
    }
    tray = new Tray(trayIcon)
    tray.setToolTip(appName)
    const menu = Menu.buildFromTemplate([
      { label: '打开主界面', click: () => showMainWindow() },
      { type: 'separator' },
      { label: '退出', click: () => app.quit() },
    ])
    tray.setContextMenu(menu)
    tray.on('click', () => showMainWindow())
    tray.on('double-click', () => showMainWindow())
  } catch (error) {
    appendElectronLog(`[tray:error] ${error.message || error}`)
    tray = null
  }
}

function notifyMessage(title, body) {
  if (!Notification.isSupported()) return
  try {
    const iconPath = resolveTrayIconPath()
    const notification = new Notification({
      // 标题带品牌前缀：开发模式下系统通知的 App 名显示 electron（框架名），
      // 打包成 懒人铺货.exe 后 Windows 通知中心会自动显示产品名与产品图标
      title: title ? `${appName} · ${title}` : appName,
      body: body || '收到新消息',
      icon: iconPath || undefined,
      silent: false,
    })
    notification.on('click', () => showMainWindow())
    notification.show()
  } catch (error) {
    appendElectronLog(`[notify:error] ${error.message || error}`)
  }
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    title: appName,
    width: 1440,
    height: 900,
    minWidth: 1200,
    minHeight: 760,
    icon: resolveAppIconPath(),
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: false,
      allowRunningInsecureContent: false,
    },
  })

  mainWindow.setMenuBarVisibility(false)
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (!isAllowedLocalUrl(url)) {
      shell.openExternal(url)
    }
    return { action: 'deny' }
  })
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!isAllowedLocalUrl(url)) {
      event.preventDefault()
      shell.openExternal(url)
    }
  })

  // 关闭窗口 → 最小化到托盘（或按用户选择退出），而不是直接杀掉后台任务
  mainWindow.on('close', (event) => {
    if (isQuitting) return
    event.preventDefault()
    handleWindowClose()
  })

  // 监听器必须在 loadURL 之前注册：macOS 上 ready-to-show 常在此前已触发，
  // 之后再注册会永远等不到，窗口一直保持 show:false 的隐藏状态。
  mainWindow.once('ready-to-show', () => {
    mainWindow.show()
  })
  await mainWindow.loadURL(frontendUrl)
  if (!mainWindow.isVisible()) {
    mainWindow.show()
  }
}

if (gotSingleInstanceLock) {
  app.on('second-instance', () => {
    // 窗口可能已最小化到托盘（hide），isMinimized 判断不到，统一走 showMainWindow 唤回
    showMainWindow()
  })

  // macOS：关窗只是 hide，点 Dock 图标必须能唤回（Windows 走托盘/second-instance）。
  app.on('activate', () => {
    appendElectronLog('[mac:activate] 通过 Dock 唤回主窗口')
    showMainWindow()
  })

  app.whenReady().then(async () => {
    appendElectronLog(`projectRoot=${projectRoot}`)
    registerActivationIpc()
    registerAccountContextIpc()
    // 新消息系统通知（右下角弹窗）
    ipcMain.handle('xianyu:notify-message', (_event, payload) => {
      const title = payload && typeof payload.title === 'string' ? payload.title : ''
      const body = payload && typeof payload.body === 'string' ? payload.body : ''
      notifyMessage(title, body)
      return { success: true }
    })
    await startAccountContextBridge()
    startLocalRuntime()
    await waitForFrontend()
    await createWindow()
    createTray()
    if (smokeMode) {
      setTimeout(() => app.quit(), 1000)
    }
  }).catch((error) => {
    const message = error.message || String(error)
    appendElectronLog(`[main:error] ${message}`)
    console.error(message)
    if (!smokeMode) {
      dialog.showErrorBox(appName, `本地客户端启动失败：${message}\n\n请检查本地服务端口和日志：${path.join(projectRoot, 'logs', 'electron-main.log')}`)
    }
    app.exit(1)
  })

  app.on('window-all-closed', () => {
    // 关闭已拦截为最小化到托盘，正常不会走到这里；真正退出时由 before-quit 收尾
    if (isQuitting) {
      app.quit()
    }
  })

  // 未捕获异常只记录日志，不弹系统错误框打断使用；窗口销毁竞态等瞬时错误
  // 不应让用户看到崩溃提示。
  process.on('uncaughtException', (error) => {
    appendElectronLog(`[main:uncaught] ${error?.stack || error}`)
  })
  process.on('unhandledRejection', (reason) => {
    appendElectronLog(`[main:unhandled-rejection] ${reason?.stack || reason}`)
  })

  app.on('before-quit', () => {
    isQuitting = true
    stopLocalRuntime()
    stopAccountContextBridge()
  })
}
