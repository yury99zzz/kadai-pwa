import type { AssignmentDetail, MySubmission } from '../api'
import { formatFull } from './../time'

// 課題の詳細の「Canvasでの提出」。出したファイルの名前・提出時刻・採点結果・先生のコメントを
// Canvas から本人の分だけ読んで出す（Canvas と連携している人と運用者だけ）。
// ファイル名の間違い（学生番号など）に、提出した本人がすぐ気づけるように。
export default function MySubmissionCard({ item, sub, error }: {
  item: AssignmentDetail; sub?: MySubmission | null; error?: string | null
}) {
  if (item.type !== 'assignment' && item.type !== 'quiz') return null
  if (error) {
    return <p className="muted">Canvasでの提出を読み込めませんでした：{error}</p>
  }
  if (!sub || !sub.available) return null

  return (
    <section id="my-submission" className="card submission">
      <h2>Canvasでの提出</h2>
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
        <p className="muted">まだ提出はありません。</p>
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
