import { Link } from 'react-router-dom'

import type { Assignment, Me } from './api'
import { todayJst } from './calendarDates'
import { beforeDue, nearDay, nextNotices } from './lead'
import { dueParts } from './time'

const when = (at: Date) => ({ day: nearDay(todayJst(at), todayJst()), time: dueParts(at.toISOString()).time })

/** 次に届く締切の通知（3件まで）。設定を変えると、その場で変わる */
export default function NextNotices({ items, me }: { items: Assignment[]; me: Me }) {
  const list = nextNotices(items, me)
  if (!list.length) return null
  return (
    <section className={`card next-notices${me.push_count === 0 ? ' off' : ''}`}>
      <h2 className="card-title">{me.push_count === 0 ? '通知を許可すると、次に届くもの' : '次に届く通知'}</h2>
      {list.map((n) => {
        const { a, hours, at } = n
        const w = when(at)
        return (
          <Link key={`${a.id}-${hours}`} className="notice-row" to={`/a/${encodeURIComponent(a.id)}`}>
            <span className="when">
              <b>{w.time}</b>
              <small>{w.day}</small>
            </span>
            <span className="notice-what">
              <span data-title data-m={`name:${a.id}`}>
                {a.title}
              </span>
              <small>{beforeDue(n)}</small>
            </span>
          </Link>
        )
      })}
    </section>
  )
}
