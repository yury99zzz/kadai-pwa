/// <reference lib="webworker" />
// プッシュ通知を受け取って表示する Service Worker。
// 画面のキャッシュは vite-plugin-pwa（Workbox）が injectManifest で埋め込む。

import { cleanupOutdatedCaches, precacheAndRoute } from 'workbox-precaching'

declare const self: ServiceWorkerGlobalScope

precacheAndRoute(self.__WB_MANIFEST)
cleanupOutdatedCaches()

// 新しい版をすぐ使う（古い SW が残ると通知の処理も古いままになる）
self.addEventListener('install', () => {
  void self.skipWaiting()
})
self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim())
})

type PushPayload = { title?: string; body?: string; url?: string; tag?: string }

self.addEventListener('push', (event) => {
  let payload: PushPayload = {}
  try {
    payload = event.data ? (event.data.json() as PushPayload) : {}
  } catch {
    payload = { body: event.data?.text() }
  }

  const title = payload.title ?? '課題リマインダー'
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
