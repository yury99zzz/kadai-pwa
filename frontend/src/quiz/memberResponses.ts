// 小テストの「みんなの回答」（spec「小テストの回答共有」）。表示用の型と整形だけ。判定はバックエンドで行う。
export type ResponseChoice = { text: string; count: number; percent: number; correct: boolean | null
  /** この回答が正解と分かっている問題のID（先生が途中で直した問題は、直す前と後でIDが違う） */
  correct_ids?: string[]
}
export type ResponseQuestion = {
  id: string; label: string; slug: string; body: string; answered: number
  long_count: number; correct_known: boolean; answers: ResponseChoice[]
  /** 出した人の全員が、この設問で正解にならなかった */
  none_correct?: boolean
  /** 同じ問題のID（古い順）。先生が途中で直すとIDが増える。id は一番新しいもの */
  ids?: string[]
  key?: string | null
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

export type QuestionHintLine = { label: string; kind: 'correct' | 'revised' | 'majority'; title: string; text: string; detail: string }

// 受験画面の各設問の下に出す一言。正解が分かっていれば正解、なければ多数派（正解かは未確認）
// questionKey＝先生が直した直後で、同じIDの問題をまだ誰も出していない時の目印
export function hintsFor(summary: ResponseSummary | null, questionId: string, questionKey: string | null = null): QuestionHintLine[] {
  if (!summary) return []
  const out: QuestionHintLine[] = []
  const idsOf = (q: ResponseQuestion) => q.ids ?? [q.id]
  const known = summary.questions.some((q) => idsOf(q).includes(questionId))
  for (const q of summary.questions) {
    if (!(known ? idsOf(q).includes(questionId) : questionKey && q.key === questionKey) || q.answered === 0 || q.answers.length === 0) continue
    const right = known && q.answers.find((a) => (a.correct_ids ? a.correct_ids.includes(questionId) : a.correct === true))
    const other = q.answers.find((a) => a.correct === true)
    if (!right && other) {
      const at = idsOf(q).indexOf(questionId)
      const after = at >= 0 && !other.correct_ids?.some((i) => idsOf(q).indexOf(i) < at)
      out.push({ label: q.label, kind: 'revised', title: `問題が直され${after ? 'た後' : 'る前'}の正解`, text: other.text, detail: `${other.count}人が回答。この問題で正解かは未確認` })
      continue
    }
    if (right) {
      out.push({ label: q.label, kind: 'correct', title: '正解', text: right.text, detail: `${right.count}人が回答` })
      continue
    }
    const top = q.answers[0]
    const tied = q.answers.filter((a) => a.count === top.count).length > 1
    out.push({ label: q.label, kind: 'majority', title: '多数派', text: top.text,
      detail: `${q.answered}人中${top.count}人（${top.percent}%）${tied ? '・同数の回答あり' : ''}。${q.none_correct ? 'この問題で正解になった人はいません' : '正解かは未確認'}` })
  }
  return out
}
