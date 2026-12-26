import { expect, test } from 'vitest'

import { setupSteps } from './SetupCard'

test('通知の許可だけを出し、済んだら印を付ける（Canvas の連携は先に済んでいる）', () => {
  expect(setupSteps({ push_count: 0 }).map((s) => [s.to, s.done])).toEqual([['/settings/notify', false]])
  expect(setupSteps({ push_count: 1 })[0].done).toBe(true)
})
