import { useEffect, useState } from 'react'

import { api, type Assignment, type LatestMaterial } from './api'
import { readCache, recall, remember, writeCache } from './cache'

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

/** アプリを開いた時に先に取っておく。授業や課題の詳細を開いた時に、最新の資料がすぐ出る */
export function Prefetch() {
  useLatest()
  return null
}
