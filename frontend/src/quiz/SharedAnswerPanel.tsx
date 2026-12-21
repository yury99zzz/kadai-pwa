import { CardTitle } from '../ui'
import { plainText } from './html'
import { displayAnswers, type SharedAnswer, type SharedAnswers } from './sharedAnswers'

export function SharedAnswerLines({ answer }: { answer: SharedAnswer | undefined }) {
  if (!answer) return null
  return <div className="notice" data-testid="shared-answer">
    <strong>{answer.response === null && !answer.verified ? '採点結果に含まれる候補' : '正解が確認できた回答'}</strong>
    {answer.lines.map((line, i) => <p key={i} style={{ margin: '4px 0' }}>
      {line.label && `${line.label}：`}{line.answers.join('、')}
    </p>)}
    {answer.response === null && !answer.verified && <p className="muted">完全に正解した回答としては未確認のため、自動提出には使いません。</p>}
  </div>
}

/** 出す中身があるか（正答・全問正解の知らせ・食い違いの注意のどれか） */
export function hasSharedAnswers(shared: SharedAnswers | null): shared is SharedAnswers {
  return !!shared && (shared.answers.length > 0 || shared.all_correct_detected || shared.conflicts > 0)
}

export default function SharedAnswersPanel({ shared }: { shared: SharedAnswers | null }) {
  if (!hasSharedAnswers(shared)) return null
  return <div className="card" data-testid="shared-answers">
    <CardTitle icon="check">共有された正答</CardTitle>
    {shared.all_correct_detected && <p>全問正解の結果が確認されています。</p>}
    {shared.conflicts > 0 && <p className="notice">採点結果が一致しない問題があるため、自動提出はできません。</p>}
    {displayAnswers(shared.answers).map((a, i) => <div key={i}>
      <p>{plainText(a.identity.body) || `問題 ${i + 1}`}</p>
      <SharedAnswerLines answer={a} />
    </div>)}
    <p className="muted">問題や選択肢があなたの受験内容と一致する場合に利用できます。</p>
  </div>
}
