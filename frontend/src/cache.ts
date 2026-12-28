// 前回の内容をこの端末に残し、開いた時にすぐ出す（回線が遅い・圏外でも真っ白にしない）。
// 小テストの詳細は条件が変わるまで再利用できる。登録が外れた時・別の人に替わった時は全部消す。
//
// 残すのは、本人の課題の一覧と今日の予定、自分の設定、小テストの詳細。版が変わると形が変わりうるので、版ごとに分ける。
import { clearSlides } from './slideCache'

const PREFIX = 'kadai.cache.'
const VERSION = __BUILD_TIME__

export function readCache<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(PREFIX + key)
    if (!raw) return null
    const box = JSON.parse(raw) as { v?: string; data?: T }
    return box.v === VERSION && box.data !== undefined ? box.data : null
  } catch {
    return null
  }
}

export function writeCache(key: string, data: unknown): void {
  try {
    localStorage.setItem(PREFIX + key, JSON.stringify({ v: VERSION, data }))
  } catch {
    // 残せなくても（容量・プライベートブラウズ）、普段どおり取りに行くだけ
  }
}

// アプリを開いている間だけ覚えておく分（画面を移ってもすぐ描けるように）。端末には残さない
const kept = new Map<string, unknown>()
export const recall = <T>(key: string): T | null => (kept.get(key) as T | undefined) ?? null
export const remember = (key: string, data: unknown): void => void kept.set(key, data)

/** 各画面が自分で持っている控えも、一緒に消すための登録 */
const cleaners: (() => void)[] = []
export const onClear = (f: () => void): void => void cleaners.push(f)

export function clearCache() {
  const cleared = clearSlides()
  kept.clear()
  for (const f of cleaners) f()
  try {
    for (const k of Object.keys(localStorage)) if (k.startsWith(PREFIX)) localStorage.removeItem(k)
  } catch {
    // 使えない環境では残ってもいない
  }
  return cleared
}
