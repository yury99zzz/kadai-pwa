import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type WeekTimetable } from './../api'
import { roomLines } from '../lead'
import { useMark } from '../motion'
import { Empty, LoadError, Loading } from '../ui'

const QUARTERS = [1, 2, 3, 4]

// カレンダーの週表示の中の「クォーターごとの時間割」（休講などを入れない、ふだんの時間割）
export default function QuarterTimetable({
  quarter,
  onQuarter,
  onClose,
  onWeek,
}: {
  // 未指定なら今のQ（サーバーが決める）
  quarter: number | undefined
  onQuarter: (q: number) => void
  onClose: () => void
  // 見出しの文を作るために、出しているQとコマ数を渡す
  onWeek: (w: { quarter: number | null; count: number }) => void
}) {
  const [week, setWeek] = useState<WeekTimetable | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    api
      .weekTimetable(quarter)
      .then((w) => {
        if (alive) {
          setWeek(w)
          onWeek({ quarter: w.quarter, count: w.cells.flat(2).length })
          setError(null)
        }
      })
      .catch((e) => alive && setError(e instanceof Error ? e.message : '読み込めませんでした'))
    return () => {
      alive = false
    }
  }, [quarter, attempt, onWeek])

  const selected = week?.quarter ?? quarter
  const mark = useRef<HTMLElement>(null)
  useMark(mark, '[aria-selected=true]', String(selected))
  const empty = week !== null && week.cells.every((day) => day.every((cell) => cell.length === 0))

  return (
    <>
      <div className="quarter-head">
        <b>クォーターごとの時間割</b>
        <button className="small" onClick={onClose}>
          日付の週に戻る
        </button>
      </div>
      <div className="seg" role="tablist" aria-label="クォーター">
        {QUARTERS.map((q) => (
          <button
            key={q}
            role="tab"
            aria-selected={selected === q}
            className={selected === q ? 'on' : ''}
            onClick={() => onQuarter(q)}
          >
            {q}Q{week?.current_quarter === q && <span className="seg-now">今</span>}
          </button>
        ))}
        <i className="tab-mark" ref={mark} />
      </div>

      {error ? (
        <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />
      ) : week === null ? (
        <Loading />
      ) : (
        <>
          {week.year && (
            <p className="muted">
              {week.year}年度 {week.quarter}Q（選んだコースだけを表示しています）
            </p>
          )}
          {empty && week.unscheduled.length === 0 && (
            <Empty icon="calendar" action={<Link to="/courses">受講するコースを選ぶ</Link>}>
              このクォーターに表示できる授業がありません。受講するコースを選ぶと、ここに並びます。
            </Empty>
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
                          {roomLines(c.rooms).map((r) => (
                            <span key={r}>{r}</span>
                          ))}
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
              <h2 className="section">曜日・時限が決まっていない授業（集中講義など）</h2>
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
