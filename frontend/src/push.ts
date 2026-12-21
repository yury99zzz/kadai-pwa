// 通知の許可と、送り先（PushSubscription）の登録（spec「通知仕様」）。
// iPhone では iOS 16.4 以降で、ホーム画面に追加したアプリからのみ動く。

import { api } from './api'

export type PushState =
  | 'unsupported' // ブラウザが対応していない
  | 'needs-home-screen' // iPhone でホーム画面に追加していない
  | 'denied' // 通知を拒否している
  | 'granted' // 許可済みで登録もできている
  | 'default' // まだ許可していない

function isStandalone(): boolean {
  return (
    (navigator as unknown as { standalone?: boolean }).standalone === true ||
    window.matchMedia('(display-mode: standalone)').matches
  )
}

function isIOS(): boolean {
  return /iPad|iPhone|iPod/.test(navigator.userAgent)
}

export function pushSupported(): boolean {
  return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window
}

export async function currentPushState(): Promise<PushState> {
  if (isIOS() && !isStandalone()) return 'needs-home-screen'
  if (!pushSupported()) return 'unsupported'
  if (Notification.permission === 'denied') return 'denied'
  if (Notification.permission === 'default') return 'default'

  const reg = await navigator.serviceWorker.getRegistration()
  const sub = await reg?.pushManager.getSubscription()
  return sub ? 'granted' : 'default'
}

function urlBase64ToBuffer(base64: string): ArrayBuffer {
  const padding = '='.repeat((4 - (base64.length % 4)) % 4)
  const normalized = (base64 + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(normalized)
  const buffer = new ArrayBuffer(raw.length)
  const view = new Uint8Array(buffer)
  for (let i = 0; i < raw.length; i += 1) view[i] = raw.charCodeAt(i)
  return buffer
}

function toBase64Url(buffer: ArrayBuffer | null): string {
  if (!buffer) return ''
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (const b of bytes) binary += String.fromCharCode(b)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

/** 通知を許可してもらい、送り先をサーバーに登録する。 */
export async function enablePush(): Promise<void> {
  if (!pushSupported()) throw new Error('この端末では通知を使えません')

  const permission = await Notification.requestPermission()
  if (permission !== 'granted') {
    throw new Error('通知が許可されませんでした。端末の設定から許可してください。')
  }

  const reg = await navigator.serviceWorker.ready
  const { public_key: publicKey } = await api.vapidPublicKey()

  // 古い登録が別の鍵で作られていたら作り直す
  const existing = await reg.pushManager.getSubscription()
  if (existing) await existing.unsubscribe()

  const sub = await reg.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: urlBase64ToBuffer(publicKey),
  })

  await api.addPushSubscription({
    endpoint: sub.endpoint,
    p256dh: toBase64Url(sub.getKey('p256dh')),
    auth: toBase64Url(sub.getKey('auth')),
    user_agent: navigator.userAgent,
  })
}

/** この端末の通知を止める。 */
export async function disablePush(): Promise<void> {
  const reg = await navigator.serviceWorker.getRegistration()
  const sub = await reg?.pushManager.getSubscription()
  if (!sub) return
  await api.deletePushSubscription(sub.endpoint).catch(() => undefined)
  await sub.unsubscribe()
}

/**
 * アプリを開いた時に送り先が生きているか確かめ、サーバーに無ければ登録し直す
 * （spec「通知仕様」：アプリを開いた時に通知先を確認し、無効なら再登録する）。
 * 登録し直した時だけ true を返す。
 */
export async function refreshPushSubscription(): Promise<boolean> {
  if (!pushSupported() || Notification.permission !== 'granted') return false
  const reg = await navigator.serviceWorker.getRegistration()
  const sub = await reg?.pushManager.getSubscription()
  if (!sub) return false
  return api
    .addPushSubscription({
      endpoint: sub.endpoint,
      p256dh: toBase64Url(sub.getKey('p256dh')),
      auth: toBase64Url(sub.getKey('auth')),
      user_agent: navigator.userAgent,
    })
    .then(
      () => true,
      () => false,
    )
}
