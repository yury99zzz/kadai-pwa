import { describe, expect, it } from 'vitest'
import { formatPatchDate, patchIdFromHash } from './patchNotes'

describe('patch notes helpers', () => {
  it('formats dates in Japanese', () => {
    expect(formatPatchDate('2026-12-03')).toBe('2026年12月3日')
    expect(formatPatchDate('2026-11-30')).toBe('2026年11月30日')
    expect(formatPatchDate('不明')).toBe('不明')
  })
  it('reads the patch id from the notification link hash', () => {
    expect(patchIdFromHash('#2026-12-03')).toBe('2026-12-03')
    expect(patchIdFromHash('')).toBe('')
    expect(patchIdFromHash('#%E0%A4%A')).toBe('')   // 壊れたリンクでも落ちない
  })
})
