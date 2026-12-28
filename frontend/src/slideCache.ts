import type { Material } from './api'
import { isSlidePdf, OLD_SLIDE_STATE_KEY, SLIDE_STATE_KEY, type SlideDeck } from './slideState'

const OWNER = 'kadai.slides.owner'
const CACHE = 'kadai-slides-v1'
const LIMIT = 200 * 1024 * 1024
let generation = 0
let pending = Promise.resolve()

export function lessonLocked(file: Material) {
  return file.locked && !(isSlidePdf(file) && file.backup_id)
}

export function slideDeck(courseId: number, file: Material): SlideDeck {
  const pdf = isSlidePdf(file)
  return {
    courseId, fileId: file.id, name: file.name, pdf,
    backupId: pdf ? file.backup_id ?? undefined : undefined,
    version: JSON.stringify([file.updated_at, file.size, pdf, pdf ? file.backup_id ?? null : null, file.name]),
  }
}

export function clearSlides() {
  generation++
  try {
    for (const key of [OWNER, SLIDE_STATE_KEY, OLD_SLIDE_STATE_KEY]) localStorage.removeItem(key)
  } catch { /* 保存できない環境でも終了する */ }
  pending = pending.then(async () => { await caches.delete(CACHE) }).catch(() => {})
  return pending
}

export function setSlideOwner(id: number) {
  try {
    const previous = localStorage.getItem(OWNER)
    if (previous && previous !== String(id)) void clearSlides()
    localStorage.setItem(OWNER, String(id))
  } catch { /* 保存できない場合は通信で開く */ }
}

// 通信中にログアウトしても、古い画面から保存し直さない。
export async function slideCache(deck: SlideDeck, limit = LIMIT) {
  const epoch = generation
  try {
    const owner = localStorage.getItem(OWNER)
    if (!owner) return
    await pending
    const cache = await caches.open(CACHE)
    const key = new URL(`/__slides/${owner}/${deck.courseId}/${deck.fileId}`, location.origin).href
    const active = () => generation === epoch && localStorage.getItem(OWNER) === owner
    const hit = await cache.match(key)
    const matches = hit?.headers.get('version') === encodeURIComponent(deck.version ?? '')
    const blob = matches ? await hit?.blob() : undefined
    if (!active()) return
    return {
      blob,
      save(data?: Blob) {
        pending = pending.then(async () => {
          if (!active()) return
          await cache.delete(key)
          if (!data || !deck.version || data.size > limit) return
          // Cache Storage の登録順に、古いものから空きを作る。
          const keys = await cache.keys()
          const sizes = await Promise.all(keys.map(async k => Number((await cache.match(k))?.headers.get('bytes') ?? 0)))
          let total = sizes.reduce((sum, n) => sum + n, data.size)
          for (let i = 0; total > limit && i < keys.length; i++) {
            await cache.delete(keys[i])
            total -= sizes[i]
          }
          if (active()) await cache.put(key, new Response(data, { headers: {
            version: encodeURIComponent(deck.version), bytes: String(data.size),
          } }))
        }).catch(() => {})
        return pending
      },
    }
  } catch { return }
}
