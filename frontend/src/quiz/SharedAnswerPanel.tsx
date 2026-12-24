import { CardTitle } from '../ui'
import { plainText } from './html'
import { displayAnswers, type SharedAnswer, type SharedAnswers } from './sharedAnswers'

const isCandidate = (a: SharedAnswer) => a.response === null && !a.verified

/** inList＝一覧の中。「正解が確認できた回答」は一覧の頭に1回だけ書くので、ここでは繰り返さない */
export function SharedAnswerLines({ answer, inList }: { answer: SharedAnswer | undefined; inList?: boolean }) {
  if (!answer) return null
  const candidate = isCandidate(answer)
  return <div className={`quiz-known${candidate ? ' unsure' : ''}`} data-testid="shared-answer">
    {(candidate || !inList) && <strong>{candidate ? '採点結果に含まれる候補' : '正解が確認できた回答'}</strong>}
    {answer.lines.map((line, i) => <p key={i}>
      {line.label && `${line.label}：`}{line.answers.join('、')}
    </p>)}
    {candidate && <p className="muted">完全に正解した回答としては未確認のため、自動提出には使いません。</p>}
  </div>
}

/** 「正解が確認できた回答」として出した文（候補は含めない） */
export const shownAnswers = (a: SharedAnswer | undefined): string[] => (a && !isCandidate(a) ? a.lines.flatMap((l) => l.answers) : [])

/** 出す中身があるか（正答・全問正解の知らせ・食い違いの注意のどれか） */
export function hasSharedAnswers(shared: SharedAnswers | null): shared is SharedAnswers {
  return !!shared && (shared.answers.length > 0 || shared.all_correct_detected || shared.conflicts > 0)
}

export default function SharedAnswersPanel({ shared }: { shared: SharedAnswers | null }) {
  if (!hasSharedAnswers(shared)) return null
  const list = displayAnswers(shared.answers)
  return <div className="card quiz-shared" data-testid="shared-answers">
    <CardTitle>共有された正答</CardTitle>
    {shared.all_correct_detected && <p>全問正解の結果が確認されています。</p>}
    {shared.conflicts > 0 && <p className="notice">採点結果が一致しない問題があるため、自動提出はできません。</p>}
    {list.some((a) => !isCandidate(a)) && <p className="muted">正解が確認できた回答です。</p>}
    {list.map((a, i) => <div key={i}>
      <p>{plainText(a.identity.body) || `問題 ${i + 1}`}</p>
      <SharedAnswerLines answer={a} inList />
    </div>)}
    <p className="muted">問題や選択肢があなたの受験内容と一致する場合に利用できます。</p>
  </div>
}
