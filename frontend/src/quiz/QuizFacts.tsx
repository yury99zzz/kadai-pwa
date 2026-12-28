import { useEffect } from 'react'

import type { QuizInfo } from '../api'
import { factSpan, infoRows } from '../quizInfo'

export function QuizBetaNotice() {
  return <p className="muted">アプリの小テスト機能はβ版です。試験運用中のため、提出後は Canvas でも提出状況を確認してください。</p>
}

/** 受ける前の条件。3列の升目に並べる（1行ずつの表だと、受けるボタンが下のメニューに隠れる） */
export function QuizFacts({ info }: { info: QuizInfo }) {
  return (
    <dl className="quiz-facts">
      {infoRows(info).map((r) => (
        <div key={r.label} style={{ gridColumn: `span ${factSpan(r.value)}` }}>
          <dt>{r.label}</dt>
          <dd data-testid={`quiz-row-${r.label}`}>{r.value}</dd>
        </div>
      ))}
    </dl>
  )
}

/** 受験中だけ下のメニューを隠す。選択肢に重なるのと、押し間違えて画面を離れるのを防ぐ */
export function useHideTabs(on: boolean): void {
  useEffect(() => {
    if (!on) return
    document.documentElement.classList.add('taking')
    return () => document.documentElement.classList.remove('taking')
  }, [on])
}
