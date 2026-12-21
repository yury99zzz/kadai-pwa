import { describe, expect, it } from 'vitest'

import {
  buildFileNames,
  isPdf,
  isStudentNumber,
  maxPhotos,
  parseSubmission,
  plainFileNames,
  toFullWidthNumber,
} from './submission'

const COURSE = '構造力学及び演習Ⅱ(3Q)'

describe('parseSubmission', () => {
  // 本番の構造力学の課題名（2026-09-29）
  it.each(Array.from({ length: 20 }, (_, i) => i + 1))('課題Ｎｏ．%i を課題として読む', (n) => {
    const title = `課題Ｎｏ．${toFullWidthNumber(n)}`
    expect(parseSubmission(COURSE, title, 'assignment')).toEqual({ kind: 'kadai', no: n })
  })

  it('第０２回授業内演習 を第2回の演習として読む', () => {
    expect(parseSubmission(COURSE, '第０２回授業内演習', 'assignment')).toEqual({
      kind: 'exercise',
      lecture: 2,
    })
  })

  it('半角や空白の揺れも読む', () => {
    expect(parseSubmission(COURSE, '第12回 授業内演習', 'assignment')).toEqual({
      kind: 'exercise',
      lecture: 12,
    })
    expect(parseSubmission(COURSE, '課題No.3', 'assignment')).toEqual({ kind: 'kadai', no: 3 })
  })

  it('クイズや別の形の課題名は対象外', () => {
    expect(parseSubmission(COURSE, '修正版　公式集確認テスト（3）②　２点で合格', 'quiz')).toBeNull()
    expect(parseSubmission(COURSE, '課題Ｎｏ．１', 'quiz')).toBeNull()
    expect(parseSubmission(COURSE, 'レポート課題', 'assignment')).toBeNull()
  })

  it('構造力学以外のコースは対象外', () => {
    expect(parseSubmission('測量学(3Q)', '課題Ｎｏ．１', 'assignment')).toBeNull()
  })
})

describe('buildFileNames', () => {
  it('演習が2枚以上なら1枚ごとに末尾のＮｏ．が変わる（ルールのPDFの例と同じ形）', () => {
    expect(buildFileNames('31356', { kind: 'exercise', lecture: 3 }, 2)).toEqual([
      '31356－第３回－Ｎｏ．１',
      '31356－第３回－Ｎｏ．２',
    ])
  })

  it('演習が1枚だけの時は末尾にＮｏ．を付けない（複数ページの時だけ何枚目かを付ける）', () => {
    expect(buildFileNames('31356', { kind: 'exercise', lecture: 3 }, 1)).toEqual(['31356－第３回'])
  })

  it('2桁の回数・枚数も全角', () => {
    expect(buildFileNames('31356', { kind: 'exercise', lecture: 12 }, 10)[9]).toBe(
      '31356－第１２回－Ｎｏ．１０',
    )
  })

  it('課題は課題番号で1ファイル', () => {
    expect(buildFileNames('31356', { kind: 'kadai', no: 3 }, 1)).toEqual(['31356－Ｎｏ．３'])
    expect(maxPhotos({ kind: 'kadai', no: 3 })).toBe(1)
  })
})

describe('isStudentNumber', () => {
  it('5桁の数字だけ', () => {
    expect(isStudentNumber('31356')).toBe(true)
    expect(isStudentNumber('3135')).toBe(false)
    expect(isStudentNumber('21B31356')).toBe(false)
    expect(isStudentNumber('３１３５６')).toBe(false)
  })
})

describe('fitPixels', () => {
  it('12MP（4032×3024）はそのまま', async () => {
    const { fitPixels } = await import('./pdf')
    expect(fitPixels(4032, 3024)).toEqual({ width: 4032, height: 3024 })
  })

  it('24MP・48MP は比率を保って上限に収める（切り取らない）', async () => {
    const { fitPixels } = await import('./pdf')
    for (const [w, h] of [
      [5712, 4284],
      [8064, 6048],
      [4284, 5712],
    ]) {
      const r = fitPixels(w, h)
      expect(r.width * r.height).toBeLessThanOrEqual(16_000_000)
      expect(Math.abs(r.width / r.height - w / h)).toBeLessThan(0.001)
    }
  })
})

describe('名前の決まりがない課題のファイル', () => {
  it('選んだファイルの名前をそのまま使い、同じ名前には番号を付ける', () => {
    expect(plainFileNames([{ name: 'レポート.pdf' }, { name: 'image.jpg' }, { name: 'image.jpg' }])).toEqual([
      'レポート',
      'image',
      'image（2）',
    ])
    expect(plainFileNames([{ name: '.pdf' }])).toEqual(['提出'])
  })
  it('PDFかどうかは、種類か拡張子で見る', () => {
    expect(isPdf({ name: 'a.PDF', type: '' })).toBe(true)
    expect(isPdf({ name: 'a', type: 'application/pdf' })).toBe(true)
    expect(isPdf({ name: 'a.jpg', type: 'image/jpeg' })).toBe(false)
  })
  it('決まった名前がない課題は20ファイルまで', () => {
    expect(maxPhotos(null)).toBe(20)
  })
})
