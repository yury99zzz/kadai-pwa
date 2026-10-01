// 新しい版を受け取ったら、自動で読み込み直す（spec「画面の更新」）。
//
// Service Worker は新しい版を受け取るとすぐ切り替わる（skipWaiting・clients.claim）が、開いている
// 画面は古いままなので、以前は「2回開き直さないと新しい版にならない」ことがあった。
// 使っている最中（写真を選んでいる時など）に読み込み直すと入力が消えるので、次の時だけ読み込み直す：
//   - 開いた直後（10秒以内）に切り替わった時
//   - アプリを裏に回した時・戻ってきた時
// 戻ってきた時には新しい版がないかも確かめる。

const START = Date.now()
const RELOAD_WINDOW_MS = 10_000

export function setupAutoUpdate(): void {
  if (!('serviceWorker' in navigator)) return
  // 最初のインストール（まだ SW に管理されていない）では読み込み直さない
  const hadController = navigator.serviceWorker.controller !== null
  let pending = false
  let reloading = false

  const reload = () => {
    if (reloading) return
    reloading = true
    window.location.reload()
  }

  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController) return
    if (Date.now() - START < RELOAD_WINDOW_MS || document.visibilityState === 'hidden') reload()
    else pending = true
  })

  // 起動した時にも新しい版を確かめる（見つかれば開いた直後なのでその場で読み込み直す）
  void navigator.serviceWorker.getRegistration().then((r) => r?.update().catch(() => undefined))

  document.addEventListener('visibilitychange', () => {
    if (pending) {
      reload()
      return
    }
    if (document.visibilityState === 'visible') {
      // 戻ってきたら新しい版がないか確かめる（見つかれば controllerchange が来る）
      void navigator.serviceWorker.getRegistration().then((r) => r?.update().catch(() => undefined))
    }
  })
}
