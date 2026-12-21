// 教科書の上に重ねて見るスライドの記憶（どの資料を開いたか・何枚目か・出しているか）。
// 閉じても、ページを開き直しても、前の続きから見られるよう端末に保存する。

export type SlideDeck = { courseId: number; fileId: number; name: string }

export type SlideState = {
  open: boolean
  deck: SlideDeck | null
  // 資料ごとに最後に見た枚数（別の資料に切り替えて戻っても続きから）
  pages: Record<string, number>
}

export const SLIDE_STATE_KEY = 'kadai.slides.v1'

export const emptySlideState: SlideState = { open: false, deck: null, pages: {} }

function isPositiveInt(v: unknown): v is number {
  return typeof v === 'number' && Number.isInteger(v) && v >= 1
}

export function parseSlideState(raw: string | null): SlideState {
  if (!raw) return emptySlideState
  try {
    const v = JSON.parse(raw) as Partial<SlideState> | null
    if (!v || typeof v !== 'object') return emptySlideState
    const d = v.deck as Partial<SlideDeck> | null | undefined
    const deck =
      d && isPositiveInt(d.courseId) && isPositiveInt(d.fileId) && typeof d.name === 'string'
        ? { courseId: d.courseId, fileId: d.fileId, name: d.name }
        : null
    const pages: Record<string, number> = {}
    if (v.pages && typeof v.pages === 'object') {
      for (const [k, p] of Object.entries(v.pages)) if (isPositiveInt(p)) pages[k] = p
    }
    return { open: v.open === true && deck !== null, deck, pages }
  } catch {
    return emptySlideState
  }
}

export function loadSlideState(): SlideState {
  try {
    return parseSlideState(window.localStorage.getItem(SLIDE_STATE_KEY))
  } catch {
    return emptySlideState
  }
}

export function saveSlideState(state: SlideState): void {
  try {
    window.localStorage.setItem(SLIDE_STATE_KEY, JSON.stringify(state))
  } catch {
    // 保存できない端末（プライベートモードなど）でも、その場の表示は続ける
  }
}

// 枚数の範囲に収める（資料が差し替わって枚数が減った時も壊れない）
export function clampPage(page: number | undefined, total: number): number {
  if (!page || !Number.isFinite(page)) return 1
  return Math.min(Math.max(1, Math.round(page)), Math.max(1, total))
}

export function pickDeck(state: SlideState, deck: SlideDeck): SlideState {
  return { ...state, deck, open: true }
}

export function setSlidePage(state: SlideState, fileId: number, page: number): SlideState {
  if (state.pages[String(fileId)] === page) return state
  return { ...state, pages: { ...state.pages, [String(fileId)]: page } }
}

// 一覧から、パワーポイントだけを選ぶ（ロック中は出さない）
export function isSlideFileName(name: string): boolean {
  return /\.(pptx|ppt|pptm|ppsx)$/i.test(name)
}
