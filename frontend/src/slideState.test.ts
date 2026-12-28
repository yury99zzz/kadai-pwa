import { describe, expect, it } from 'vitest'

import {
  clampPage,
  emptySlideState,
  guessCourse,
  isSlideFileName,
  isSlidePdf,
  parsePageInput,
  pickDeck,
  readSlideState,
  setSlidePage,
  slideScale,
  writeSlideState,
} from './slideState'

const deck = { courseId: 1, fileId: 7, name: 'a.pptx' }

describe('slideState', () => {
  it('拡張子のないPDFも再度開く時にバックアップの取得先を覚えている', () => {
    const state = pickDeck(emptySlideState, { ...deck, name: '講義', pdf: true, backupId: 42 })
    const raw = writeSlideState(null, 'textbook:A', state)
    expect(readSlideState(raw, null, 'textbook:A')).toEqual(state)
  })

  it('壊れた保存値は空に戻す', () => {
    expect(readSlideState(null, null, 'textbook:A')).toEqual(emptySlideState)
    expect(readSlideState('{oops', '[1]', 'textbook:A')).toEqual(emptySlideState)
    expect(readSlideState('{"books":{"textbook:A":{"open":true,"deck":{"courseId":"x"}}}}', null, 'textbook:A')).toEqual(
      emptySlideState,
    )
  })

  it('スライドは本ごと、枚数は資料ごとに覚える', () => {
    let s = pickDeck(emptySlideState, deck)
    s = setSlidePage(s, 7, 5)
    const raw = writeSlideState(null, 'textbook:A', s)
    expect(readSlideState(raw, null, 'textbook:A')).toEqual(s)
    // 別の本では勝手に開かない。同じ資料を選べば、枚数は続きから
    expect(readSlideState(raw, null, 'textbook:B')).toEqual({ open: false, deck: null, pages: { '7': 5 } })
  })

  it('ほかの本の記録を消さずに書き足す', () => {
    const a = writeSlideState(null, 'textbook:A', setSlidePage(pickDeck(emptySlideState, deck), 7, 5))
    const both = writeSlideState(a, 'textbook:B', setSlidePage(emptySlideState, 8, 2))
    expect(readSlideState(both, null, 'textbook:A')).toEqual({ open: true, deck, pages: { '7': 5, '8': 2 } })
  })

  it('以前の記録は教科書だけが引き継ぐ', () => {
    const old = JSON.stringify({ open: true, deck, pages: { '7': 5, '8': 0, '9': 2.5 } })
    expect(readSlideState(null, old, 'textbook:A')).toEqual({ open: true, deck, pages: { '7': 5 } })
    expect(readSlideState(null, old, 'material:3:x.pdf')).toEqual(emptySlideState)
  })

  it('枚数が減っても範囲に収める', () => {
    expect(clampPage(undefined, 10)).toBe(1)
    expect(clampPage(30, 10)).toBe(10)
    expect(clampPage(0, 10)).toBe(1)
    expect(clampPage(4, 10)).toBe(4)
  })

  it('空・文字・0 では動かさない。全角の数字は読む', () => {
    expect(parsePageInput('')).toBeNull()
    expect(parsePageInput('abc')).toBeNull()
    expect(parsePageInput('0')).toBeNull()
    expect(parsePageInput(' １２ ')).toBe(12)
  })

  it('同じページなら状態を作り直さない', () => {
    const s = setSlidePage(emptySlideState, 7, 3)
    expect(setSlidePage(s, 7, 3)).toBe(s)
  })

  it('PDF・パワーポイントと、拡張子のない項目名を候補にする', () => {
    expect(isSlideFileName('05 L8 Stars and Planet P3 & P4 2026Q4 Uploaded.pptx')).toBe(true)
    expect(isSlideFileName('x.PPT')).toBe(true)
    expect(isSlideFileName('第3回 スライド')).toBe(true)
    expect(isSlideFileName('Ver. 2026.12')).toBe(true)
    expect(isSlideFileName('x.PDF')).toBe(true)
    expect(isSlidePdf({ name: '資料', content_type: 'application/pdf; charset=binary' })).toBe(true)
    expect(isSlidePdf({ name: '授業.pptx' })).toBe(false)
    expect(isSlideFileName('x.docx')).toBe(false)
  })

  it('英語の教科書なら英語の授業を先に選ぶ', () => {
    const courses = [{ name: '土質力学(4Q)' }, { name: '基礎英語Ⅰ(4Q)' }]
    expect(guessCourse('English Reader', courses)).toBe(courses[1])
    expect(guessCourse('構造力学', courses)).toBe(courses[0])
    expect(guessCourse('English Reader', [courses[0]])).toBe(courses[0])
    expect(guessCourse('English Reader', [])).toBeUndefined()
  })

  it('ふつうは全体が入り、「大きく」は高さの余りまで（2倍まで）広げる', () => {
    const wide = { w: 960, h: 540 }
    expect(slideScale(wide, { w: 480, h: 1000 }, false)).toBe(0.5)
    expect(slideScale(wide, { w: 480, h: 1000 }, true)).toBe(1)
    expect(slideScale(wide, { w: 480, h: 405 }, true)).toBe(0.75)
    expect(slideScale(wide, { w: 960, h: 270 }, true)).toBe(0.5)
  })
})
