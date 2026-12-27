/// <reference lib="webworker" />
// プッシュ通知を受け取って表示する Service Worker。
// 画面のキャッシュは vite-plugin-pwa（Workbox）が injectManifest で埋め込む。

import { cleanupOutdatedCaches, createHandlerBoundToURL, precacheAndRoute } from 'workbox-precaching'

declare const self: ServiceWorkerGlobalScope

precacheAndRoute(self.__WB_MANIFEST)
cleanupOutdatedCaches()

// どの画面の URL で開いても（通知から /a/… を開く・/calendar を開き直すなど）、保存してある画面を返す。
// これがないと、圏外では「/」以外がブラウザのエラーになる。サーバーが返すもの・席決めは対象にしない
const appShell = createHandlerBoundToURL('/index.html')
const NOT_APP = /^\/(api|healthz|bark|seat|assets)(\/|$)|\.[a-z0-9]+$/i
self.addEventListener('fetch', (event) => {
  if (event.request.mode !== 'navigate') return
  const url = new URL(event.request.url)
  if (url.origin !== self.location.origin || url.pathname === '/' || NOT_APP.test(url.pathname)) return
  event.respondWith(appShell({ event, request: event.request, url }))
})

// 新しい版をすぐ使う（古い SW が残ると通知の処理も古いままになる）
self.addEventListener('install', () => {
  void self.skipWaiting()
})
self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim())
})

type PushPayload = { title?: string; body?: string; url?: string; tag?: string; due_at?: string }

// 端末がつながらず遅れて届いた時に、「あと24時間で締切」のまま出さない
function reminderTitle(payload: PushPayload): string {
  const title = payload.title ?? '課題リマインダー'
  // サーバーが遅れて送る時は「あと30分」「あと2時間30分」の形にもなる
  const m = /^あと(?:(\d+)時間)?(?:(\d+)分)?で締切$/.exec(title)
  const due = payload.due_at ? Date.parse(payload.due_at) : NaN
  if (!m || Number.isNaN(due)) return title
  const minutes = Math.floor((due - Date.now()) / 60_000)
  if (minutes <= 0) return '締切を過ぎました'
  if (minutes < 60) return `あと${minutes}分で締切`
  const hours = Math.ceil(minutes / 60)
  const written = Number(m[1] ?? 0) * 60 + Number(m[2] ?? 0)
  return hours * 60 < written ? `あと${hours}時間で締切` : title
}

self.addEventListener('push', (event) => {
  let payload: PushPayload = {}
  try {
    payload = event.data ? (event.data.json() as PushPayload) : {}
  } catch {
    payload = { body: event.data?.text() }
  }

  const title = reminderTitle(payload)
  event.waitUntil(
    self.registration.showNotification(title, {
      body: payload.body ?? '',
      icon: '/pwa-192x192.png',
      badge: '/pwa-192x192.png',
      // 同じ種類の通知は重ならないようにまとめる（新しいものが前のものを置き換える）。
      // 種類はサーバーが決める：採点・予約提出の結果などが、後から来た締切のリマインドで消えないように
      tag: payload.tag ?? 'kadai',
      renotify: true,
      data: { url: payload.url ?? '/' },
    } as NotificationOptions),
  )
})

// 通知をタップしたら、開いているタブがあればそれを使う（iPhone はボタンを付けられないので
// 提出済みの操作はこの画面で行う）
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = (event.notification.data as { url?: string } | undefined)?.url ?? '/'

  event.waitUntil(
    (async () => {
      const clientList = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      for (const client of clientList) {
        if ('focus' in client) {
          await client.focus()
          if ('navigate' in client) await client.navigate(url)
          return
        }
      }
      await self.clients.openWindow(url)
    })(),
  )
})
