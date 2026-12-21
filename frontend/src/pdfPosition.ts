// PDF（教科書・授業資料）を最後に見ていたページを端末に覚えておき、開き直した時にそこから始める。
export const PDF_POSITION_KEY = 'kadai.pdfPages.v1'
const MAX_ENTRIES = 50

export type PdfPositions = Record<string, number>

export function pdfPositionKey(kind: string | null, id: string | undefined, name: string): string {
  // 教科書は名前で見分ける。ほかは資料の ID と名前
  return kind === 'textbook' ? `textbook:${name}` : `${kind ?? 'unblocked'}:${id ?? ''}:${name}`
}

export function parsePdfPositions(raw: string | null): PdfPositions {
  if (!raw) return {}
  try {
    const v = JSON.parse(raw) as unknown
    if (!v || typeof v !== 'object' || Array.isArray(v)) return {}
    const out: PdfPositions = {}
    for (const [k, p] of Object.entries(v)) {
      if (typeof p === 'number' && Number.isInteger(p) && p >= 1) out[k] = p
    }
    return out
  } catch {
    return {}
  }
}

export function loadPdfPage(key: string): number | undefined {
  try {
    return parsePdfPositions(window.localStorage.getItem(PDF_POSITION_KEY))[key]
  } catch {
    return undefined
  }
}

// 保存する。たまり続けないよう、古い物から捨てる（直近 50 件）。
export function savePdfPage(key: string, page: number): void {
  try {
    const all = parsePdfPositions(window.localStorage.getItem(PDF_POSITION_KEY))
    delete all[key]
    all[key] = page
    const keys = Object.keys(all)
    for (const k of keys.slice(0, Math.max(0, keys.length - MAX_ENTRIES))) delete all[k]
    window.localStorage.setItem(PDF_POSITION_KEY, JSON.stringify(all))
  } catch {
    // 保存できない端末でも、閲覧は続ける
  }
}
