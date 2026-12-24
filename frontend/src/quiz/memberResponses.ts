// 小テストの「みんなの回答」（spec「小テストの回答共有」）。表示用の型と整形だけ。判定はバックエンドで行う。
export type ResponseChoice = { text: string; count: number; percent: number; correct: boolean | null }
export type ResponseQuestion = {
  id: string; label: string; slug: string; body: string; answered: number
  long_count: number; correct_known: boolean; answers: ResponseChoice[]
  /** 出した人の全員が、この設問で正解にならなかった */
  none_correct?: boolean
}
export type ResponseSummary = { respondents: number; questions: ResponseQuestion[]; checked_at: string | null }
export type MemberAnswer = { id: string; label: string; position: number; body: string; values: string[]; correct: boolean | null }
export type MemberResponse = {
  name: string; is_me: boolean; score: number | null; points_possible: number | null
  submitted_at: string | null; answers: MemberAnswer[]
}
export type ResponseDetail = { members: MemberResponse[] }

const num = (n: number) => (Number.isInteger(n) ? String(n) : String(Math.round(n * 100) / 100))

export function scoreText(score: number | null, possible: number | null): string {
  if (score === null || score === undefined) return '得点不明'
  return possible ? `${num(score)} / ${num(possible)} 点` : `${num(score)} 点`
}

// 設問の正誤と Canvas の得点が合わない時の注釈。配点は分からないので、確実に食い違うと言える場合だけ出す
// （全問が正解なのに満点でない／正解があるのに 0 点）。
export function scoreMismatchNote(score: number | null, possible: number | null, answers: { correct: boolean | null }[]): string {
  if (score === null || score === undefined || !possible || answers.length === 0) return ''
  const trues = answers.filter((a) => a.correct === true).length
  const mismatch = (trues === answers.length && score < possible) || (score === 0 && trues > 0)
  return mismatch ? '※ 設問の正誤と、Canvas が付けた得点が合っていません（遅れての提出や、先生による採点などの可能性があります）' : ''
}

export function questionTitle(q: { body: string; label: string }, index: number): string {
  const body = q.body.trim() || `問題 ${index + 1}`
  return q.label ? `${body}（${q.label}）` : body
}

// 正解の印。確認できていない回答には何も付けない（他の人の回答を正解として扱わない）
export function correctMark(correct: boolean | null): string {
  return correct === true ? '✓ 正解' : correct === false ? '✗ 不正解' : ''
}

export function longNote(q: Pick<ResponseQuestion, 'long_count' | 'answers'>): string {
  if (!q.long_count) return ''
  return q.answers.length ? `ほか ${q.long_count} 人は長い回答（詳細で確認できます）` : `長い記述のため集計していません（${q.long_count} 人。詳細で確認できます）`
}

export type QuestionHintLine = { label: string; kind: 'correct' | 'majority'; text: string; detail: string }

// 受験画面の各設問の下に出す一言。正解が分かっていれば正解、なければ多数派（正解かは未確認）
export function hintsFor(summary: ResponseSummary | null, questionId: string): QuestionHintLine[] {
  if (!summary) return []
  const out: QuestionHintLine[] = []
  for (const q of summary.questions) {
    if (q.id !== questionId || q.answered === 0 || q.answers.length === 0) continue
    const right = q.answers.find((a) => a.correct === true)
    if (right) {
      out.push({ label: q.label, kind: 'correct', text: right.text, detail: `${right.count}人が回答` })
      continue
    }
    const top = q.answers[0]
    const tied = q.answers.filter((a) => a.count === top.count).length > 1
    out.push({ label: q.label, kind: 'majority', text: top.text,
      detail: `${q.answered}人中${top.count}人（${top.percent}%）${tied ? '・同数の回答あり' : ''}。${q.none_correct ? 'この問題で正解になった人はいません' : '正解かは未確認'}` })
  }
  return out
}
