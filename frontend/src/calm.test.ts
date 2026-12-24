import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import { calm, hold, release } from './calm'

let loading = false
beforeEach(() => {
  loading = false
  vi.useFakeTimers()
  vi.stubGlobal('document', { querySelector: () => (loading ? {} : null) })
})
afterEach(() => {
  release()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
const watch = () => {
  const done = vi.fn()
  void calm().then(done)
  return done
}
const tick = () => vi.advanceTimersByTimeAsync(0)

test('動いていなければ、すぐ反映する', async () => {
  const done = watch()
  await tick()
  expect(done).toHaveBeenCalled()
})

test('動いている間は待ち、終わったら反映する', async () => {
  hold(500)
  const done = watch()
  await tick()
  expect(done).not.toHaveBeenCalled()
  release()
  await tick()
  expect(done).toHaveBeenCalled()
})

test('終わりの知らせが来なくても、待ち続けない', async () => {
  hold(500)
  const done = watch()
  await vi.advanceTimersByTimeAsync(501)
  expect(done).toHaveBeenCalled()
})

test('読み込み中の画面では待たせない', async () => {
  hold(500)
  loading = true
  const done = watch()
  await tick()
  expect(done).toHaveBeenCalled()
})
