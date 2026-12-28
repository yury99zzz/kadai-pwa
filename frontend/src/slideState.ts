// 教科書の上に重ねて見るスライドの記憶。
// - どの資料を出しているかは、本（PDF）ごと。別の教科書を開いた時に、関係のないスライドを出さない
// - 何枚目かは、資料ごと。別の資料に切り替えて戻っても、続きから見られる

export type SlideDeck = { courseId: number; fileId: number; name: string; pdf?: boolean; backupId?: number; version?: string }

export type SlideState = {
  open: boolean
  deck: SlideDeck | null
  pages: Record<string, number>
}

type BookSlides = { open: boolean; deck: SlideDeck | null }
type Store = { books: Record<string, BookSlides>; pages: Record<string, number> }

export const SLIDE_STATE_KEY = 'kadai.slides.v2'
// 以前は、全部の PDF で1つだけ覚えていた。更新後に最初に開いた教科書が引き継ぐ
export const OLD_SLIDE_STATE_KEY = 'kadai.slides.v1'
const MAX_ENTRIES = 50

export const emptySlideState: SlideState = { open: false, deck: null, pages: {} }

function isPositiveInt(v: unknown): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= 1
}

function parseObject(raw: string | null): Record<string, unknown> | null {
  if (!raw) return null
  try {
    const v = JSON.parse(raw) as unknown
    return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null
  } catch {
    return null
  }
}

function parseBook(v: unknown): BookSlides {
  const o = (v && typeof v === 'object' ? v : {}) as Record<string, unknown>
  const d = o.deck as Partial<SlideDeck> | null | undefined
  const deck =
    d && isPositiveInt(d.courseId) && isPositiveInt(d.fileId) && typeof d.name === 'string'
      ? {
          courseId: d.courseId,
          fileId: d.fileId,
          name: d.name,
          ...(typeof d.version === 'string' ? { version: d.version } : {}),
          ...(d.pdf === true ? { pdf: true, ...(isPositiveInt(d.backupId) ? { backupId: d.backupId } : {}) } : {}),
        }
      : null
  return { open: o.open === true && deck !== null, deck }
}

function parsePages(v: unknown): Record<string, number> {
  const pages: Record<string, number> = {}
  if (v && typeof v === 'object') for (const [k, p] of Object.entries(v)) if (isPositiveInt(p)) pages[k] = p
  return pages
}

function parseStore(raw: string | null): Store {
  const v = parseObject(raw)
  const books: Store['books'] = {}
  if (v?.books && typeof v.books === 'object') for (const [k, b] of Object.entries(v.books)) books[k] = parseBook(b)
  return { books, pages: parsePages(v?.pages) }
}

export function readSlideState(raw: string | null, oldRaw: string | null, book: string): SlideState {
  const store = parseStore(raw)
  if (store.books[book]) return { ...store.books[book], pages: store.pages }
  const old = book.startsWith('textbook:') ? parseObject(oldRaw) : null
  if (old) return { ...parseBook(old), pages: { ...parsePages(old.pages), ...store.pages } }
  return { ...emptySlideState, pages: store.pages }
}

// 古い記録から捨てる（たまり続けないように）
function newest<T>(all: Record<string, T>): Record<string, T> {
  return Object.fromEntries(Object.entries(all).slice(-MAX_ENTRIES))
}

export function writeSlideState(raw: string | null, book: string, state: SlideState): string {
  const { books, pages } = parseStore(raw)
  delete books[book]
  books[book] = { open: state.open, deck: state.deck }
  return JSON.stringify({ books: newest(books), pages: newest({ ...pages, ...state.pages }) })
}

function storageKey(book: string) {
  const owner = /^book\.(\d+-\d+)\./.exec(book)?.[1]
  return owner ? SLIDE_STATE_KEY + '.' + owner : SLIDE_STATE_KEY
}

export function loadSlideState(book: string): SlideState {
  try {
    const s = window.localStorage
    return readSlideState(s.getItem(storageKey(book)), s.getItem(OLD_SLIDE_STATE_KEY), book)
  } catch {
    return emptySlideState
  }
}

export function saveSlideState(book: string, state: SlideState): void {
  try {
    const s = window.localStorage
    s.setItem(storageKey(book), writeSlideState(s.getItem(storageKey(book)), book, state))
    if (book.startsWith('textbook:')) s.removeItem(OLD_SLIDE_STATE_KEY)
  } catch {
    // 保存できない端末（プライベートモードなど）でも、その場の表示は続ける
  }
}

// 枚数の範囲に収める（資料が差し替わって枚数が減った時も壊れない）
export function clampPage(page: number | undefined, total: number): number {
  if (!page || !Number.isFinite(page)) return 1
  return Math.min(Math.max(1, Math.round(page)), Math.max(1, total))
}

// 打ち込んだ枚数。全角も読む。空・文字・0 は null（動かさない）
export function parsePageInput(text: string): number | null {
  const half = text.replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0)).trim()
  return /^\d+$/.test(half) && Number(half) >= 1 ? Number(half) : null
}

export function pickDeck(state: SlideState, deck: SlideDeck): SlideState {
  return { ...state, deck, open: true }
}

export function setSlidePage(state: SlideState, fileId: number, page: number): SlideState {
  if (state.pages[String(fileId)] === page) return state
  return { ...state, pages: { ...state.pages, [String(fileId)]: page } }
}

// 一覧から、PDF とパワーポイントを選ぶ。
// 先生が付けた項目名には拡張子がないことがあるので、それも候補に入れる（違えばサーバーが断る）
export function isSlidePdf(file: { name: string; content_type?: string | null }): boolean {
  return /\.pdf$/i.test(file.name) || file.content_type?.split(';')[0].trim().toLowerCase() === 'application/pdf'
}

export function isSlideFileName(name: string): boolean {
  return /\.(pdf|pptx|ppt|pptm|ppsx)$/i.test(name) || !/\.[a-z][a-z0-9]{1,4}$/i.test(name)
}

// 最初に選んでおくコース。英語の教科書なら英語の授業、なければ先頭（今のQ）
export function guessCourse<T extends { name: string }>(bookName: string, courses: T[]): T | undefined {
  const english = /英語|english/i
  const isEnglish = english.test(bookName) || /^[\x20-\x7e]+$/.test(bookName)
  return (isEnglish ? courses.find((c) => english.test(c.name)) : undefined) ?? courses[0]
}

// スライドの大きさ。ふつうは枠に全部入れる。「大きく」では、縦に余りがあれば横にはみ出しても広げる（2倍まで）
export function slideScale(base: { w: number; h: number }, box: { w: number; h: number }, large: boolean): number {
  const byWidth = box.w / base.w
  const byHeight = box.h / base.h
  return Math.min(byHeight, large ? byWidth * 2 : byWidth)
}
