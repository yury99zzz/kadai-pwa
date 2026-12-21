import { expect, test } from 'vitest'

import type { CanvasLink } from './api'
import { setupSteps } from './SetupCard'

const link = (v: Partial<CanvasLink>) => ({ available: true, linked: false, ...v }) as CanvasLink

test('コース・通知・連携の順に出し、済んだものに印を付ける', () => {
  const steps = setupSteps({ course_count: 3, push_count: 0 }, link({}))
  expect(steps.map((s) => s.to)).toEqual(['/courses', '/settings/notify', '/settings/canvas'])
  expect(steps.map((s) => s.done)).toEqual([true, false, false])
})

test('連携が使えないサーバーでは、連携の段階を出さない', () => {
  expect(setupSteps({ course_count: 0, push_count: 1 }, link({ available: false }))).toHaveLength(2)
  expect(setupSteps({ course_count: 0, push_count: 1 }, null)).toHaveLength(2)
})
