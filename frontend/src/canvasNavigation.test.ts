import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { openCanvas } from './canvasNavigation'

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })
describe('Canvas navigation', () => {
  it('opens a fresh authenticated URL and detaches the opener', async () => {
    const tab = { opener: {}, location: { href: '' }, close: vi.fn() }
    vi.stubGlobal('window', { open: vi.fn(() => tab), location: { assign: vi.fn() } })
    const request = vi.spyOn(api,'canvasOpen').mockResolvedValue({url:'https://nu.instructure.com/session/opaque'})
    expect(await openCanvas('assignment:10','https://nu.instructure.com/courses/1/assignments/10')).toBeNull()
    expect(request).toHaveBeenCalledWith('assignment:10')
    expect(tab.opener).toBeNull()
    expect(tab.location.href).toBe('https://nu.instructure.com/session/opaque')
  })
  it('uses the current tab if popups are blocked, including fallback on authentication failure', async () => {
    const assign = vi.fn()
    vi.stubGlobal('window', { open: () => null, location: { assign } })
    vi.spyOn(api,'canvasOpen').mockRejectedValue(new Error('連携なし'))
    const canonical = 'https://nu.instructure.com/courses/1/assignments/10'
    expect(await openCanvas('assignment:10',canonical)).toContain('ログイン')
    expect(assign).toHaveBeenCalledWith(canonical)
  })
  it('closes an empty tab if neither authentication nor fallback is available', async () => {
    const tab = { opener: {}, location: { href: '' }, close: vi.fn() }
    vi.stubGlobal('window', { open: () => tab })
    vi.spyOn(api,'canvasOpen').mockRejectedValue(new Error('連携なし'))
    expect(await openCanvas('assignment:10',null)).toBe('連携なし')
    expect(tab.close).toHaveBeenCalledOnce()
  })
})
