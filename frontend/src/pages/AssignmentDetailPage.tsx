import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'

import { api, type AssignmentDetail } from './../api'
import { sanitizeHtml } from './../sanitize'
import MySubmissionCard from './MySubmissionCard'
import QuizCard from './QuizCard'
import CanvasOpenButton from '../CanvasOpenButton'
import SubmissionPdfCard, { type SubmitMode } from './SubmissionPdfCard'
import { parseSubmission } from './../submission'
import { formatDue, remainingText, urgency } from './../time'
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

  // アプリから直接提出できるか（DB を見るだけ）。確かめられない時に黙って「共有」に切り替えると、
  // 提出のつもりで共有メニュー（印刷など）が開いてしまうので、分けて扱う
  const [mode, setMode] = useState<SubmitMode>('checking')
  const checkMode = useCallback(() => {
    setMode('checking')
    api
      .canvasLink()
      .then((l) => setMode((l.linked && l.status === 'ok') || l.admin_token ? 'direct' : 'share'))
      .catch(() => setMode('error'))
  }, [])
  useEffect(checkMode, [checkMode])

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

  // 主のボタンは1画面に1つ。小テストは「受ける」、アプリから出せる課題は「提出する」を主にし、
  // どちらもない時だけ、手で付ける「提出済みにする」を主にする
  const canSubmitHere =
    !!item &&
    mode === 'direct' &&
    (item.accepts_upload === true || parseSubmission(item.course_name, item.title, item.type) !== null)
  const markIsPrimary = !!item && !item.done && item.type !== 'quiz' && mode !== 'checking' && !canSubmitHere
  const unlockLater = !!item?.unlock_at && new Date(item.unlock_at).getTime() > Date.now()

  return (
    <>
      <PageHeader
        title={item?.title ?? '課題の詳細'}
        back={{ label: '戻る', onClick: () => (location.state?.quizDirectReturn ? navigate('/', { replace: true }) : back()) }}
      />

      {error && item && <div className="error">{error}</div>}
      {!item ? (
        error ? <LoadError message={error} onRetry={() => void load()} /> : <Loading />
      ) : (
        <>
          <div className={`card detail-head ${item.done ? '' : urgency(item.due_at)}`}>
            <p className="detail-due">
              <b>{item.due_at ? `${formatDue(item.due_at)} 締切` : '締切なし'}</b>
              {item.done ? (
                <span className="badge ok">{item.done_by_canvas ? 'Canvasで提出済み' : '提出済み'}</span>
              ) : (
                item.due_at && <span className={`due ${urgency(item.due_at)}`}>{remainingText(item.due_at)}</span>
              )}
            </p>
            <div className="meta">
              <span>{item.course_name}</span>
              {item.type === 'quiz' && <span className="badge">小テスト</span>}
              {item.muted && <span className="badge">ミュート中</span>}
              {item.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
            </div>
            {item.canvas_unsubmitted && (
              <p className="muted">
                提出済みにしていますが、Canvasでは未提出のままです。提出できているか確認してください。
              </p>
            )}
            {unlockLater && <p className="muted">{formatDue(item.unlock_at)} に公開</p>}
          </div>

          <QuizCard key={`quiz-${item.id}`} item={item} />

          <SubmissionPdfCard
            key={item.id}
            item={item}
            mode={mode}
            onRetryMode={checkMode}
            onSubmitted={() => void load()}
          />

          <MySubmissionCard key={`sub-${item.id}-${item.done}`} item={item} />

          {item.form_urls.length > 0 && (
            <div className="card">
              <CardTitle icon="link">説明文にあったフォーム</CardTitle>
              <div className="btn-row">
                {item.form_urls.map((url, i) => (
                  <a key={url} className="btn" href={url} target="_blank" rel="noreferrer noopener">
                    <Icon name="external" />
                    フォームを開く{item.form_urls.length > 1 ? ` (${i + 1})` : ''}
                  </a>
                ))}
              </div>
            </div>
          )}

          <div className="btn-row">
            <button className={markIsPrimary ? 'primary' : ''} disabled={busy} onClick={() => void toggle('done')}>
              <Icon name={item.done ? 'refresh' : 'check'} />
              {item.done ? '未提出に戻す' : '提出済みにする'}
            </button>
            <button disabled={busy} onClick={() => void toggle('muted')}>
              <Icon name={item.muted ? 'bell' : 'mute'} />
              {item.muted ? 'ミュートを外す' : 'ミュートする'}
            </button>
            {/* 小テストは、上の欄に「Canvasで開く」がある */}
            {item.html_url && !item.quiz_kind && (
              <CanvasOpenButton id={item.id} url={item.html_url} label="Canvas で開く" />
            )}
          </div>

          <div className="card">
            <CardTitle icon="materials">説明</CardTitle>
            {item.description ? (
              // Canvas の HTML は sanitizeHtml で script や on* を落としてから出す
              <div className="desc" dangerouslySetInnerHTML={{ __html: sanitizeHtml(item.description) }} />
            ) : (
              <p className="muted">説明はありません。</p>
            )}
          </div>
        </>
      )}
    </>
  )
}
