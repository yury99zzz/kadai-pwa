import { describe, expect, it } from 'vitest'
import { isSafeUrl } from './sanitize'

describe('URL protocol validation', () => {
  it('rejects executable URLs and control character evasions', () => {
    for (const value of ['javascript:alert(1)', 'java\nscript:alert(1)', 'java\tscript:alert(1)', 'data:text/html,x', 'vbscript:x', 'file:///tmp/x']) {
      expect(isSafeUrl(value)).toBe(false)
      expect(isSafeUrl(value, true)).toBe(false)
    }
  })
  it('keeps web links, relative files and contact links with separate image rules', () => {
    for (const value of ['/courses/1/files/2', '#section', 'https://nu.instructure.com/x']) expect(isSafeUrl(value, true)).toBe(true)
    expect(isSafeUrl('mailto:test@example.com')).toBe(true)
    expect(isSafeUrl('mailto:test@example.com', true)).toBe(false)
  })
})
