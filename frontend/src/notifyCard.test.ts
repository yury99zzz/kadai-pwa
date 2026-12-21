import { expect, test } from 'vitest'

import { hiddenNow } from './NotifyCard'

const DAY = 24 * 60 * 60 * 1000

test('「あとで」で閉じたら3日間だけ隠す', () => {
  const at = 1_800_000_000_000
  expect(hiddenNow(null, at)).toBe(false)
  expect(hiddenNow(String(at), at + 2 * DAY)).toBe(true)
  expect(hiddenNow(String(at), at + 3 * DAY)).toBe(false)
  expect(hiddenNow('こわれた値', at)).toBe(false)
  expect(hiddenNow(String(at + DAY), at)).toBe(false) // 時計が戻った時に、ずっと隠れたままにしない
})
