import { useEffect, useState } from 'react'

import { api, type Assignment, type CalendarDay, type Course, type LatestMaterial } from './api'
import { readCache, recall, remember, writeCache } from './cache'
import { addDays, mondayOf, todayJst } from './calendarDates'
import { warmUp } from './motion'

/** 前に読んだ分をすぐ返し、取れたら置き換える。まだ分からない間は undefined、取れなければ前の分か null */
function useKept<T>(key: string, get: () => Promise<T>): T | null | undefined {
  const [v, setV] = useState<T | null | undefined>(() => recall<T>(key) ?? undefined)
  useEffect(() => {
    let alive = true
    get()
      .then((x) => {
        remember(key, x)
        if (alive) setV(x)
      })
      .catch(() => {
        if (alive) setV((x) => x ?? null)
      })
    return () => {
      alive = false
    }
    // 鍵が変わった時だけ読み直す
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return v
}

export function useLatest(): LatestMaterial[] | null | undefined {
  return useKept('latest', api.latestMaterials)
}

/** 未提出の課題（課題の一覧と同じもの） */
export function usePending(): Assignment[] | null {
  const kept = useKept('pending', async () => {
    const l = await api.assignments('pending')
    writeCache('pending', l)
    return l
  })
  return kept ?? readCache<Assignment[]>('pending')
}

/** 受講している授業だけを、今のQを先にして覚える */
export function keepCourses(cs: Course[]): Course[] {
  const mine = cs.filter((c) => c.selected).sort((a, b) => Number(b.is_current) - Number(a.is_current))
  remember('courses', mine)
  return mine
}

/** まだ手元にない分だけ、先に取って覚えておく。取れなくても、その画面を開いた時に取り直す */
function ahead<T>(key: string, get: () => Promise<T>, keep: (x: T) => void = (x) => remember(key, x)): void {
  if (recall(key) === null)
    void get()
      .then((x) => {
        if (recall(key) === null) keep(x)
      })
      .catch(() => undefined)
}

/** アプリを開いた時に、ほかのタブの最初の画面の分を先に取っておく（初めて移る時も、動きの途中で中身が入れ替わらない） */
export function Prefetch({ allowed }: { allowed: boolean }) {
  useLatest()
  useEffect(() => {
    const start = mondayOf(todayJst())
    const end = addDays(start, 6)
    api
      .calendar(start, end)
      .then((d) => remember('calendar', { [`${start}_${end}`]: d, ...recall<Record<string, CalendarDay[]>>('calendar') }))
      .catch(() => undefined)
    ahead('notices', api.classNotices)
    ahead<Course[]>('courses', api.courses, keepCourses)
    if (allowed) ahead('textbooks', api.textbooks)
    ahead('canvas-link', api.canvasLink)
    const t = window.setTimeout(warmUp, 300)
    return () => window.clearTimeout(t)
  }, [allowed])
  return null
}
