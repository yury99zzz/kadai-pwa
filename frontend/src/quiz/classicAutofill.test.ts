import { describe, expect, it } from 'vitest'
import { autofillEntries, describeEntries, plainText, type VerifiedAnswers } from './classicAutofill'
import { classicAnswer } from './classic'
import type { SessionItem } from './types'

const item = (id: string, kind: string, slug: string, data: Record<string, unknown> = {}, position = 0): SessionItem => ({
  position, question_number: position + 1,
  item: { id, item_body: 'Q', interaction_type: { slug }, interaction_data: data, properties: { classic_type: kind } },
})
const verified = (...questions: VerifiedAnswers['questions']): VerifiedAnswers => ({ questions, checked_at: null })
const q = (id: string, rows: { label: string; values: string[] }[], supporters = 2) => ({ id, supporters, rows })
const one = (v: string) => [{ label: '', values: [v] }]

describe('plainText', () => {
  it('サーバーと同じく、タグを外し・文字参照を戻し・空白をそろえる', () => {
    expect(plainText('<p>A&nbsp;&amp;\n  B &#38; &#x41;</p>')).toBe('A & B & A')
    expect(plainText('&unknown; x')).toBe('&unknown; x')
  })
})

describe('autofillEntries', () => {
  const choiceData = { choices: [{ id: '10', item_body: '<p>Insulators</p>' }, { id: '11', item_body: 'Conductors' }] }

  it('短答・選択式・穴埋め・ドロップダウンを、現在の問題の ID に直して全問そろった時だけ入力する', () => {
    const items = [
      item('1', 'short_answer_question', 'essay', {}, 0),
      item('2', 'multiple_choice_question', 'choice', choiceData, 1),
      item('3', 'fill_in_multiple_blanks_question', 'rich-fill-blank', { blanks: [{ id: 'a', answer_type: 'openEntry' }, { id: 'b', answer_type: 'openEntry' }] }, 2),
      item('4', 'multiple_dropdowns_question', 'rich-fill-blank', { blanks: [{ id: 'c', answer_type: 'dropdown', choices: [{ id: '20', item_body: 'x' }, { id: '21', item_body: 'y' }] }] }, 3),
      item('5', 'text_only_question', 'no-interaction', {}, 4),
    ]
    const result = autofillEntries(items, verified(
      q('1', one('proportional'), 3), q('2', one('Insulators'), 2),
      q('3', [{ label: '空欄 a', values: ['x1'] }, { label: '空欄 b', values: ['x2'] }], 5),
      q('4', [{ label: '空欄 c', values: ['y'] }], 4)))
    expect(result.ok).toBe(true)
    if (!result.ok) return
    expect(result.supporters).toBe(2)
    const values = Object.fromEntries(result.entries.map((e) => [e.itemId, e.userResponse.value]))
    // 短答は、手で入力した時と同じ HTML の段落で持つ。確認の一覧には文字で出す
    expect(values['1']).toBe('<p>proportional</p>')
    expect(values['2']).toBe('10')
    expect(values['3']).toEqual([{ id: 'a', value: 'x1', type: 'Text' }, { id: 'b', value: 'x2', type: 'Text' }])
    expect(values['4']).toEqual([{ id: 'c', value: '21', type: 'Text' }])
    // 送信形式：選択式は数値ID、ドロップダウンは {空欄: 数値ID}
    expect(classicAnswer(items[1], values['2']!)).toBe(10)
    expect(classicAnswer(items[3], values['4']!)).toEqual({ c: 21 })
    expect(describeEntries(items, result.entries)).toEqual([
      { number: 1, text: 'proportional' }, { number: 2, text: 'Insulators' }, { number: 3, text: 'a：x1、b：x2' }, { number: 4, text: 'c：y' }])
  })

  it('1問でも材料がなければ、何も入力しない', () => {
    const items = [item('1', 'short_answer_question', 'essay', {}, 0), item('2', 'short_answer_question', 'essay', {}, 1)]
    const result = autofillEntries(items, verified(q('1', one('a'))))
    expect(result).toMatchObject({ ok: false, matched: 1, total: 2 })
    expect(autofillEntries(items, null)).toMatchObject({ ok: false, matched: 0 })
  })

  it('選択肢が一致しない・同じ文字の選択肢が複数ある・空欄が足りない時は入力しない', () => {
    const dup = { choices: [{ id: '1', item_body: 'A' }, { id: '2', item_body: ' A ' }] }
    expect(autofillEntries([item('1', 'multiple_choice_question', 'choice', choiceData)], verified(q('1', one('Other'))))).toMatchObject({ ok: false })
    expect(autofillEntries([item('1', 'multiple_choice_question', 'choice', dup)], verified(q('1', one('A'))))).toMatchObject({ ok: false })
    const blanks = { blanks: [{ id: 'a', answer_type: 'openEntry' }, { id: 'b', answer_type: 'openEntry' }] }
    expect(autofillEntries([item('1', 'fill_in_multiple_blanks_question', 'rich-fill-blank', blanks)],
      verified(q('1', [{ label: '空欄 a', values: ['x'] }])))).toMatchObject({ ok: false })
  })

  it('複数選択・記述・数値でない数値・未対応の形式は使わない', () => {
    expect(autofillEntries([item('1', 'multiple_answers_question', 'multi-answer', choiceData)], verified(q('1', one('Insulators'))))).toMatchObject({ ok: false })
    expect(autofillEntries([item('1', 'essay_question', 'essay')], verified(q('1', one('long text'))))).toMatchObject({ ok: false })
    expect(autofillEntries([item('1', 'numerical_question', 'numeric')], verified(q('1', one('abc'))))).toMatchObject({ ok: false })
    expect(autofillEntries([item('1', 'numerical_question', 'numeric')], verified(q('1', one(' 87.50 '))))).toMatchObject({ ok: true })
  })
})

describe('短答の一括入力', () => {
  it('記号を含む答えも、欄・一覧・送信で崩れない', () => {
    const items = [item('1', 'short_answer_question', 'essay', {}, 0)]
    const result = autofillEntries(items, verified(q('1', one('x<y & z'))))
    if (!result.ok) throw new Error(result.reason)
    expect(result.entries[0].userResponse.value).toBe('<p>x&lt;y &amp; z</p>')
    expect(describeEntries(items, result.entries)).toEqual([{ number: 1, text: 'x<y & z' }])
  })
})
