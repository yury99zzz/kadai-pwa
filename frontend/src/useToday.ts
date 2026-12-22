import { useEffect, useState } from 'react'

import { api, type CalendarDay } from './api'
import { readCache, writeCache } from './cache'
import { todayJst } from './calendarDates'

/** 今日の授業と予定。前回の分を先に返し、取れたら置き換える。1分ごとに描き直す（終わった授業を消す）。 */
export function useToday(): CalendarDay | null {
  const today = todayJst()
  const [day, setDay] = useState<CalendarDay | null>(() => readCache<CalendarDay>('today'))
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

  // 日付が変わったあとに、きのうの授業を今日として出さない
  return day?.date === today ? day : null
}
