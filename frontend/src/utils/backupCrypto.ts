/**
 * 云端备份加密工具（WebCrypto AES-GCM）
 *
 * 密钥策略（2026-08 重构）：
 * - 备份用随机 AES-256 密钥加密；密钥同时上传云端（backup.snapshot.key）
 * - 用户换设备：登录后从云端拉密钥自动恢复（不依赖密码）
 * - 管理员：云端接口拉密钥+分片，解密查看完整数据（用户数据可找回）
 * - 本机 localStorage 存密钥副本，日常自动备份免拉取
 */
const BACKUP_KEY_STORAGE = 'xianyu_backup_key_v1'

async function generateRandomKey(): Promise<CryptoKey> {
  return crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt'])
}

async function exportKeyB64(key: CryptoKey): Promise<string> {
  const raw = await crypto.subtle.exportKey('raw', key)
  return b64Encode(new Uint8Array(raw))
}

async function importKeyB64(b64: string): Promise<CryptoKey> {
  return crypto.subtle.importKey('raw', b64Decode(b64), { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'])
}

function b64Encode(bytes: Uint8Array): string {
  // 分块转换，避免逐字节 += 拼接（数 MB 数据时性能差）
  const chunkSize = 0x8000
  let binary = ''
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize))
  }
  return btoa(binary)
}

function b64Decode(b64: string): Uint8Array<ArrayBuffer> {
  const binary = atob(b64)
  const buffer = new ArrayBuffer(binary.length)
  const bytes = new Uint8Array(buffer)
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  return bytes
}

export function getStoredBackupKeyB64(): string | null {
  try {
    return localStorage.getItem(BACKUP_KEY_STORAGE)
  } catch {
    return null
  }
}

/** 登录后调用：已有密钥则复用，否则生成随机密钥并存本机（密钥同时会上传云端） */
export async function setupBackupKey(): Promise<string> {
  try {
    const existing = getStoredBackupKeyB64()
    if (existing) return existing
    const key = await generateRandomKey()
    const exported = await exportKeyB64(key)
    localStorage.setItem(BACKUP_KEY_STORAGE, exported)
    return exported
  } catch {
    return ''
  }
}

export async function encryptPayload(plaintext: string, keyB64: string): Promise<string> {
  const key = await importKeyB64(keyB64)
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const cipher = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv },
    key,
    new TextEncoder().encode(plaintext),
  )
  // 格式：iv(12B base64).ciphertext(base64)
  return `${b64Encode(iv)}.${b64Encode(new Uint8Array(cipher))}`
}

export async function decryptPayload(payload: string, keyB64: string): Promise<string> {
  const key = await importKeyB64(keyB64)
  const [ivB64, cipherB64] = payload.split('.')
  if (!ivB64 || !cipherB64) throw new Error('备份数据格式错误')
  const plain = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: b64Decode(ivB64) },
    key,
    b64Decode(cipherB64),
  )
  return new TextDecoder().decode(plain)
}

/**
 * 把「云端读回来的密钥」写进本机。
 *
 * 必须持久化：换设备恢复时若只用云端密钥解密而不保存，下一次同步会认为本机没有密钥，
 * 于是 setupBackupKey() 生成一把全新密钥并上传覆盖 backup.snapshot.key —— 历史快照
 * 从此永久无法解密（实际发生过的事故）。
 */
export function saveBackupKeyB64(keyB64: string): void {
  try {
    if (keyB64) localStorage.setItem(BACKUP_KEY_STORAGE, keyB64)
  } catch {
    // localStorage 不可用时仅本次会话有效，不影响恢复
  }
}

export function clearBackupKey(): void {
  try {
    localStorage.removeItem(BACKUP_KEY_STORAGE)
  } catch {
    // 忽略
  }
}
