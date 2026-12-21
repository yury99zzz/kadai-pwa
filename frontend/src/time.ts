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

const partsFormat = new Intl.DateTimeFormat('ja-JP', {
  timeZone: JST,
  month: 'numeric',
  day: 'numeric',
  weekday: 'short',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

/** 一覧の左の「時刻の柱」用に、締切を「12/14」「月」「23:59」に分ける（日本時間）。 */
export function dueParts(iso: string): { date: string; weekday: string; time: string } {
  const p: Record<string, string> = {}
  for (const x of partsFormat.formatToParts(new Date(iso))) p[x.type] = x.value
  return { date: `${p.month}/${p.day}`, weekday: p.weekday, time: `${p.hour}:${p.minute}` }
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

/** 今日の授業の「10:40」のような時刻を、日本時間の今と比べるための分にする。 */
export function minutesOf(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number)
  return h * 60 + m
}

export function nowMinutesJst(now: Date = new Date()): number {
  const p: Record<string, string> = {}
  for (const x of partsFormat.formatToParts(now)) p[x.type] = x.value
  return Number(p.hour) * 60 + Number(p.minute)
}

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

/** 期限までの残り日数の表示（「あと12日」「あと5時間」「期限切れ」）。 */
export function daysLeftText(iso: string, now: Date = new Date()): string {
  const ms = new Date(iso).getTime() - now.getTime()
  if (ms <= 0) return '期限切れ'
  const days = Math.floor(ms / 86_400_000)
  if (days >= 1) return `あと${days}日`
  return `あと${Math.max(1, Math.floor(ms / 3_600_000))}時間`
}
