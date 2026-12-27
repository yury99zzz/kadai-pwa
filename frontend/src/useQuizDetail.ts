import { useEffect, useState } from 'react'
import { api, type AssignmentDetail, type QuizInfo, type MySubmission } from './api'
import { onClear, readCache, writeCache } from './cache'

type Saved = { revision: string; info: QuizInfo; sub: MySubmission | null; fetched: number }
let generation = 0
onClear(() => generation++)

export function closed(info: QuizInfo, now = Date.now()) {
  return (!info.attempts?.unlimited && info.attempts?.remaining === 0) ||
    (!!info.lock_at && Date.parse(info.lock_at) < now)
}

function reusable({ info, sub, fetched }: Saved, unlock: number, now: number) {
  if (fetched < unlock) return now < unlock && sub ? 'before' : null
  if (sub?.available && sub.graded && sub.score != null && closed(info, now)) return 'final'
  const opens = Date.parse(info.unlock_at ?? '')
  if (info.reason === 'locked' && now >= fetched && now - fetched < 3600000 &&
      !(fetched < opens && opens <= now)) return 'locked'
  return null
}

export function useQuizDetail(item: AssignmentDetail | null) {
  const [data, setData] = useState<{ revision: string; info: QuizInfo | null; sub: MySubmission | null
    failed: boolean; error: string | null; fixed: boolean }>()
  const [refresh, setRefresh] = useState(0)
  const revision = item && JSON.stringify([item.id, item.title, item.description, item.unlock_at, item.due_at,
    item.canvas_updated_at, item.type, item.quiz_kind, item.quiz_version])
  useEffect(() => {
    if (!item || !revision) return
    const key = 'quiz.' + item.id
    const saved = item.quiz_kind && readCache<Saved>(key)
    const unlock = Date.parse(item.unlock_at ?? '')
    const now = Date.now()
    const reuse = saved && saved.revision === revision && reusable(saved, unlock, now)
    const cached = reuse && saved ? saved : null
    let alive = true
    const current = generation
    setData(undefined)
    async function load(a: AssignmentDetail, rev: string) {
      let failed = false
      let error: string | null = null
      const [info, sub] = await Promise.all([
        cached?.info ?? (a.quiz_kind ? api.quizInfo(a.id, !!saved || refresh > 0).catch(() => { failed = true; return null }) : null),
        cached?.sub ?? (a.type === 'assignment' || a.type === 'quiz' ? api.mySubmission(a.id).catch(e => {
          error = e instanceof Error ? e.message : '読み込めませんでした'
          return null
        }) : null),
      ])
      if (!alive || generation !== current) return
      const entry = info && { revision: rev, info, sub, fetched: cached?.fetched ?? now }
      const kind = entry && reusable(entry, unlock, Date.now())
      if (entry && kind) writeCache(key, { ...entry, sub: kind === 'locked' ? null : sub })
      else if (saved) writeCache(key, null)
      setData({ revision: rev, info, sub, failed, error, fixed: kind === 'final' })
    }
    void load(item, revision)
    return () => { alive = false }
  }, [revision, refresh, item?.done])
  return {
    data: data?.revision === revision ? data : undefined,
    reload: () => { if (item) writeCache('quiz.' + item.id, null); setRefresh(n => n + 1) },
  }
}
