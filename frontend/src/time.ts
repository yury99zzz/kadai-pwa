// 画面の表示はすべて日本時間（サーバーは UTC で返す）。

const JST = 'Asia/Tokyo'

const dateTimeFormat = new Intl.DateTimeFormat('ja-JP', {
  timeZone: JST,
  month: 'numeric',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  weekday: 'short',
})

const fullFormat = new Intl.DateTimeFormat('ja-JP', {
  timeZone: JST,
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  weekday: 'short',
})

export function formatDue(iso: string | null): string {
  if (!iso) return '締切なし'
  return dateTimeFormat.format(new Date(iso))
}

export function formatFull(iso: string | null): string {
  if (!iso) return '—'
  return fullFormat.format(new Date(iso))
}

/** 残り時間を「あと3時間20分」のような文にする。過ぎていれば「締切を過ぎています」。 */
export function remainingText(iso: string | null, now: Date = new Date()): string {
  if (!iso) return ''
  const diffMs = new Date(iso).getTime() - now.getTime()
  if (diffMs <= 0) return '締切を過ぎています'

  const minutes = Math.floor(diffMs / 60000)
  const days = Math.floor(minutes / (60 * 24))
  const hours = Math.floor((minutes % (60 * 24)) / 60)
  const mins = minutes % 60
  if (days > 0) return `あと${days}日${hours}時間`
  if (hours > 0) return `あと${hours}時間${mins}分`
  return `あと${mins}分`
}

export type Urgency = 'overdue' | 'soon' | 'near' | 'normal' | 'none'

/** 残り時間で色分けする。24時間以内＝赤、3日以内＝黄（spec「機能要件」）。 */
export function urgency(iso: string | null, now: Date = new Date()): Urgency {
  if (!iso) return 'none'
  const diffMs = new Date(iso).getTime() - now.getTime()
  if (diffMs <= 0) return 'overdue'
  const hours = diffMs / 3600000
  if (hours <= 24) return 'soon'
  if (hours <= 72) return 'near'
  return 'normal'
}
