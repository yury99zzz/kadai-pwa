import type { Course } from './api'
import { recall } from './cache'

const system = matchMedia('(prefers-color-scheme: light)')

export function appearance() {
  try { return localStorage.getItem('appearance') ?? 'dark' } catch { return 'dark' }
}

function render(value: string) {
  const light = value === 'light' || (value === 'system' && system.matches)
  document.documentElement.dataset.theme = light ? 'light' : 'dark'
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', light ? '#f7f7f8' : '#000000')
}

export function applyAppearance(value: string) {
  render(value)
  try { localStorage.setItem('appearance', value) } catch { /* 保存できない場合も画面には反映する */ }
}

render(appearance())
system.addEventListener('change', () => render(appearance()))

// 履修科目の ID 順に色を割り当てる。読み込み前は ID で決める。
export function courseColor(id: number) {
  const courses = recall<Course[]>('courses') ?? []
  const index = courses.filter(course => course.id < id).length
  const slot = courses.some(course => course.id === id) ? index : Math.abs(id)
  return `var(--course-${slot % 6})`
}

export const courseTint = (id: number) => `color-mix(in srgb, ${courseColor(id)} 14%, transparent)`
