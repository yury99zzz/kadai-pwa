import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type CalendarClass, type CalendarDay } from '../api'
import { readCache, writeCache } from '../cache'
import { WEEKDAY_LABELS, todayJst, weekdayOf } from '../calendarDates'
import Icon from '../Icon'
import { minutesOf, nowMinutesJst } from '../time'

/** 今日のこれからの授業（休講も、行かなくてよいと分かるように残す）。終わった授業は出さない。 */
export function remainingClasses(day: CalendarDay, nowMinutes: number): CalendarClass[] {
  return day.classes.filter((c) => !c.end || minutesOf(c.end) > nowMinutes)
}

// 課題の一覧の上の「今日」。これからの授業の時刻・教室・休講と、今日の予定を1行ずつ出す。
// 授業も予定もない日は出さない（課題の一覧を下に押しやらない）
export default function TodayCard() {
  const today = todayJst()
  const [day, setDay] = useState<CalendarDay | null>(() => {
    const cached = readCache<CalendarDay>('today')
    return cached?.date === today ? cached : null
  })
  const [, tick] = useState(0)

  useEffect(() => {
    let alive = true
    const load = () => {
      api
        .calendar(today, today)
        .then(([d]) => {
          if (!alive || !d) return
          setDay(d)
          writeCache('today', d)
        })
        .catch(() => undefined) // 取れない時は前回の分（なければ出さない）。詳しくはカレンダーで見られる
    }
    load()
    // 開いたままでも、終わった授業を消す。戻ってきた時は取り直す
    const timer = window.setInterval(() => tick((n) => n + 1), 60_000)
    const onVisible = () => {
      if (document.visibilityState === 'visible') load()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [today])

  if (!day) return null
  const now = nowMinutesJst()
  const classes = remainingClasses(day, now)
  const items = (day.items ?? []).filter((e) => !e.start_time || minutesOf(e.end_time ?? e.start_time) >= now)
  if (day.classes.length === 0 && items.length === 0) return null

  return (
    <Link to={`/calendar?view=month&d=${today}`} className="card today-card" aria-label="今日の授業と予定">
      <span className="today-head">
        <b>
          今日 {Number(today.slice(5, 7))}/{Number(today.slice(8))}（{WEEKDAY_LABELS[weekdayOf(today)]}）
        </b>
        <Icon name="chevronRight" className="chev" />
      </span>
      {classes.map((c) => (
        <span className={`today-row ${c.status}`} key={`${c.period_no}-${c.course_id}-${c.status}`}>
          <span className="today-time">{c.start}</span>
          <span className="today-name">{c.name.replace(/\([1-4]Q\)$/, '')}</span>
          <span className="today-room">
            {c.status === 'cancelled' ? (
              <span className="cal-tag cancel">休講</span>
            ) : (
              <>
                {c.status === 'makeup' && <span className="cal-tag makeup">補講</span>}
                {c.room_changed && <span className="cal-tag change">変更</span>}
                {c.rooms}
              </>
            )}
          </span>
        </span>
      ))}
      {day.classes.length > 0 && classes.length === 0 && <span className="muted today-done">今日の授業は終わりました。</span>}
      {items.map((e) => (
        <span className="today-row" key={`e${e.id}`}>
          <span className="today-time">{e.start_time ?? '終日'}</span>
          <span className="today-name">{e.title}</span>
          <span className="today-room">{e.place}</span>
        </span>
      ))}
    </Link>
  )
}
