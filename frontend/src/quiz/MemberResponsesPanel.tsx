import { useEffect, useState, type ReactNode } from 'react'
import { api, ApiError } from '../api'
import { correctMark, hintsFor, longNote, questionTitle, scoreMismatchNote, scoreText, type ResponseChoice, type ResponseDetail, type ResponseQuestion, type ResponseSummary } from './memberResponses'
import { CardTitle } from '../ui'
import { plainText } from './html'

export const RESPONSES_REFRESH_MS = 60_000

export type ResponseState = { summary: ResponseSummary | null; error: string }

// 「みんなの回答」の集計を読み込み、画面を開いている間は1分ごとに取り直す（監視の間隔と同じ。DBを読むだけ）。
// 無効（404）・取得失敗の時は summary が null のまま
export function useResponseSummary(assignmentId: string): { summary: ResponseSummary | null; error: string } {
  const [summary, setSummary] = useState<ResponseSummary | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const load = () => {
      api.quizResponses(assignmentId).then((s) => { if (alive) { setSummary(s); setError('') } }).catch((e) => {
        if (!alive || (e instanceof ApiError && e.status === 404)) return
        // 403 は、Canvas と連携していない（受講を確かめられない）人。理由をそのまま出す
        setError(e instanceof ApiError && e.status === 403 ? e.message : 'みんなの回答を読み込めませんでした。')
      }).finally(() => {
        // 画面が裏にある間は取り直さない（開き直したときに、次の周期で追いつく）
        if (alive) timer = setTimeout(load, RESPONSES_REFRESH_MS)
      })
    }
    load()
    return () => { alive = false; clearTimeout(timer) }
  }, [assignmentId])
  return { summary, error }
}

// 各設問の下に出す、正解（分かっていれば）または多数派。
// shown＝すぐ上に「正解が確認できた回答」として出した文。同じ正解なら繰り返さない（違う時は両方出す）
export function QuestionHint({ summary, questionId, questionKey, shown = [] }: { summary: ResponseSummary | null; questionId: string; questionKey?: string | null; shown?: string[] }): ReactNode {
  const lines = hintsFor(summary, questionId, questionKey).filter((h) => !(h.kind === 'correct' && shown.includes(h.text)))
  if (!lines.length) return null
  return <div className={`quiz-known${lines.every((h) => h.kind === 'correct') ? '' : ' unsure'}`} data-testid="question-hint">
    {lines.map((h) => <p key={h.label}>
      <strong>{h.title}{h.label && `（${h.label}）`}：</strong>{h.text}
      <span className="muted">　{h.detail}</span>
    </p>)}
  </div>
}

// 先生が問題を直す前の版でだけ、正解と分かっている回答。今の問題で正解かは未確認なので、緑にしない
const onlyBefore = (q: ResponseQuestion, a: ResponseChoice) => a.correct === true && !!a.correct_ids && !a.correct_ids.includes(q.id)

// 小テストの「みんなの回答」。無効（404）・取得失敗の時は何も出さない
export default function MemberResponsesPanel({ assignmentId, state }: { assignmentId: string; state: { summary: ResponseSummary | null; error: string } }) {
  const { summary, error } = state
  const [detail, setDetail] = useState<ResponseDetail | null>(null)
  const [showDetail, setShowDetail] = useState(false)
  const [detailError, setDetailError] = useState('')

  async function toggleDetail() {
    if (showDetail) return setShowDetail(false)
    setShowDetail(true)
    if (detail) return
    try { setDetail(await api.quizResponsesDetail(assignmentId)) } catch { setDetailError('詳細を読み込めませんでした。'); setShowDetail(false) }
  }

  if (error || detailError) return <div className="card"><p className="muted" style={{ margin: 0 }}>{error || detailError}</p></div>
  if (!summary || summary.respondents === 0) return null
  return <div className="card" data-testid="member-responses">
    <CardTitle>みんなの回答</CardTitle>
    <p className="muted" style={{ marginTop: 0 }}>{summary.respondents} 人の回答です（Canvasと連携しているメンバーのみ）。<strong>正解が確認できていない回答は、正解かどうか分かりません。</strong>参考として見てください。</p>
    {summary.questions.map((q, i) => <div key={`${q.id}-${q.label}`} style={{ marginBottom: 14 }}>
      <p style={{ margin: '0 0 4px', fontWeight: 600 }}>{i + 1}. {plainText(questionTitle(q, i))}</p>
      {(q.ids?.length ?? 1) > 1 && <p className="muted" style={{ margin: '0 0 4px', fontSize: 13 }}>先生が途中で問題を直しています。直す前の回答も合わせて数えています</p>}
      {!q.correct_known && <p className="muted" style={{ margin: '0 0 4px', fontSize: 13 }}>正解かは未確認です</p>}
      {q.answers.map((a) => <div key={a.text} style={{ margin: '4px 0' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 14 }}>
          <span>{a.text}{correctMark(a.correct) && <strong style={{ marginLeft: 8 }}>{onlyBefore(q, a) ? '直される前の正解' : correctMark(a.correct)}</strong>}</span>
          <span style={{ whiteSpace: 'nowrap' }}>{a.count}人（{a.percent}%）</span>
        </div>
        {/* 正解と分かっている時だけ緑。未確認は灰色（多いだけの回答が正解に見えないように） */}
        <div className="answer-bar" aria-hidden="true">
          <div className={onlyBefore(q, a) ? '' : a.correct === true ? 'ok' : a.correct === false ? 'ng' : ''} style={{ width: `${a.percent}%` }} />
        </div>
      </div>)}
      {longNote(q) && <p className="muted" style={{ margin: '4px 0 0', fontSize: 13 }}>{longNote(q)}</p>}
    </div>)}
    <button onClick={() => void toggleDetail()} aria-expanded={showDetail}>{showDetail ? '詳細を閉じる' : '詳細を見る（誰が何を回答したか）'}</button>
    {showDetail && !detail && <p className="muted" role="status">読み込み中…</p>}
    {showDetail && detail && <div className="quiz-members" data-testid="member-responses-detail">
      {detail.members.map((m) => <details key={m.name + String(m.submitted_at)} open={m.is_me}>
        <summary><strong>{m.name}{m.is_me ? '（あなた）' : ''}</strong><span>{scoreText(m.score, m.points_possible)}</span></summary>
        {scoreMismatchNote(m.score, m.points_possible, m.answers) && <p className="muted">{scoreMismatchNote(m.score, m.points_possible, m.answers)}</p>}
        {m.answers.map((a, i) => <p key={`${a.id}-${a.label}-${i}`}>
          <span className="muted">{plainText(questionTitle(a, i))}</span>
          <span>{a.values.join('、')}{correctMark(a.correct) && <strong>{correctMark(a.correct)}</strong>}</span>
        </p>)}
      </details>)}
    </div>}
  </div>
}
