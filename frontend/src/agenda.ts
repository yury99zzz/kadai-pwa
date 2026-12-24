// 課題の一覧を日ごとにまとめる計算（日付はすべて日本時間）。画面は pages/HomePage.tsx
import type { Assignment, CalendarClass, CalendarDay, CalendarEvent } from './api'
import { WEEKDAY_LABELS, todayJst, weekdayOf } from './calendarDates'
import { minutesOf } from './time'

export type DayGroup = { day: string | null; items: Assignment[] }

/** 締切の日ごとに分ける。並びは受け取った順のまま（締切が近い順、締切なしは最後）。 */
export function groupByDay(items: Assignment[]): DayGroup[] {
  const groups: DayGroup[] = []
  for (const a of items) {
    const day = a.due_at ? todayJst(new Date(a.due_at)) : null
    const last = groups[groups.length - 1]
    if (last && last.day === day) last.items.push(a)
    else groups.push({ day, items: [a] })
  }
  return groups
}

/** 日の見出し。「今日 12/22（火）」と、あさってからは「6日後」を添える。 */
export function dayHeading(day: string | null, today: string): { label: string; after: string } {
  if (day === null) return { label: '締切なし', after: '' }
  const date = `${Number(day.slice(5, 7))}/${Number(day.slice(8))}（${WEEKDAY_LABELS[weekdayOf(day)]}）`
  const diff = Math.round((Date.parse(day) - Date.parse(today)) / 86_400_000)
  if (diff === 0) return { label: `今日 ${date}`, after: '' }
  if (diff === 1) return { label: `明日 ${date}`, after: '' }
  return { label: date, after: diff > 1 ? `${diff}日後` : '' }
}

/** 今日のこれからの授業（休講も、行かなくてよいと分かるように残す）。終わった授業は出さない。 */
export function remainingClasses(day: CalendarDay, nowMinutes: number): CalendarClass[] {
  return day.classes.filter((c) => !c.end || minutesOf(c.end) > nowMinutes)
}

/** 今日の、今か次の授業（休講は除く）。画面で1つだけ塗って目立たせる */
export function nextClass(day: CalendarDay | null | undefined, nowMinutes: number): CalendarClass | undefined {
  if (!day) return undefined
  return remainingClasses(day, nowMinutes)
    .filter((c) => c.status !== 'cancelled' && c.start)
    .sort((a, b) => minutesOf(a.start!) - minutesOf(b.start!))[0]
}

export type TodayRow =
  | { kind: 'class'; at: number; item: CalendarClass }
  | { kind: 'event'; at: number; item: CalendarEvent }
  | { kind: 'task'; at: number; item: Assignment }

const jstMinutes = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit' })

/** 今日の授業・予定・締切を、時刻順の1本の並びにする。時刻のないもの（終日の予定など）は先頭。 */
export function todayRows(day: CalendarDay | null, tasks: Assignment[], nowMinutes: number): TodayRow[] {
  const rows: TodayRow[] = []
  if (day) {
    for (const item of remainingClasses(day, nowMinutes)) {
      rows.push({ kind: 'class', at: item.start ? minutesOf(item.start) : -1, item })
    }
    for (const item of day.items ?? []) {
      if (item.start_time && minutesOf(item.end_time ?? item.start_time) < nowMinutes) continue
      rows.push({ kind: 'event', at: item.start_time ? minutesOf(item.start_time) : -1, item })
    }
  }
  for (const item of tasks) {
    rows.push({ kind: 'task', at: item.due_at ? minutesOf(jstMinutes.format(new Date(item.due_at))) : -1, item })
  }
  return rows.sort((a, b) => a.at - b.at)
}
