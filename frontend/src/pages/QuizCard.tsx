import CanvasOpenButton from '../CanvasOpenButton'
import { closed, type useQuizDetail } from '../useQuizDetail'
import { useLocation, useNavigate } from 'react-router-dom'

import { type AssignmentDetail } from './../api'
import { QuizBetaNotice, QuizFacts } from '../quiz/QuizFacts'
import { unavailableText, warnings } from './../quizInfo'
import { CardTitle } from '../ui'

// 課題の詳細の「小テスト」欄：受験前の条件（回数・制限時間など）と、Canvasをログイン済みで開くボタン。
// 条件は読み取りだけで、受験は始めない。1回しか受けられない小テストで、知らずに始めて失敗するのを防ぐ。
export default function QuizCard({ item, data, reload }: { item: AssignmentDetail } & ReturnType<typeof useQuizDetail>) {
  const info = data?.info ?? null
  const loadFailed = data?.failed
  const sub = data?.sub
  const score = sub?.available && sub.graded ? sub.score : null
  const navigate = useNavigate()
  const location = useLocation()
  const returnState = { quizReturnTo: location.pathname }

  if (!item.quiz_kind) return null
  const done = !!info && closed(info)
  const canTake = !!info?.in_app && !done && info.reason !== 'locked' && !(Date.parse(item.unlock_at ?? '') > Date.now())
  const kindLabel = item.quiz_kind === 'new' ? 'New Quizzes' : 'クラシッククイズ'

  return (
    <div className="card" id="quiz-card">
      <CardTitle>小テスト（{kindLabel}）</CardTitle>
      <QuizBetaNotice />

      {info === null && !loadFailed && <p className="muted">条件を確認中…</p>}
      {loadFailed && <p className="muted">条件を読み込めませんでした。受ける前に、Canvasの画面で回数と制限時間を確認してください。</p>}

      {info && info.available && (
        <>
          <QuizFacts info={info} />
          {info.reason === 'locked' && <p className="notice">いまは受けられない時期（または期間外）の可能性があります。</p>}
          {warnings(info).map((w, i) => (
            <p key={i} className={w.level === 'danger' ? 'error' : w.level === 'warn' ? 'notice' : 'muted'} data-testid="quiz-warning">
              {w.text}
            </p>
          ))}
        </>
      )}
      {info && !info.available && <p className="muted">{unavailableText(info)}</p>}

      {info && info.in_app === false && info.in_app_reason && <p className="muted">{info.in_app_reason}</p>}
      {score != null && (
        <div style={{ fontSize: '2rem', textAlign: 'center', fontWeight: 700 }}>
          {score}{info?.points_possible != null && ` / ${info.points_possible}`} 点
        </div>
      )}
      <div className="actions">
        {data?.fixed && <button className="small" onClick={reload}>最新を確認</button>}
        {canTake && (
          <button className={score != null ? "small" : "primary wide"} onClick={() => navigate(`/a/${encodeURIComponent(item.id)}/take`, { state: returnState })}>
            {score != null ? 'もう一度受ける' : 'アプリで受ける'}
          </button>
        )}
        <CanvasOpenButton id={item.id} url={item.html_url} className={canTake ? 'wide' : 'primary wide'} label={done ? '結果をCanvasで見る' : '小テストをCanvasで開く'} />
        {(item.quiz_kind === 'new' || item.quiz_kind === 'classic') && (
          <button className="wide" onClick={() => navigate(`/a/${encodeURIComponent(item.id)}/take?shared=1`, { state: returnState })}>
            共有された正答を見る
          </button>
        )}
      </div>
      <p className="muted">ログインなしで開けます。開き直す時も、このボタンを押してください。</p>
    </div>
  )
}
