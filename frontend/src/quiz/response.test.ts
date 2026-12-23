import { describe, expect, it } from 'vitest'

import {
  addHotspotPoint,
  blankValue,
  buildSingleResponseBody,
  buildSubmitBody,
  categoryOf,
  choicesOf,
  defaultValue,
  hasResponse,
  hotspotPoints,
  hasFormatting,
  htmlToText,
  makeEntry,
  moveOrdering,
  setBlank,
  setCategory,
  setMatch,
  textToHtml,
  toggleMulti,
  unansweredNumbers,
} from './response'
import type { QuizItem, SessionItem } from './types'

const item = (slug: string, data: QuizItem['interaction_data'] = {}, id = '1'): QuizItem => ({
  id,
  item_body: '<p>本文</p>',
  interaction_type: { slug },
  interaction_data: data,
})
const session = (it: QuizItem, position: number, extra: Partial<SessionItem> = {}): SessionItem => ({
  position,
  question_number: position,
  item: it,
  ...extra,
})

describe('choicesOf（並び順はサーバーが返した順のまま）', () => {
  it('配列は position があっても並べ替えない（シャッフルされた順を保つ）', () => {
    const c = choicesOf({
      choices: [
        { id: 'c', item_body: 'C', position: 3 },
        { id: 'a', item_body: 'A', position: 1 },
        { id: 'b', item_body: 'B', position: 2 },
      ],
    })
    expect(c.map((x) => x.id)).toEqual(['c', 'a', 'b'])
  })

  it('オブジェクト形は shuffled_order の順、なければ出てきた順', () => {
    const choices = { x: { id: 'x', item_body: 'X' }, y: { id: 'y', item_body: 'Y' }, z: { id: 'z', item_body: 'Z' } }
    expect(choicesOf({ choices, shuffled_order: ['z', 'x', 'y'] }).map((c) => c.id)).toEqual(['z', 'x', 'y'])
    expect(choicesOf({ choices }).map((c) => c.id)).toEqual(['x', 'y', 'z'])
    expect(choicesOf({})).toEqual([])
  })
})

describe('defaultValue と hasResponse', () => {
  it('選択式・○×は未回答が null。false は回答済み', () => {
    expect(defaultValue(item('choice'))).toBeNull()
    expect(hasResponse(item('choice'), null)).toBe(false)
    expect(hasResponse(item('choice'), 'a')).toBe(true)
    expect(hasResponse(item('true-false'), false)).toBe(true)
    expect(hasResponse(item('true-false'), null)).toBe(false)
  })

  it('複数選択は1つ以上で回答済み', () => {
    expect(defaultValue(item('multi-answer'))).toEqual([])
    expect(hasResponse(item('multi-answer'), [])).toBe(false)
    expect(hasResponse(item('multi-answer'), ['a'])).toBe(true)
  })

  it('並べ替えの初期値は shuffled_order、なければ選択肢の順', () => {
    const choices = { a: { id: 'a', item_body: 'A' }, b: { id: 'b', item_body: 'B' } }
    expect(defaultValue(item('ordering', { choices, shuffled_order: ['b', 'a'] }))).toEqual(['b', 'a'])
    expect(defaultValue(item('ordering', { choices }))).toEqual(['a', 'b'])
  })

  it('組み合わせは全質問に答えて回答済み', () => {
    const it = item('matching', { questions: [{ id: 'q1', item_body: '' }, { id: 'q2', item_body: '' }], answers: ['x', 'y'] })
    expect(hasResponse(it, { q1: 'x' })).toBe(false)
    expect(hasResponse(it, { q1: 'x', q2: 'y' })).toBe(true)
  })

  it('カテゴリ分けの初期値はカテゴリ順の空配列', () => {
    const it = item('categorization', { category_order: ['c1', 'c2'], categories: { c1: { id: 'c1', item_body: '' }, c2: { id: 'c2', item_body: '' } } })
    expect(defaultValue(it)).toEqual([
      { id: 'c1', value: [], type: 'ArrayText' },
      { id: 'c2', value: [], type: 'ArrayText' },
    ])
    expect(hasResponse(it, defaultValue(it))).toBe(false)
  })

  it('穴埋めは全空欄に値があって回答済み', () => {
    const it = item('rich-fill-blank', { blanks: [{ id: 'b1', answer_type: 'dropdown' }, { id: 'b2', answer_type: 'dropdown' }] })
    expect(hasResponse(it, [{ id: 'b1', value: 'x', type: 'Text' }])).toBe(false)
    expect(hasResponse(it, [{ id: 'b1', value: 'x' }, { id: 'b2', value: 'y' }])).toBe(true)
  })

  it('数値・記述は空白だけなら未回答', () => {
    expect(hasResponse(item('numeric'), '  ')).toBe(false)
    expect(hasResponse(item('numeric'), '0')).toBe(true)
    expect(hasResponse(item('essay'), '<p>答え</p>')).toBe(true)
  })

  it('ホットスポットは点があれば回答済み', () => {
    expect(hasResponse(item('hot-spot'), {} as never)).toBe(false)
    expect(hasResponse(item('hot-spot'), { x: 0.2, y: 0.4 })).toBe(true)
    expect(hasResponse(item('hot-spot'), [])).toBe(false)
  })
})

describe('回答の更新', () => {
  it('複数選択は選ぶ・外すを繰り返せる', () => {
    let v = toggleMulti(null, 'a')
    v = toggleMulti(v, 'b')
    expect(v).toEqual(['a', 'b'])
    expect(toggleMulti(v, 'a')).toEqual(['b'])
  })

  it('並べ替えは端では動かない', () => {
    expect(moveOrdering(['a', 'b', 'c'], 0, -1)).toEqual(['a', 'b', 'c'])
    expect(moveOrdering(['a', 'b', 'c'], 2, 1)).toEqual(['a', 'b', 'c'])
    expect(moveOrdering(['a', 'b', 'c'], 1, -1)).toEqual(['b', 'a', 'c'])
    expect(moveOrdering(['a', 'b', 'c'], 0, 1)).toEqual(['b', 'a', 'c'])
  })

  it('穴埋めは同じ空欄を差し替え、空文字は外す（type は Text）', () => {
    let v = setBlank([], 'b1', 'x')
    v = setBlank(v, 'b2', 'y')
    v = setBlank(v, 'b1', 'z')
    expect(v).toEqual([{ id: 'b2', value: 'y', type: 'Text' }, { id: 'b1', value: 'z', type: 'Text' }])
    expect(blankValue(v, 'b1')).toBe('z')
    expect(setBlank(v, 'b1', '')).toEqual([{ id: 'b2', value: 'y', type: 'Text' }])
    expect(blankValue(null, 'b1')).toBe('')
  })

  it('組み合わせは質問ごとに答えを持ち、空なら外す', () => {
    let v = setMatch({}, 'q1', 'x')
    v = setMatch(v, 'q2', 'y')
    expect(v).toEqual({ q1: 'x', q2: 'y' })
    expect(setMatch(v, 'q1', '')).toEqual({ q2: 'y' })
  })

  it('カテゴリ分けは移すと元のカテゴリから外れる', () => {
    const order = ['c1', 'c2']
    let v = setCategory(null, order, 'd1', 'c1')
    v = setCategory(v, order, 'd2', 'c1')
    expect(v).toEqual([{ id: 'c1', value: ['d1', 'd2'], type: 'ArrayText' }, { id: 'c2', value: [], type: 'ArrayText' }])
    v = setCategory(v, order, 'd1', 'c2')
    expect(v).toEqual([{ id: 'c1', value: ['d2'], type: 'ArrayText' }, { id: 'c2', value: ['d1'], type: 'ArrayText' }])
    expect(categoryOf(v, 'd1')).toBe('c2')
    expect(categoryOf(v, 'zzz')).toBe('')
    expect(setCategory(v, order, 'd1', null)[1].value).toEqual([])
  })

  it('ホットスポット：点が1つの設定は {x,y}、複数は配列で上限まで', () => {
    const p1 = { x: 0.1, y: 0.2 }
    const p2 = { x: 0.5, y: 0.5 }
    const p3 = { x: 0.9, y: 0.9 }
    expect(addHotspotPoint(null, p1, undefined)).toEqual(p1)
    expect(addHotspotPoint(p1, p2, 1)).toEqual(p2)
    const two = addHotspotPoint(addHotspotPoint(null, p1, 2), p2, 2)
    expect(two).toEqual([p1, p2])
    expect(addHotspotPoint(two, p3, 2)).toEqual([p2, p3])
    expect(hotspotPoints(p1)).toEqual([p1])
    expect(hotspotPoints([p1, p2])).toHaveLength(2)
    expect(hotspotPoints({} as never)).toEqual([])
  })

  it('記述式は HTML の段落にして送り、再開時は文字に戻せる', () => {
    expect(textToHtml('一行目\n二行目')).toBe('<p>一行目</p><p>二行目</p>')
    expect(textToHtml('a < b & c')).toBe('<p>a &lt; b &amp; c</p>')
    expect(textToHtml('  ')).toBe('')
    expect(htmlToText('<p>一行目</p><p>二行目</p>')).toBe('一行目\n二行目')
    expect(htmlToText(textToHtml('a < b & c'))).toBe('a < b & c')
  })

  it('入力した文章は、空行・空白・記号を含めて元に戻る', () => {
    for (const t of ['a', 'a\nb', 'a\n\nb', '\na', 'a\n', '  字下げ', '<b>そのまま</b> &amp; &nbsp;', 'x<y']) {
      expect(htmlToText(textToHtml(t))).toBe(t)
    }
  })

  it('Canvasで書いた答えの改行を残し、太字などの印や文字参照を文字として出さない', () => {
    expect(htmlToText('<p>1行目<br>2行目</p>')).toBe('1行目\n2行目')
    expect(htmlToText('<p>A&nbsp;と <strong>B</strong></p>')).toBe('A と B')
    expect(htmlToText('<p style="x">C &quot;D&quot; &#39;E&#39;</p>\n<p>F</p>')).toBe('C "D" \'E\'\nF')
    expect(htmlToText('<ul>\n<li>一</li>\n<li>二</li>\n</ul>')).toBe('一\n二')
    expect(htmlToText('<div><p>a</p></div><p>b</p>')).toBe('a\nb')
    expect(htmlToText('前<p>後</p>')).toBe('前\n後')
    expect(htmlToText('a &lt; b')).toBe('a < b')
  })

  it('書き直すと消える書式があるかを見分ける', () => {
    expect(hasFormatting('<p>a</p><p><br></p>')).toBe(false)
    expect(hasFormatting('<p>a <strong>b</strong></p>')).toBe(true)
    expect(hasFormatting('<p><img src="x"></p>')).toBe(true)
  })
})

describe('送信本文', () => {
  const s1 = session(item('choice', {}, '40'), 1)
  const s2 = session(item('numeric', {}, '41'), 2)

  it('提出の本文はキャメルケースで、position 順・submission_source 付き', () => {
    const e2 = makeEntry(s2, '3.14', { now: 1000 })
    const e1 = makeEntry(s1, 'choice-id', { now: 2000 })
    const body = buildSubmitBody([e2, e1], 'abc-123')
    expect(body.submission_source).toBe('browser_session_id:abc-123')
    expect(body.session_item_responses.map((r) => r.position)).toEqual([1, 2])
    expect(body.session_item_responses[0]).toEqual({
      position: 1,
      itemId: '40',
      userResponse: { value: 'choice-id' },
      clientTimestamp: 2000,
    })
  })

  it('実測の形：quizSessionId と id が付き、clientTimestamp は全問同じ値', () => {
    const e2 = makeEntry(s2, '3.14', { now: 1000 })
    const e1 = makeEntry(s1, 'choice-id', { now: 2000, properties: { a: 1 } })
    const body = buildSubmitBody([e2, e1], 'abc', { quizSessionId: '777', now: 5000 })
    expect(body.session_item_responses).toEqual([
      { position: 1, itemId: '40', userResponse: { value: 'choice-id', properties: { a: 1 } }, clientTimestamp: 5000, quizSessionId: '777', id: '777_1' },
      { position: 2, itemId: '41', userResponse: { value: '3.14' }, clientTimestamp: 5000, quizSessionId: '777', id: '777_2' },
    ])
    expect(buildSubmitBody([makeEntry(s1, 'x', { invalid: true })], 'a').session_item_responses[0].invalid).toBe(true)
  })

  it('1問ずつの「次へ」は sessionItemResponse、回答なしなら空本文', () => {
    const e = makeEntry(s1, 'x', { now: 1 })
    expect(buildSingleResponseBody(e)).toEqual({
      sessionItemResponse: { itemId: '40', position: 1, userResponse: { value: 'x', properties: {} }, largeFormatResponse: null },
    })
    expect(buildSingleResponseBody(null)).toEqual({})
  })

  it('本文にトークンらしい項目を含めない', () => {
    const body = JSON.stringify(buildSubmitBody([makeEntry(s1, 'x')], 'id'))
    expect(body).not.toMatch(/token|authorization|secret/i)
  })
})

describe('unansweredNumbers', () => {
  const items = [
    session(item('choice', {}, '1'), 1),
    session(item('no-interaction', {}, '2'), 2),
    session(item('essay', {}, '3'), 3, { required: true }),
    session(item('numeric', {}, '4'), 4),
  ]

  it('回答欄のない問題は数えず、未回答の番号を昇順で返す', () => {
    const e = [makeEntry(items[0], 'a')]
    expect(unansweredNumbers(items, e)).toEqual([3, 4])
    expect(unansweredNumbers(items, e, { onlyRequired: true })).toEqual([3])
    expect(unansweredNumbers(items, [...e, makeEntry(items[2], '<p>x</p>'), makeEntry(items[3], '1')])).toEqual([])
  })
})
