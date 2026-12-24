// 画面の上に出す一文（いま一番知りたいこと）と、次に届く通知の計算。日付はすべて日本時間
import type { Assignment, CalendarDay, LatestMaterial, Me } from './api'
import { WEEKDAY_LABELS, addDays, todayJst, weekdayOf } from './calendarDates'
import { dueParts, remainingText } from './time'

export type Lead = [string, string]
const H = 3_600_000

export const plainName = (name: string) => name.replace(/\([1-4]Q\)$/, '')

/** 「今日」「明日」「12/28」 */
export function nearDay(day: string, today: string): string {
  if (day === today) return '今日'
  if (day === addDays(today, 1)) return '明日'
  return `${Number(day.slice(5, 7))}/${Number(day.slice(8))}`
}

/** 課題の一覧の見出し */
export function homeLead(tab: 'pending' | 'done' | 'muted', items: Assignment[], now = new Date()): Lead {
  if (tab === 'done') return items.length ? [`提出済みは${items.length}件。`, ''] : ['提出済みは、まだありません。', '']
  if (tab === 'muted') return items.length ? [`${items.length}件、ミュート中。`, '通知は届きません。'] : ['ミュート中の課題はありません。', '']
  const today = todayJst(now)
  const ahead = items.filter((a) => a.due_at && Date.parse(a.due_at) > now.getTime())
  const n = ahead.filter((a) => todayJst(new Date(a.due_at!)) === today).length
  const next = ahead.reduce<Assignment | null>((m, a) => (!m || a.due_at! < m.due_at! ? a : m), null)
  if (!next) {
    const late = items.filter((a) => a.due_at && !a.is_past && Date.parse(a.due_at) <= now.getTime()).length
    return ['次の締切はありません。', late ? `過ぎた未提出が${late}件。` : '']
  }
  if (n) return [`今日の締切は${n}つ。`, `次まで${remainingText(next.due_at, now).slice(2)}。`]
  return ['今日の締切はなし。', `次は${nearDay(todayJst(new Date(next.due_at!)), today)} ${dueParts(next.due_at!).time}。`]
}

/** カレンダーの見出し。休講・補講・教室変更があれば、それを先に知らせる */
export function calendarLead(view: 'day' | 'week' | 'month', days: CalendarDay[], today: string): Lead {
  if (!days.length) return ['カレンダー', '']
  const has = days.some((d) => d.date === today)
  const name =
    view === 'month' ? `${Number(days[0].date.slice(5, 7))}月` : view === 'week' ? (has ? '今週' : 'この週') : has ? '今日' : nearDay(days[0].date, today)
  const due = days.reduce((n, d) => n + d.deadlines.filter((a) => !a.done).length, 0)
  const classes = days.flatMap((d) => d.classes)
  const count = (label: string, n: number): [string, number][] => (n ? [[label, n]] : [])
  const news = [
    ...count('休講', classes.filter((c) => c.status === 'cancelled').length),
    ...count('補講', classes.filter((c) => c.status === 'makeup').length),
    ...count('教室変更', classes.filter((c) => c.status === 'normal' && c.room_changed).length),
  ]
  const items = days.reduce((n, d) => n + (d.items?.length ?? 0), 0)
  return [
    due ? `${name}の締切は${due}つ。` : `${name}の締切はなし。`,
    // 見出しが長くならないように、1種類なら文で、2種類なら数だけ、3種類ならまとめて（内訳は下の一覧にある）
    news.length === 1
      ? `${news[0][0]}が${news[0][1]}つ。`
      : news.length === 2
        ? `${news.map((x) => x.join('')).join('、')}。`
        : news.length
          ? `授業の変更が${news.reduce((n, x) => n + x[1], 0)}つ。`
          : items ? `予定が${items}つ。` : classes.length ? `授業は${classes.length}コマ。` : '授業も予定もありません。',
  ]
}

/** クォーターごとの時間割の見出し。読み込む前は1行目だけ出し、2行分の高さは変えない */
export function quarterLead(quarter: number | null, count: number | null): Lead {
  return [`${quarter ? `${quarter}Q` : 'クォーター'}の時間割。`, count === null ? '' : count ? `授業は${count}コマ。` : '授業はありません。']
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

/** 授業の見出し。授業ごとの最新の資料だけを見るので、資料の数ではなく授業の数で言う */
export function materialsLead(latest: LatestMaterial[], now = new Date()): Lead {
  const n = latest.filter((x) => now.getTime() - Date.parse(x.backed_up_at) < NEW_MS).length
  return n ? ['新しい資料があります。', `${n}つの授業に出ています。`] : ['新しい資料はありません。', '']
}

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
