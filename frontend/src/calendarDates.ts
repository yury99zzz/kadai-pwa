// カレンダーの日付の計算。日付はすべて日本時間の "YYYY-MM-DD" の文字列で扱う。
// 計算は UTC の Date で行い、端末のタイムゾーンの影響を受けないようにする。

export const WEEKDAY_LABELS = ['月', '火', '水', '木', '金', '土', '日']

function parse(d: string): Date {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, day))
}

function fmt(d: Date): string {
  return d.toISOString().slice(0, 10)
}

export function addDays(d: string, n: number): string {
  const x = parse(d)
  x.setUTCDate(x.getUTCDate() + n)
  return fmt(x)
}

/** 月曜を 0 とした曜日 */
export function weekdayOf(d: string): number {
  return (parse(d).getUTCDay() + 6) % 7
}

/** その日を含む週の月曜 */
export function mondayOf(d: string): string {
  return addDays(d, -weekdayOf(d))
}

export function monthStart(d: string): string {
  return d.slice(0, 8) + '01'
}

export function addMonths(d: string, n: number): string {
  const x = parse(monthStart(d))
  x.setUTCMonth(x.getUTCMonth() + n)
  return fmt(x)
}

/** 月表示のマスの範囲（月曜始まり。前後の月の日も含めて週単位） */
export function monthGrid(d: string): { start: string; end: string } {
  const first = monthStart(d)
  const last = addDays(addMonths(first, 1), -1)
  return { start: mondayOf(first), end: addDays(mondayOf(last), 6) }
}

export function todayJst(now: Date = new Date()): string {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Tokyo' }).format(now)
}

export function isDate(s: string | null): s is string {
  return !!s && /^\d{4}-\d{2}-\d{2}$/.test(s) && !Number.isNaN(parse(s).getTime())
}

/** "2026-12-11" → "12月11日（金）" */
export function dayTitle(d: string): string {
  const [, m, day] = d.split('-').map(Number)
  return `${m}月${day}日（${WEEKDAY_LABELS[weekdayOf(d)]}）`
}

/** 締切の時刻（日本時間の HH:MM） */
export function timeJst(iso: string): string {
  return new Intl.DateTimeFormat('ja-JP', { timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit' }).format(
    new Date(iso),
  )
}

// 日大理工の1〜6限の始まり。7限以降や決まった時限のない補講には時刻を付けない
const PERIOD_STARTS = ['9:00', '10:55', '13:25', '15:20', '17:15', '19:05']

/** 週の時間割に出す曜日の列（0＝月）。土日は授業がある時だけ */
export function weekColumns(classCounts: number[]): number[] {
  return [0, 1, 2, 3, 4, 5, 6].filter((i) => i < 5 || (classCounts[i] ?? 0) > 0)
}

/** 週の時間割に出す時限。4限までは必ず、その先は授業がある所までだけ。時限のない補講（0）は最後の行に */
export function weekPeriods(used: number[]): { no: number; start: string }[] {
  const last = Math.max(4, ...used)
  const rows = Array.from({ length: last }, (_, i) => ({ no: i + 1, start: PERIOD_STARTS[i] ?? '' }))
  return used.includes(0) ? [...rows, { no: 0, start: '' }] : rows
}
