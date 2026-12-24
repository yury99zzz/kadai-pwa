import { describe, expect, it } from 'vitest'

import { linkGlyphs, type Run } from './glyphs'

const run = (s: string, x = 0, y = 0, keys: string[] = []): Run => ({ gs: [...s].map((c, i) => ({ c, x: x + i * 10, y, w: 10, h: 10 })), keys, look: {}, size: 10 })
const said = (l: ReturnType<typeof linkGlyphs>) => l.map((k) => k.to.gs.slice(k.i, k.i + k.n).map((g) => g.c).join(''))

describe('文字を結ぶ', () => {
  it('長く一致する言葉は、ばらさずに結ぶ', () => {
    expect(said(linkGlyphs([run('次は線形代数。')], [run('線形代数Ⅱ')]))).toEqual(['線形代数'])
  })
  it('同じ文字が複数ある時は近いほうと結び、1つを2回使わない', () => {
    const from = [run('の', 200), run('の', 20)]
    const l = linkGlyphs(from, [run('の', 0), run('の', 10)])
    expect(l).toHaveLength(2)
    expect(l[0].from).toBe(from[1])
    expect(l[1].from).toBe(from[0])
  })
  it('同じ物の中の文字を、近くの別の物より先に結ぶ', () => {
    const mine = run('39号館101', 300, 300, ['r:a'])
    const l = linkGlyphs([run('39号館101', 0, 0, ['r:b']), mine], [run('39号館101', 0, 0, ['r:a'])])
    expect(l[0].from).toBe(mine)
  })
  it('遠すぎる1文字は結ばない', () => {
    expect(linkGlyphs([run('学', 0, 900)], [run('学')])).toEqual([])
  })
})
