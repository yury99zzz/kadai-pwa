import { useEffect, useState } from 'react'

import { api, type AssignmentDetail, type MySubmission } from './../api'
import { formatFull } from './../time'

// 課題の詳細の「Canvasでの提出」。出したファイルの名前・提出時刻・採点結果・先生のコメントを
// Canvas から本人の分だけ読んで出す（Canvas と連携している人と運用者だけ）。
// ファイル名の間違い（学生番号など）に、提出した本人がすぐ気づけるように。
export default function MySubmissionCard({ item }: { item: AssignmentDetail }) {
  const [sub, setSub] = useState<MySubmission | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (item.type !== 'assignment' && item.type !== 'quiz') return
    api
      .mySubmission(item.id)
      .then(setSub)
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }, [item.id, item.type])

  if (item.type !== 'assignment' && item.type !== 'quiz') return null
  if (error) {
    return <p className="muted">Canvasでの提出を読み込めませんでした：{error}</p>
  }
  if (sub === null || !sub.available) return null

  return (
    <section id="my-submission" className="submission">
      <h2 className="section">Canvasでの提出</h2>
      {sub.submitted_at ? (
        <>
          <p>
            {formatFull(sub.submitted_at)}
            {sub.attempt && sub.attempt > 1 ? `（${sub.attempt}回目の提出）` : ''}
          </p>
          {sub.files.length > 0 ? (
            <ul>
              {sub.files.map((f, i) => (
                <li key={`${f.name}-${i}`}>{f.name}</li>
              ))}
            </ul>
          ) : (
            <p className="muted">ファイルなし</p>
          )}
        </>
      ) : (
        <p>まだ提出していません。</p>
      )}
      {sub.grade !== null && (
        <p>
          採点：<strong>{sub.grade}</strong>
          {sub.score !== null && String(sub.score) !== sub.grade ? `（${sub.score}点）` : ''}
        </p>
      )}
      {sub.comments.length > 0 && (
        <>
          <p className="section-label">コメント</p>
          {sub.comments.map((c, i) => (
            <p key={i}>
              <span className="muted">
                {c.author}
                {c.created_at ? `（${formatFull(c.created_at)}）` : ''}：
              </span>
              {c.comment}
            </p>
          ))}
        </>
      )}
    </section>
  )
}
