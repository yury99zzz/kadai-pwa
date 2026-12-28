import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { lessonLocked, clearSlides, setSlideOwner, slideCache, slideDeck } from './slideCache'
import { readSlideState, writeSlideState, SLIDE_STATE_KEY } from './slideState'

const file = { id: 7, name: '講義.pptx', size: 42, updated_at: null, locked: false, content_type: null }
const deck = slideDeck(1, file)
const data = new Blob(['abc'])

beforeEach(() => {
  const items = new Map<string, Response>()
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  })
  vi.stubGlobal('location', { origin: 'https://example.org' })
  vi.stubGlobal('caches', {
    open: async () => ({
      match: async (key: string) => items.get(key)?.clone(),
      keys: async () => Array.from(items.keys()),
      delete: async (key: string) => items.delete(key),
      put: async (key: string, value: Response) => items.set(key, value),
    }),
    delete: async () => items.clear(),
  })
  setSlideOwner(1)
})
afterEach(() => { vi.unstubAllGlobals() })

it('ロック中はバックアップのある PDF だけを許可する', () => {
  const locked = { ...file, locked: true, backup_id: 3 }
  expect(lessonLocked(locked)).toBe(true)
  expect(lessonLocked({ ...locked, name: '資料.pdf' })).toBe(false)
  expect(lessonLocked({ ...locked, name: '資料.pdf', backup_id: null })).toBe(true)
})

it('再読み込み後も同じ版だけを使う', async () => {
  await (await slideCache(deck))?.save(data)
  const raw = writeSlideState(null, '本', { open: true, pages: {}, deck })
  const restored = readSlideState(raw, null, '本').deck!
  expect(await (await slideCache(restored))?.blob?.text()).toBe('abc')
  for (const change of [{ size: 43 }, { updated_at: '2026-01-01' }, { name: '講義.pdf' }]) {
    expect((await slideCache(slideDeck(1, { ...file, ...change })))?.blob).toBeUndefined()
  }
  await (await slideCache(deck))?.save()
  expect((await slideCache(deck))?.blob).toBeUndefined()
})

it('上限を超えると古い順に削除し、単体で超える資料は保存しない', async () => {
  const next = { ...deck, fileId: 8 }
  await (await slideCache(deck, 5))?.save(data)
  await (await slideCache(next, 5))?.save(data)
  await (await slideCache(deck, 5))?.save(new Blob(['123456']))
  expect((await slideCache(deck))?.blob).toBeUndefined()
  expect((await slideCache(next))?.blob?.size).toBe(3)
})

it('別アカウントへの切り替えとログアウトで消し、通信中の保存も止める', async () => {
  const old = await slideCache(deck)
  await old?.save(data)
  localStorage.setItem(SLIDE_STATE_KEY, '記録')
  setSlideOwner(2)
  expect(localStorage.getItem(SLIDE_STATE_KEY)).toBeNull()
  expect((await slideCache(deck))?.blob).toBeUndefined()
  await clearSlides()
  setSlideOwner(1)
  await old?.save(data)
  expect((await slideCache(deck))?.blob).toBeUndefined()
})
