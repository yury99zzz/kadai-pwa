import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'

import { api, type AssignmentDetail } from './../api'
import { sanitizeHtml } from './../sanitize'
import MySubmissionCard from './MySubmissionCard'
import QuizCard from './QuizCard'
import SubmissionPdfCard from './SubmissionPdfCard'
import { formatFull, remainingText, urgency } from './../time'

export default function AssignmentDetailPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const [item, setItem] = useState<AssignmentDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setError(null)
    try {
      setItem(await api.assignment(id))
    } catch (e) {
      setError(e instanceof Error ? e.message : '読み込めませんでした')
    }
  }, [id])

  useEffect(() => {
    void load()
  }, [load])

  async function toggle(kind: 'done' | 'muted') {
    if (!item) return
    setBusy(true)
    setError(null)
    try {
      if (kind === 'done') await api.setDone(item.id, !item.done)
      else await api.setMuted(item.id, !item.muted)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : '変更できませんでした')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="top">
        <button onClick={() => location.state?.quizDirectReturn ? navigate('/', { replace: true }) : navigate(-1)}>← 戻る</button>
        <h1>課題の詳細</h1>
      </header>

      {error && <div className="error">{error}</div>}
      {!item ? (
        <p className="muted">読み込み中…</p>
      ) : (
        <>
          <div className={`card ${urgency(item.due_at)}`}>
            <p className="title" style={{ fontSize: 18 }}>
              {item.title}
            </p>
            <div className="meta">
              <span>{item.course_name}</span>
              <span>{item.type === 'quiz' ? 'クイズ' : '課題'}</span>
              {item.done_by_canvas && <span className="badge ok">Canvasで提出済み</span>}
              {item.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
            </div>
            {item.canvas_unsubmitted && (
              <p className="muted" style={{ marginBottom: 0 }}>
                提出済みにしていますが、Canvasでは未提出のままです。提出できているか確認してください。
              </p>
            )}
            <p style={{ marginBottom: 0 }}>
              締切：{formatFull(item.due_at)}
              {item.due_at && <> （{remainingText(item.due_at)}）</>}
            </p>
            {item.unlock_at && (
              <p className="muted" style={{ margin: 0 }}>
                公開：{formatFull(item.unlock_at)}
              </p>
            )}
          </div>

          <div className="btn-row">
            <button className={item.done ? '' : 'primary'} disabled={busy} onClick={() => void toggle('done')}>
              {item.done ? '提出済みを外す' : '提出済みにする'}
            </button>
            <button disabled={busy} onClick={() => void toggle('muted')}>
              {item.muted ? 'ミュートを外す' : 'ミュートする'}
            </button>
          </div>

          <QuizCard key={`quiz-${item.id}`} item={item} />

          <MySubmissionCard key={`sub-${item.id}-${item.done}`} item={item} />

          <SubmissionPdfCard key={item.id} item={item} onSubmitted={() => void load()} />

          {item.form_urls.length > 0 && (
            <div className="card">
              <p className="muted" style={{ marginTop: 0 }}>
                説明文にあったフォーム
              </p>
              <div className="btn-row" style={{ margin: 0 }}>
                {item.form_urls.map((url, i) => (
                  <a
                    key={url}
                    className="btn primary"
                    href={url}
                    target="_blank"
                    rel="noreferrer noopener"
                  >
                    フォームを開く{item.form_urls.length > 1 ? ` (${i + 1})` : ''}
                  </a>
                ))}
              </div>
            </div>
          )}

          {item.html_url && (
            <div className="btn-row">
              <a className="btn" href={item.html_url} target="_blank" rel="noreferrer noopener">
                Canvas で開く
              </a>
            </div>
          )}

          <div className="card">
            <p className="muted" style={{ marginTop: 0 }}>
              説明
            </p>
            {item.description ? (
              // Canvas の HTML は sanitizeHtml で script や on* を落としてから出す
              <div
                className="desc"
                dangerouslySetInnerHTML={{ __html: sanitizeHtml(item.description) }}
              />
            ) : (
              <p className="muted" style={{ marginBottom: 0 }}>
                説明はありません。
              </p>
            )}
          </div>
        </>
      )}
    </>
  )
}
