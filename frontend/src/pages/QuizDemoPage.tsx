import { useMemo, useState } from 'react'

import QuestionView from '../quiz/QuestionView'
import { SAMPLE_ITEMS } from '../quiz/sampleItems'
import { buildSubmitBody, makeEntry, unansweredNumbers } from '../quiz/response'
import type { ResponseEntry, ResponseValue } from '../quiz/types'

// 開発用の確認画面（`npm run dev` の時だけ /dev/quiz で開く。本番のビルドには含めない）。
// 全形式の問題の表示と回答入力、提出の本文のプレビューを確かめる。通信はしない。
const CANVAS_BASE = 'https://nu.instructure.com'

export default function QuizDemoPage() {
  const [entries, setEntries] = useState<Record<number, ResponseEntry>>({})

  const list = useMemo(() => Object.values(entries), [entries])
  const missing = unansweredNumbers(SAMPLE_ITEMS, list)
  const body = buildSubmitBody(list, 'demo-browser-session')

  return (
    <div>
      <h1>小テストの表示確認（開発用）</h1>
      <p className="muted">通信はしません。全形式の問題と、提出時に送る本文のプレビューです。</p>
      {SAMPLE_ITEMS.map((si) => (
        <QuestionView
          key={si.position}
          sessionItem={si}
          value={entries[si.position]?.userResponse.value}
          canvasBase={CANVAS_BASE}
          onChange={(v: ResponseValue) => setEntries((prev) => ({ ...prev, [si.position]: makeEntry(si, v) }))}
          onOpenInCanvas={() => window.alert('Canvasで開く（デモ）')}
        />
      ))}
      <div className="card" data-testid="quiz-summary">
        <p style={{ marginTop: 0 }}>
          未回答の問題：<strong data-testid="quiz-missing">{missing.length === 0 ? 'なし' : missing.join('、')}</strong>
        </p>
        <details open>
          <summary>提出の本文（プレビュー）</summary>
          <pre data-testid="quiz-body" style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>
            {JSON.stringify(body, null, 2)}
          </pre>
        </details>
      </div>
    </div>
  )
}
