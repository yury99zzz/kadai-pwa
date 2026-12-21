import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'

import { api, type AssignmentDetail } from './../api'
import { sanitizeHtml } from './../sanitize'
import MySubmissionCard from './MySubmissionCard'
import QuizCard from './QuizCard'
import CanvasOpenButton from '../CanvasOpenButton'
import SubmissionPdfCard from './SubmissionPdfCard'
import { formatFull, remainingText, urgency } from './../time'
import Icon from '../Icon'
import { CardTitle, LoadError, Loading, PageHeader, useBack } from '../ui'

export default function AssignmentDetailPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const back = useBack('/')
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
      <PageHeader
        title="課題の詳細"
        back={{ label: '戻る', onClick: () => (location.state?.quizDirectReturn ? navigate('/', { replace: true }) : back()) }}
      />

      {error && item && <div className="error">{error}</div>}
      {!item ? (
        error ? <LoadError message={error} onRetry={() => void load()} /> : <Loading />
      ) : (
        <>
          <div className={`card ${urgency(item.due_at)}`}>
            <p className="title detail-title">{item.title}</p>
            <div className="meta">
              <span>{item.course_name}</span>
              <span className="badge">{item.type === 'quiz' ? '小テスト' : '課題'}</span>
              {item.done_by_canvas && <span className="badge ok">Canvasで提出済み</span>}
              {item.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
            </div>
            {item.canvas_unsubmitted && (
              <p className="muted">
                提出済みにしていますが、Canvasでは未提出のままです。提出できているか確認してください。
              </p>
            )}
            <p className="detail-due">
              <Icon name="clock" size={16} className="inline-icon" />
              締切：{formatFull(item.due_at)}
              {item.due_at && <> （{remainingText(item.due_at)}）</>}
            </p>
            {item.unlock_at && (
              <p className="muted">
                公開：{formatFull(item.unlock_at)}
              </p>
            )}
          </div>

          <div className="btn-row">
            {/* 主のボタンは1画面に1つ。小テストは「受ける」（小テストの欄）を主にする */}
            <button
              className={item.done || item.type === 'quiz' ? '' : 'primary'}
              disabled={busy}
              onClick={() => void toggle('done')}
            >
              <Icon name="check" />
              {item.done ? '提出済みを外す' : '提出済みにする'}
            </button>
            <button disabled={busy} onClick={() => void toggle('muted')}>
              <Icon name={item.muted ? 'bell' : 'mute'} />
              {item.muted ? 'ミュートを外す' : 'ミュートする'}
            </button>
          </div>

          <QuizCard key={`quiz-${item.id}`} item={item} />

          <MySubmissionCard key={`sub-${item.id}-${item.done}`} item={item} />

          <SubmissionPdfCard key={item.id} item={item} onSubmitted={() => void load()} />

          {item.form_urls.length > 0 && (
            <div className="card">
              <CardTitle icon="link">説明文にあったフォーム</CardTitle>
              <div className="btn-row">
                {item.form_urls.map((url, i) => (
                  <a
                    key={url}
                    className="btn"
                    href={url}
                    target="_blank"
                    rel="noreferrer noopener"
                  >
                    <Icon name="external" />
                    フォームを開く{item.form_urls.length > 1 ? ` (${i + 1})` : ''}
                  </a>
                ))}
              </div>
            </div>
          )}

          {item.html_url && (
            <div className="btn-row">
              <CanvasOpenButton id={item.id} url={item.html_url} label="Canvas で開く" />
            </div>
          )}

          <div className="card">
            <CardTitle icon="materials">説明</CardTitle>
            {item.description ? (
              // Canvas の HTML は sanitizeHtml で script や on* を落としてから出す
              <div
                className="desc"
                dangerouslySetInnerHTML={{ __html: sanitizeHtml(item.description) }}
              />
            ) : (
              <p className="muted">
                説明はありません。
              </p>
            )}
          </div>
        </>
      )}
    </>
  )
}
