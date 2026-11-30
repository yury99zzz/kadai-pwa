import CanvasOpenButton from '../CanvasOpenButton'
import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { api, type AssignmentDetail, type QuizInfo } from './../api'
import { infoRows, unavailableText, warnings } from './../quizInfo'

// 課題の詳細の「小テスト」欄：受験前の条件（回数・制限時間など）と、Canvasをログイン済みで開くボタン。
// 条件は読み取りだけで、受験は始めない。1回しか受けられない小テストで、知らずに始めて失敗するのを防ぐ。
export default function QuizCard({ item }: { item: AssignmentDetail }) {
  const [info, setInfo] = useState<QuizInfo | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const navigate = useNavigate()
  const location = useLocation()
  const returnState = { quizReturnTo: location.pathname }

  useEffect(() => {
    if (!item.quiz_kind) return
    let alive = true
    api
      .quizInfo(item.id)
      .then((i) => alive && setInfo(i))
      .catch(() => alive && setLoadFailed(true))
    return () => {
      alive = false
    }
  }, [item.id, item.quiz_kind])

  if (!item.quiz_kind) return null

  const kindLabel = item.quiz_kind === 'new' ? 'New Quizzes' : 'クラシッククイズ'

  return (
    <div className="card" id="quiz-card">
      <p className="muted" style={{ marginTop: 0 }}>
        小テスト（{kindLabel}）
      </p>

      {info === null && !loadFailed && <p className="muted">条件を確認中…</p>}
      {loadFailed && <p className="muted">条件を読み込めませんでした。受ける前に、Canvasの画面で回数と制限時間を確認してください。</p>}

      {info && info.available && (
        <>
          {infoRows(info).map((r) => (
            <div className="row" key={r.label}>
              <label>{r.label}</label>
              <span data-testid={`quiz-row-${r.label}`}>{r.value}</span>
            </div>
          ))}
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
      <div className="btn-row" style={{ marginBottom: 0 }}>
        {(item.quiz_kind === 'new' || item.quiz_kind === 'classic') && (
          <button onClick={() => navigate(`/a/${encodeURIComponent(item.id)}/take?shared=1`, { state: returnState })}>共有された正答を見る</button>
        )}
        {info?.in_app && (
          <button className="primary" onClick={() => navigate(`/a/${encodeURIComponent(item.id)}/take`, { state: returnState })}>
            アプリで受ける
          </button>
        )}
        <CanvasOpenButton id={item.id} url={item.html_url} className={info?.in_app ? '' : 'primary'} label="小テストをCanvasで開く（ログイン不要）" />
      </div>
      <p className="muted" style={{ marginBottom: 0, fontSize: 13 }}>
        ログイン画面を通らずに開けます。開き直す時は、もう一度ボタンを押してください。
      </p>
    </div>
  )
}
