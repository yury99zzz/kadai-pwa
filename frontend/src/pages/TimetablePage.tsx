import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type WeekTimetable } from './../api'

const QUARTERS = [1, 2, 3, 4]

export default function TimetablePage() {
  const [week, setWeek] = useState<WeekTimetable | null>(null)
  const [error, setError] = useState<string | null>(null)
  // 未指定なら今のQ（サーバーが決める）
  const [quarter, setQuarter] = useState<number | undefined>(undefined)

  useEffect(() => {
    let alive = true
    api
      .weekTimetable(quarter)
      .then((w) => {
        if (alive) {
          setWeek(w)
          setError(null)
        }
      })
      .catch((e) => alive && setError(e instanceof Error ? e.message : '読み込めませんでした'))
    return () => {
      alive = false
    }
  }, [quarter])

  const selected = week?.quarter ?? quarter
  const empty = week !== null && week.cells.every((day) => day.every((cell) => cell.length === 0))

  return (
    <>
      <header className="top">
        <h1>時間割</h1>
      </header>
      <p className="cal-foot">
        <Link to="/calendar">← カレンダーに戻る</Link>
      </p>

      <div className="seg" role="tablist" aria-label="クォーター">
        {QUARTERS.map((q) => (
          <button
            key={q}
            role="tab"
            aria-selected={selected === q}
            className={selected === q ? 'on' : ''}
            onClick={() => setQuarter(q)}
          >
            {q}Q{week?.current_quarter === q && <span className="seg-now">今</span>}
          </button>
        ))}
      </div>

      {error && <div className="error">{error}</div>}

      {week === null ? (
        !error && <p className="muted">読み込み中…</p>
      ) : (
        <>
          {week.year && (
            <p className="muted">
              {week.year}年度 {week.quarter}Q（選んだコースだけを表示しています）
            </p>
          )}
          {empty && week.unscheduled.length === 0 && (
            <div className="card">
              このクォーターに表示できる授業がありません。「コース」で受講するコースを選ぶと、ここに並びます。
            </div>
          )}
          <div className="week" role="table" aria-label="週の時間割">
            <div className="week-head" role="row">
              <span />
              {week.weekdays.map((d) => (
                <span key={d} role="columnheader">
                  {d}
                </span>
              ))}
            </div>
            {week.periods.map((p, pi) => (
              <div className="week-row" role="row" key={p.no}>
                <span className="week-time" role="rowheader">
                  <b>{p.no}</b>
                  <small>{p.start}</small>
                  <small>{p.end}</small>
                </span>
                {week.weekdays.map((d, di) => (
                  <div className="week-cell" role="cell" key={d}>
                    {week.cells[di][pi].map((c) => (
                      <Link
                        className={`${c.certain ? 'class' : 'class maybe'}${c.room_changed ? ' changed' : ''}`}
                        key={c.course_id}
                        to={c.code && c.year ? `/syllabus/${c.year}/${c.code}` : '/syllabus'}
                        aria-label={`${c.name}のシラバス`}
                      >
                        <span className="class-name">{c.name.replace(/\([1-4]Q\)$/, '')}</span>
                        <span className="class-room">
                          {c.room_changed && <span className="class-badge">変更</span>}
                          {c.rooms}
                        </span>
                        {c.notes.map((n) => (
                          <span className="class-note" key={n}>
                            {n}
                          </span>
                        ))}
                      </Link>
                    ))}
                  </div>
                ))}
              </div>
            ))}
          </div>

          {week.unscheduled.length > 0 && (
            <>
              <p className="section-label">曜日・時限が決まっていない授業（集中講義など）</p>
              <div className="card">
                {week.unscheduled.map((u) => (
                  <div className="row" key={u.course_id}>
                    <span>
                      {u.name}
                      <span className="muted">
                        {' '}
                        （{u.period_text}・{u.rooms}）
                      </span>
                    </span>
                  </div>
                ))}
              </div>
            </>
          )}

          {week.missing_count > 0 && (
            <p className="muted">
              時間割表に見つからないコースが{week.missing_count}件あります（学部の時間割にない科目か、準備中です）。
            </p>
          )}
          <p className="muted">
            授業時間は 1限 9:00〜10:40 / 2限 10:55〜12:35 / 3限 13:25〜15:05 / 4限 15:20〜17:00 / 5限
            17:15〜18:55 / 6限 19:05〜20:45。点線の枠は、教室が班などで分かれる科目（候補を表示）です。
            「変更」の印は、大学のポータルの教室変更で次の授業の教室が変わっているものです。
          </p>
        </>
      )}
    </>
  )
}
