import MemberResponsesPanel, { type ResponseState } from './MemberResponsesPanel'
import SharedAnswersPanel, { hasSharedAnswers } from './SharedAnswerPanel'
import type { SharedAnswers } from './sharedAnswers'

// 「共有された正答」と「みんなの回答」。どちらも、中身がない時は欄ごと出さない。
// explicit＝「共有された正答を見る」から来た時。何もなければ、ないことを1行で伝える
export default function SharedSection({
  shared,
  assignmentId,
  responses,
  explicit,
}: {
  shared: SharedAnswers | null
  assignmentId: string
  responses: ResponseState
  explicit: boolean
}) {
  const empty = !hasSharedAnswers(shared) && !responses.error && !responses.summary?.respondents
  if (empty && explicit) {
    return (
      <p className="muted" data-testid="shared-empty">
        共有された正答・回答はまだありません。提出した人が出ると、ここに表示されます。
      </p>
    )
  }
  return (
    <>
      <SharedAnswersPanel shared={shared} />
      <MemberResponsesPanel assignmentId={assignmentId} state={responses} />
    </>
  )
}
