import { useCallback, useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'

import { api, type Assignment, type AssignmentDetail } from './../api'
import { readCache, recall } from './../cache'
import { plainName } from '../lead'
import CourseNext from './../CourseNext'
import { sanitizeHtml } from './../sanitize'
import MySubmissionCard from './MySubmissionCard'
import { useQuizDetail } from '../useQuizDetail'
import QuizCard from './QuizCard'
import CanvasOpenButton from '../CanvasOpenButton'
import SubmissionPdfCard, { type SubmitMode } from './SubmissionPdfCard'
import { parseSubmission } from './../submission'
import { formatDue, remainingText, urgency } from './../time'
import { useClock } from '../useClock'
import Icon from '../Icon'
import { LoadError, Loading, PageHeader, useBack } from '../ui'

export default function AssignmentDetailPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  const back = useBack('/')
  const [item, setItem] = useState<AssignmentDetail | null>(null)
  // 一覧で見ていた課題なら、取り終わる前から題名・締切・残り時間を出す
  const seed = item ?? (recall<Assignment[]>('pending') ?? readCache<Assignment[]>('pending'))?.find((a) => a.id === id) ?? null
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
  // 提出したあとは「何を出したか」を説明より先に、まだの時は説明を先に出す
  const { data, reload } = useQuizDetail(item)
  const submission = item && <MySubmissionCard sub={data?.sub} error={data?.error} key={`sub-${item.id}-${item.done}`} item={item} />

  return (
    <>
      <PageHeader
        title={seed ? plainName(seed.course_name) : '課題の詳細'}
        action={item && (
          <details className="more-actions">
            <summary aria-label="その他の操作">•••</summary>
            <button disabled={busy} onClick={e => {
              e.currentTarget.closest('details')?.removeAttribute('open')
              void toggle('muted')
            }}>
              {item.muted ? 'ミュートを外す' : 'ミュートする'}
            </button>
          </details>
        )}
        back={{ label: '戻る', onClick: () => (location.state?.quizDirectReturn ? navigate('/', { replace: true }) : back()) }}
      />

      {error && item && <div className="error">{error}</div>}
      {seed && <DetailHead item={seed} />}
      {!item ? (
        error ? <LoadError message={error} onRetry={() => void load()} /> : <Loading />
      ) : (
        <>
          <QuizCard key={`quiz-${item.id}`} item={item} data={data} reload={reload} />

          <SubmissionPdfCard
            key={item.id}
            item={item}
            mode={mode}
            onRetryMode={checkMode}
            onSubmitted={() => void load()}
          />

          <div className="actions">
            {item.form_urls.map((url, i) => (
              <a key={url} className="btn wide" href={url} target="_blank" rel="noreferrer noopener">
                <Icon name="external" />
                フォームを開く{item.form_urls.length > 1 ? `（${i + 1}）` : ''}
              </a>
            ))}
            {/* 小テストは、上の欄に「Canvasで開く」がある */}
            {item.html_url && !item.quiz_kind && (
              <CanvasOpenButton id={item.id} url={item.html_url} className="btn wide" />
            )}
            <button className={markIsPrimary ? 'primary' : ''} disabled={busy} onClick={() => void toggle('done')}>
              {item.done ? '未提出に戻す' : '提出済みにする'}
            </button>
            <small className="muted">「提出済みにする」は自分の印だけで、Canvasには送りません。</small>
            <Link className="btn wide" to={`/materials#course-${item.course_id}`}>
              <Icon name="folder" />この授業の資料
            </Link>
          </div>

          {item.done && submission}

          <section className="card">
            <h2>説明</h2>
            {item.description ? (
              // Canvas の HTML は sanitizeHtml で script や on* を落としてから出す
              <div className="desc" dangerouslySetInnerHTML={{ __html: sanitizeHtml(item.description) }} />
            ) : (
              <p className="muted">説明はありません。</p>
            )}

          </section>
          {!item.done && submission}
          <CourseNext courseId={item.course_id} name={item.course_name} />
        </>
      )}
    </>
  )
}

// いちばん知りたい「あとどれくらいか」を大きく出し、すぐ下に提出の操作を置く
function DetailHead({ item }: { item: Assignment }) {
  const unlockLater = !!item.unlock_at && new Date(item.unlock_at).getTime() > Date.now()
  // 開いたままでも、色と「締切を過ぎています」がその時に変わるように
  useClock(1000)
  const u = urgency(item.due_at)
  return (
    <div className="detail-head">
      <h2>{item.title}</h2>
      <p className="detail-due">
        {item.due_at && <b data-m={`due:${item.id}`}>{formatDue(item.due_at)} 締切</b>}
        <span data-m={`course:${item.id}`}>{item.course_name}</span>
        {item.type === 'quiz' && <span className="badge">小テスト</span>}
        {item.muted && <span className="badge">ミュート中</span>}
        {item.canvas_unsubmitted && <span className="badge warn">Canvasでは未提出</span>}
      </p>
      {!item.done && item.due_at && u !== 'overdue' ? (
        <p className={`detail-left ${u}`} data-m={`left:${item.id}`}>{remainingText(item.due_at)}</p>
      ) : (
        <p className={`detail-left ${item.done ? 'done' : u}`}>
          {item.done ? (item.done_by_canvas ? 'Canvasで提出済み' : '提出済み') : item.due_at ? '締切を過ぎています' : '締切なし'}
        </p>
      )}
      {item.canvas_unsubmitted && (
        <p className="detail-note">提出済みにしていますが、Canvasでは未提出のままです。提出できているか確認してください。</p>
      )}
      {unlockLater && <p className="detail-note">{formatDue(item.unlock_at)} に公開</p>}
    </div>
  )
}
