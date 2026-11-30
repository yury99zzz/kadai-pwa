import { describe, expect, it } from 'vitest'

import { clearDraft, draftConflicts, initialEntries, loadDraft, saveDraft, unsupportedItems } from './takeSupport'
import { makeEntry } from './response'
import type { SessionItem } from './types'

const si = (slug: string, position: number, id = String(position)): SessionItem => ({
  position,
  question_number: position,
  item: { id, item_body: '', interaction_type: { slug }, interaction_data: {} },
})

function memory() {
  const m = new Map<string, string>()
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k), m }
}

describe('unsupportedItems', () => {
  it('ファイル提出と未知の形式は未対応。穴埋めなどは対応', () => {
    const items = [si('rich-fill-blank', 1), si('file-upload', 2), si('mystery', 3), si('hot-spot', 4), si('no-interaction', 5)]
    expect(unsupportedItems(items).map((s) => s.position)).toEqual([2, 3])
  })
})

describe('下書き', () => {
  it('保存して読み戻せる。別のセッションのものは読まない。消せる', () => {
    const st = memory()
    const s1 = si('choice', 1)
    saveDraft(st, '777', { 1: makeEntry(s1, 'c-1') }, [s1])
    expect(loadDraft(st, '777', [s1])).toEqual({ 1: 'c-1' })
    expect(loadDraft(st, '888')).toEqual({})
    expect(loadDraft(st, '777', [{ ...s1, stimulus: { body: 'changed' } }])).toEqual({})
    st.setItem('quizdraft:legacy', JSON.stringify({ 1: 'a' }))
    expect(loadDraft(st, 'legacy', [s1])).toEqual({})
    clearDraft(st, '777')
    expect(loadDraft(st, '777', [s1])).toEqual({})
  })

  it('壊れた下書きは空として扱う（例外にしない）', () => {
    const st = memory()
    st.setItem('quizdraft:1', '{broken')
    expect(loadDraft(st, '1')).toEqual({})
  })

  it('下書きにトークンらしい文字列を入れない（値だけを保存する）', () => {
    const st = memory()
    saveDraft(st, '777', { 1: makeEntry(si('choice', 1), 'c-1') }, [si('choice', 1)])
    expect([...st.m.values()].join('')).not.toMatch(/token|authorization/i)
  })
})

describe('initialEntries', () => {
  it('保存済みの答えに下書きを重ね、問題にない position は捨てる', () => {
    const items = [si('choice', 1), si('numeric', 2), si('essay', 3)]
    const resume = new Map<number, unknown>([
      [1, 'server-1'],
      [2, '1.5'],
      [9, 'ghost'],
    ])
    const e = initialEntries(items, resume, { 2: '2.5' }, 1000)
    expect(Object.keys(e).sort()).toEqual(['1', '2'])
    expect(e[1].userResponse.value).toBe('server-1')
    expect(e[2].userResponse.value).toBe('2.5')
    expect(draftConflicts(resume, { 2: '2.5' })).toBe(true)
    expect(draftConflicts(resume, { 2: '1.5' })).toBe(false)
  })
})
