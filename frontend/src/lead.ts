import type { Assignment, Me } from './api'
import { WEEKDAY_LABELS, addDays, weekdayOf } from './calendarDates'
const H = 3_600_000

export const plainName = (name: string) => name.replace(/\([1-4]Q\)$/, '')

/** 「今日」「明日」「12/28」 */
export function nearDay(day: string, today: string): string {
  if (day === today) return '今日'
  if (day === addDays(today, 1)) return '明日'
  return `${Number(day.slice(5, 7))}/${Number(day.slice(8))}`
}


/** 週のマスに出す教室。同じ建物の候補は「14号館」「110か111」にまとめ、建物と部屋番号の間で折る */
export function roomLines(rooms: string): string[] {
  const parts = rooms.split(/\s*または\s*/).filter(Boolean)
  const cut = parts.map((r) => /^(.*?号館)\s*(\S+)$/.exec(r))
  if (parts.length > 1 && cut.every((m) => m && m[1] === cut[0]?.[1])) return [cut[0]![1], cut.map((m) => m![2]).join('か')]
  return parts.flatMap((r, i) => {
    const m = cut[i]
    const tail = i < parts.length - 1 ? 'か' : ''
    return m ? [m[1], m[2] + tail] : [r + tail]
  })
}

/** 同じコマの教室を、画面をまたいでつなぐための鍵 */
export function roomKey(name: string, day: string, period: number): string {
  const w = day.length > 1 ? WEEKDAY_LABELS[weekdayOf(day)] : day
  return `r:${plainName(name).replace(/\s/g, '')}:${w}${period}`
}

/** 「新着」を付ける期間 */
export const NEW_MS = 3 * 24 * H

export type NextNotice = { a: Assignment; hours: 24 | 3 | 1; at: Date }

/** 「締切の2時間前」。深夜に待った分は、設定の時間ではなく、実際に届く時刻から数える */
export function beforeDue(n: NextNotice): string {
  const m = Math.round((Date.parse(n.a.due_at!) - n.at.getTime()) / 60_000)
  return `締切の${m >= 60 ? `${Math.floor(m / 60)}時間` : ''}${m % 60 ? `${m % 60}分` : ''}前`
}

const jstHour = (t: number) => new Date(t + 9 * H).getUTCHours()

/** 次に届く締切の通知。決まりは backend/app/jobs/notify.py と同じ：
 *  深夜は終わりの時刻まで待つ。待つと締切に間に合わない分だけ、その時刻に送る */
export function nextNotices(items: Assignment[], me: Me, now = new Date(), limit = 3): NextNotice[] {
  const steps = ([[24, me.notify_24h], [3, me.notify_3h], [1, me.notify_1h]] as [24 | 3 | 1, boolean][]).filter(([, on]) => on)
  const { quiet_start: s, quiet_end: e } = me
  const quiet = (t: number) => {
    const h = jstHour(t)
    return s === e ? false : s < e ? s <= h && h < e : h >= s || h < e
  }
  const out = new Map<string, NextNotice>()
  for (const a of items) {
    if (!a.due_at || a.done || a.muted) continue
    const due = Date.parse(a.due_at)
    for (const [hours] of steps) {
      let t = due - hours * H
      if (quiet(t)) {
        const j = new Date(t + 9 * H)
        let end = Date.UTC(j.getUTCFullYear(), j.getUTCMonth(), j.getUTCDate(), e) - 9 * H
        if (end <= t) end += 24 * H
        if (due > end) t = end
      }
      // 同じ時刻に重なった段階は、締切に近いほうだけが届く
      if (t > now.getTime()) out.set(`${a.id}|${t}`, { a, hours, at: new Date(t) })
    }
  }
  return [...out.values()].sort((x, y) => x.at.getTime() - y.at.getTime()).slice(0, limit)
}
