import { Link } from 'react-router-dom'

import type { Assignment, Me } from './api'
import { todayJst } from './calendarDates'
import { beforeDue, nearDay, nextNotices, type Lead } from './lead'
import { dueParts } from './time'

const when = (at: Date) => ({ day: nearDay(todayJst(at), todayJst()), time: dueParts(at.toISOString()).time })

/** メニューの見出し。通知が止まっている時は、それを先に知らせる */
export function noticeLead(items: Assignment[], me: Me): Lead {
  if (me.push_count === 0) return ['通知はオフです。', 'お知らせは届きません。']
  const n = nextNotices(items, me, new Date(), 1)[0]
  if (!n) return ['届く予定の', '通知はありません。']
  const w = when(n.at)
  const due = when(new Date(n.a.due_at!))
  return [`次の通知は${w.day} ${w.time}。`, `締切は${due.day} ${due.time}。`]
}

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
