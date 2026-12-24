import { describe, expect, it } from 'vitest'
import { allCorrect, bulkFill, fillNote, unconfirmed, type SuggestedQuestion } from './bulkFill'
import { choiceByText } from './classicAutofill'
import { hintsFor } from './memberResponses'
import { makeEntry } from './response'
import { answerIdentity, questionKey, type SharedAnswers } from './sharedAnswers'
import type { ResponseEntry, ResponseValue, SessionItem } from './types'

const item = (id: string, slug: string, data: Record<string, unknown> = {}, position = 0, classic?: string): SessionItem => ({
  position, question_number: position + 1,
  item: { id, item_body: 'Q', interaction_type: { slug }, interaction_data: data, properties: classic ? { classic_type: classic } : {} },
})
const q = (id: string, kind: SuggestedQuestion['kind'], rows: [string, string[]][], more: Partial<SuggestedQuestion> = {}): SuggestedQuestion =>
  ({ id, kind, supporters: 7, answered: 10, tied: false, rejected: false, rows: rows.map(([label, values]) => ({ label, values })), ...more })
const all = (...questions: SuggestedQuestion[]) => ({ questions, checked_at: null })
const values = (entries: ResponseEntry[]) => Object.fromEntries(entries.map((e) => [e.itemId, e.userResponse.value]))
const choices = { choices: [{ id: '10', item_body: '<p>赤</p>' }, { id: '11', item_body: '青' }] }

describe('bulkFill', () => {
  it('入れられる問題だけに入れ、残りは理由をつけて残す', () => {
    const items = [
      item('0', 'no-interaction', {}, 0, 'text_only_question'),
      item('1', 'choice', choices, 1, 'multiple_choice_question'),
      item('2', 'essay', {}, 2, 'short_answer_question'),
      item('3', 'multi-answer', choices, 3, 'multiple_answers_question'),
      item('4', 'essay', {}, 4, 'essay_question'),
      item('5', 'choice', choices, 5, 'multiple_choice_question'),
      item('6', 'choice', choices, 6, 'multiple_choice_question'),
      item('7', 'numeric', {}, 7, 'numerical_question'),
    ]
    const fill = bulkFill(items, all(q('1', 'correct', [['', ['赤']]]), q('2', 'majority', [['', ['a<b']]]), q('4', 'majority', [['', ['長い文']]]),
      q('5', 'none', []), q('6', 'majority', [['', ['緑']]])))
    expect(fill.total).toBe(7)
    expect(values(fill.entries)).toEqual({ '1': '10', '2': '<p>a&lt;b</p>' })
    expect(fill.filled.map((f) => [f.number, f.kind])).toEqual([[2, 'correct'], [3, 'majority']])
    expect(fill.skipped).toEqual([
      { position: 3, number: 4, reason: '複数選択は対象外です' }, { position: 4, number: 5, reason: '記述は対象外です' },
      { position: 5, number: 6, reason: '出ている回答は、すべて不正解でした' },
      { position: 6, number: 7, reason: 'みんなの回答が、今の問題の選択肢と合いません' }, { position: 7, number: 8, reason: 'まだ回答がありません' }])
    expect(allCorrect(fill)).toBe(false)
  })

  it('全問が正解と確認できた時だけ、最終確認へ進める', () => {
    const items = [item('1', 'choice', choices, 0, 'multiple_choice_question')]
    expect(allCorrect(bulkFill(items, all(q('1', 'correct', [['', ['青']]]))))).toBe(true)
    expect(allCorrect(bulkFill(items, all(q('1', 'majority', [['', ['青']]]))))).toBe(false)
    expect(allCorrect(bulkFill([], null))).toBe(false)
  })

  it('自分で答えた問題は、正解が分かる時だけ置き換える。前の一括入力の分は入れ替えてよい', () => {
    const items = [item('1', 'choice', choices, 0), item('2', 'choice', choices, 1)]
    const mine = (v: ResponseValue) => ({ 0: makeEntry(items[0], v), 1: makeEntry(items[1], v) })
    const answers = all(q('1', 'correct', [['', ['青']]]), q('2', 'majority', [['', ['青']]]))
    const fill = bulkFill(items, answers, { current: mine('10') })
    expect(values(fill.entries)).toEqual({ '1': '11' })
    expect(fill.kept).toEqual([{ position: 1, number: 2 }])
    expect(bulkFill(items, answers, { current: mine('11') }).kept).toEqual([])   // 同じ答えなら残した扱いにしない
    const first = bulkFill(items, all(q('2', 'majority', [['', ['赤']]])))
    const again = bulkFill(items, answers, { current: { 1: first.entries[0] }, previous: first })
    expect(again.kept).toEqual([])
    expect(values(again.entries)).toEqual({ '1': '11', '2': '11' })
  })

  it('穴埋めは空欄ごとに対応させ、一部だけの時は印を付ける（クラシックは空欄の名前、New Quizzes は順番）', () => {
    const blanks = { blanks: [{ id: 'a', answer_type: 'openEntry' }, { id: 'b', answer_type: 'dropdown', choices: [{ id: '20', item_body: 'x' }, { id: '21', item_body: 'y' }] }] }
    const classic = bulkFill([item('1', 'rich-fill-blank', blanks, 0, 'multiple_dropdowns_question')], all(q('1', 'majority', [['空欄 a', ['k']], ['空欄 b', ['y']]])))
    const both = [{ id: 'a', value: 'k', type: 'Text' }, { id: 'b', value: '21', type: 'Text' }]
    expect(values(classic.entries)).toEqual({ '1': both })
    const fresh = item('1', 'rich-fill-blank', blanks)
    expect(values(bulkFill([fresh], all(q('1', 'majority', [['空欄1', ['k']], ['空欄2', ['y']]]))).entries)).toEqual({ '1': both })
    const part = bulkFill([fresh], all(q('1', 'correct', [['空欄1', ['k']], ['空欄2', ['ない語']]])))
    expect(part.filled[0].partial).toBe(true)
    expect(allCorrect(part)).toBe(false)
  })

  it('New Quizzes の組み合わせ・正誤・複数選択・数値も、1つに決まる時だけ入れる', () => {
    const match = { questions: [{ id: 'm1', item_body: '<p>犬</p>' }, { id: 'm2', item_body: '猫' }], answers: ['dog', 'cat'] }
    const items = [item('1', 'matching', match, 0), item('2', 'true-false', {}, 1), item('3', 'multi-answer', choices, 2), item('4', 'numeric', {}, 3)]
    const fill = bulkFill(items, all(q('1', 'majority', [['犬', ['dog']], ['猫', ['cat']]]), q('2', 'majority', [['', ['誤']]]),
      q('3', 'majority', [['', ['赤', '青']]]), q('4', 'majority', [['', ['約3']]])))
    expect(values(fill.entries)).toEqual({ '1': { m1: 'dog', m2: 'cat' }, '2': false, '3': ['10', '11'] })
    expect(fill.skipped.map((s) => s.number)).toEqual([4])
  })

  it('共有された正答があれば、多数派より先に使う', () => {
    const si = item('1', 'choice', choices)
    const shared: SharedAnswers = { answers: [{ identity: answerIdentity(si), verified: true, response: '10', lines: [] }], all_correct_detected: false, conflicts: 0, checked_at: null }
    const fill = bulkFill([si], all(q('1', 'majority', [['', ['青']]])), { shared })
    expect(values(fill.entries)).toEqual({ '1': '10' })
    expect(allCorrect(fill)).toBe(true)
  })

  it('多数派のまま変えていない問題だけを、提出の前に知らせる', () => {
    const items = [item('1', 'choice', choices, 0), item('2', 'choice', choices, 1)]
    const fill = bulkFill(items, all(q('1', 'majority', [['', ['青']]], { rejected: true }), q('2', 'majority', [['', ['青']]], { tied: true })))
    const entries = Object.fromEntries(fill.entries.map((e) => [e.position, e]))
    expect(unconfirmed(fill, entries).map((f) => f.number)).toEqual([1, 2])
    expect(unconfirmed(fill, { ...entries, 0: makeEntry(items[0], '10') }).map((f) => f.number)).toEqual([2])
    expect(fillNote(fill.filled[0])).toBe('どこかが違います。10人中7人の回答')
    expect(fillNote(fill.filled[1])).toContain('同じ人数の回答がほかにもあります')
    expect(fillNote({ ...fill.filled[1], tied: false, answered: 1, supporters: 1 })).toBe('まだ1人の回答だけです')
    expect(fillNote({ ...fill.filled[1], tied: false, answered: 2, supporters: 2 })).toContain('人数が少ない')
  })
})

describe('数式の画像の選択肢', () => {
  const formulas = [{ id: '1', item_body: '<img class="equation_image" data-equation-content="\\lambda &lt; 2">' }, { id: '2', item_body: '値 <img alt="LaTeX: x^2">' }]
  it('付いている数式の文字で照合する。前に保存した、数式のない文字でも1つに決まれば使う', () => {
    expect(choiceByText(formulas, '\\lambda < 2')).toBe('1')
    expect(choiceByText(formulas, '値 x^2')).toBe('2')
    expect(choiceByText(formulas, '値')).toBe('2')
    expect(choiceByText([{ id: '1', item_body: '<img alt="a.png">' }, { id: '2', item_body: '<img alt="b.png">' }], '')).toBe(null)
  })
})

describe('多数派の一言', () => {
  it('全員が正解にならなかった問題では、そのことを伝える', () => {
    const question = { id: '1', label: '', slug: 'fill-blank', body: '', answered: 10, long_count: 0, correct_known: false, none_correct: true,
      answers: [{ text: 'k', count: 10, percent: 100, correct: null }] }
    expect(hintsFor({ respondents: 10, questions: [question], checked_at: null }, '1')[0].detail).toBe('10人中10人（100%）。この問題で正解になった人はいません')
    expect(hintsFor({ respondents: 10, questions: [{ ...question, none_correct: false }], checked_at: null }, '1')[0].detail).toContain('正解かは未確認')
  })
})

describe('先生が途中で直した問題', () => {
  const id = '11111111-1111-4111-8111-11111111111a'
  const si = item('502', 'rich-fill-blank', { blanks: [{ id, answer_type: 'openEntry' }] })
  const key = questionKey(si)

  it('直す前の正解は入れるが、正解とは扱わず、最終確認へ進めない', () => {
    const fill = bulkFill([si], all(q('502', 'majority', [['空欄1', ['x']]], { key, revised: 'before' })))
    expect(values(fill.entries)).toEqual({ '502': [{ id, value: 'x', type: 'Text' }] })
    expect(allCorrect(fill)).toBe(false)
    expect(fillNote(fill.filled[0])).toBe('問題が直される前の正解です。10人中7人の回答')
  })
  it('直した後の問題をまだ誰も出していなくても、目印で一番新しい問題の回答を見つける', () => {
    expect(key).toBe(`rich-fill-blank|${id}|`)
    const fill = bulkFill([si], all(q('501', 'correct', [['空欄1', ['new']]], { key }), q('99', 'correct', [['空欄1', ['old']]], { key })))
    expect(fill.filled[0]).toMatchObject({ kind: 'majority', revised: 'before' })
    expect(values(fill.entries)).toEqual({ '502': [{ id, value: 'new', type: 'Text' }] })
    expect(bulkFill([si], all(q('501', 'correct', [['空欄1', ['x']]]))).skipped[0].reason).toBe('まだ回答がありません')
  })
  it('空欄や選択肢の番号が世界で1つの形でなければ、目印を作らない', () => {
    expect(questionKey(item('1', 'choice', choices))).toBe(null)
    expect(questionKey(item('1', 'true-false'))).toBe(null)
  })
  it('問題の下の一言は、今の問題での正解と、直される前後の正解を分ける', () => {
    const summary = { respondents: 3, checked_at: null, questions: [{ id: '502', ids: ['501', '502'], key, label: '空欄1', slug: 'fill-blank', body: '', answered: 3, long_count: 0, correct_known: true,
      answers: [{ text: 'x', count: 3, percent: 100, correct: true, correct_ids: ['501'] }] }] }
    expect(hintsFor(summary, '501')[0]).toMatchObject({ kind: 'correct', title: '正解' })
    expect(hintsFor(summary, '502')[0]).toMatchObject({ kind: 'revised', title: '問題が直される前の正解', detail: '3人が回答。この問題で正解かは未確認' })
    expect(hintsFor(summary, '503', key)[0]).toMatchObject({ kind: 'revised', title: '問題が直される前の正解' })
    expect(hintsFor(summary, '503')).toEqual([])
    const plain = { ...summary, questions: [{ ...summary.questions[0], answers: [{ text: 'x', count: 3, percent: 100, correct: true }] }] }
    expect(hintsFor(plain, '503', key)[0].kind).toBe('revised')   // 目印だけで見つけた時は、正解と言い切らない
    const later = { ...summary, questions: [{ ...summary.questions[0], answers: [{ ...summary.questions[0].answers[0], correct_ids: ['502'] }] }] }
    expect(hintsFor(later, '501')[0]).toMatchObject({ kind: 'revised', title: '問題が直された後の正解' })
  })
})
