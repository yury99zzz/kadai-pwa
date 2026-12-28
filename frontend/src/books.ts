import type { Textbook, TextbookAnswers } from './api'

export type Anchors = Record<number, number>
export type Span = [number, number]
export type BookMeta = {
  id: number
  pages: number
  size: number
  cover: string
  anchors: Anchors
  ranges: Record<number, Span>
  version: string
  answers?: TextbookAnswers
}
export const whole = 300

const oldTitles = new Map([
  ['Unlock 2 Listening & Speaking', 100],
  ['Unlock 2 Reading & Writing', 200],
  ['理工系学生のための基礎英語Ⅰ', 400],
])

export function legacyBookId(name: string, catalog: Pick<Textbook, 'name' | 'template_id' | 'lesson'>[]) {
  const title = name.replace(/\.pdf$/i, '')
  const lesson = /^やさしい基礎生物学 第(\d{1,2})回(?:（\d+月\d+日）)?$/.exec(title)
  return catalog.find(b => b.name === title || (lesson && b.lesson === Number(lesson[1])))?.template_id
    || oldTitles.get(title)
}

export function paper(page: number, labels: string[] | null, anchors: Anchors) {
  const start = Math.max(0, ...Object.keys(anchors).map(Number).filter(n => n <= page))
  return start ? String(anchors[start] + page - start) : labels?.[page - 1]?.trim() || String(page)
}

export function validSpan([a, b]: Span, pages: number) {
  return Number.isInteger(a) && Number.isInteger(b) && a > 0 && a <= b && b <= pages
}

// A catalog read never loads PDF bytes. Each immutable file version has its own chunk keys.
function transact<T>(owner: string, write: boolean, run: (tx: IDBTransaction) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    if (!owner) throw Error('オンラインでログインし直してください')
    const req = indexedDB.open('stroke.books.' + owner, 1)
    req.onupgradeneeded = () => {
      for (const name of ['meta', 'files']) req.result.createObjectStore(name)
    }
    req.onerror = () => reject(req.error)
    req.onsuccess = () => {
      const db = req.result
      try {
        const tx = db.transaction(['meta', 'files'], write ? 'readwrite' : 'readonly')
        tx.onabort = () => reject(tx.error ?? Error('保存内容が変わりました。一覧を更新してください'))
        const result = run(tx)
        tx.oncomplete = () => resolve(result.result)
      } catch (e) { reject(e) }
      finally { db.close() }
    }
  })
}

export const listBooks = (owner: string) =>
  transact<BookMeta[]>(owner, false, tx => tx.objectStore('meta').getAll())

const chunkSize = 2 * 1024 * 1024
const chunks = (version: string) => IDBKeyRange.bound([version, 0], [version, Number.MAX_SAFE_INTEGER])

export async function readBook(owner: string, meta: BookMeta) {
  const parts = await transact<Blob[]>(owner, false, tx => {
    const check = tx.objectStore('meta').get(meta.id)
    check.onsuccess = () => { if (check.result?.version !== meta.version) tx.abort() }
    return tx.objectStore('files').getAll(chunks(meta.version))
  })
  // Blob parts are handles. Only the ranges requested by PDF.js are read into JS memory.
  const file = new File(parts, 'book.pdf', { type: 'application/pdf' })
  if (file.size !== meta.size) throw Error('保存データが不足しています。もう一度取り込んでください')
  return file
}

// Merge late responses with the latest settings, checking for replacement or deletion.
export function updateBook(owner: string, meta: BookMeta, patch: Partial<Pick<BookMeta, 'answers' | 'anchors' | 'ranges'>>) {
  return transact(owner, true, tx => {
    const store = tx.objectStore('meta')
    const check = store.get(meta.id)
    check.onsuccess = () => {
      if (check.result?.version !== meta.version) tx.abort()
      else store.put({ ...check.result, ...patch }, meta.id)
    }
    return check
  })
}

export async function commitBook(owner: string, meta: BookMeta, file: File, signal: AbortSignal, progress: (percent: number) => void) {
  // A File selected from disk may still refer to that path. Detach bytes in bounded chunks.
  // Publish only after all writes succeed and remove the previous version in that same transaction.
  const version = meta.version
  try {
    for (let start = 0; start < file.size; start += chunkSize) {
      signal.throwIfAborted()
      const bytes = await file.slice(start, start + chunkSize).arrayBuffer()
      if (bytes.byteLength !== Math.min(chunkSize, file.size - start)) throw Error('読み込みに失敗しました')
      await transact(owner, true, tx => tx.objectStore('files').put(new Blob([bytes]), [version, start]))
      progress(Math.floor(99 * (start + bytes.byteLength) / file.size))
    }
    signal.throwIfAborted()
    await transact(owner, true, tx => {
      const files = tx.objectStore('files')
      const count = files.count(chunks(version))
      count.onsuccess = () => { if (count.result !== Math.ceil(file.size / chunkSize)) tx.abort() }
      const store = tx.objectStore('meta')
      const old = store.get(meta.id)
      old.onsuccess = () => { if (old.result) files.delete(chunks(old.result.version)) }
      return store.put(meta, meta.id)
    })
  } catch (error) {
    await transact(owner, true, tx => tx.objectStore('files').delete(chunks(version))).catch(() => undefined)
    throw error
  }
}

export function removeBook(owner: string, id?: number) {
  return transact(owner, true, tx => {
    const files = tx.objectStore('files')
    const store = tx.objectStore('meta')
    if (id === undefined) {
      files.clear()
      return store.clear()
    }
    const old = store.get(id)
    old.onsuccess = () => { if (old.result) files.delete(chunks(old.result.version)) }
    return store.delete(id)
  })
}

export function resolveBook(items: BookMeta[], id: number) {
  const own = items.find(x => x.id === id)
  const full = items.find(x => x.id === whole)
  const span = full?.ranges[id]
  return own ? { meta: own, offset: 0, count: own.pages } :
    full && span && validSpan(span, full.pages) ? { meta: full, offset: span[0] - 1, count: span[1] - span[0] + 1 } : null
}
