// 問題文・選択肢の HTML を安全に表示するための処理。
//
// - 穴埋めの空欄は、問題文の中の `<span id="blank_<空欄ID>"></span>` が印。既存の sanitizeHtml は span の id を落とすので、
//   サニタイズの前に空欄で分割する。
// - 画像: 問題文には `<img src="…">` が入りうる（図・数式の画像など）。相対URL（`/courses/…/files/…`・`/equation_images/…`）は
//   Canvas のURLに直す。許可するのは https の Canvas / Instructure のホストだけ（読み込み時に参照元・IP が相手に渡るため）。
//   表示できない画像は、問題が読めなくならないよう、代わりの文言を出す。

import { sanitizeHtml } from '../sanitize'

export type Segment = { kind: 'html'; html: string } | { kind: 'blank'; id: string }

// 空の span（空欄の印）。属性の順・空白は問わない
const BLANK_RE = /<span\b[^>]*\bid="blank_([^"]+)"[^>]*>\s*<\/span>/gi

/** 問題文を、HTML の部分と空欄の印に分ける */
export function splitBlanks(html: string): Segment[] {
  const out: Segment[] = []
  let last = 0
  for (const m of html.matchAll(BLANK_RE)) {
    const start = m.index ?? 0
    if (start > last) out.push({ kind: 'html', html: html.slice(last, start) })
    out.push({ kind: 'blank', id: m[1] })
    last = start + m[0].length
  }
  if (last < html.length) out.push({ kind: 'html', html: html.slice(last) })
  return out
}

/** 画像を読み込んでよいホストか（Canvas 本体・Instructure の配信元・ファイルの保存先） */
const IMAGE_HOST_SUFFIXES = [
  '.instructure.com',
  '.inscloudgate.net',
  '.instructuremedia.com',
  '.cloudfront.net',
  '.amazonaws.com',
]

export function isAllowedImageHost(host: string, canvasHost: string): boolean {
  const h = host.toLowerCase()
  if (h === canvasHost.toLowerCase()) return true
  return IMAGE_HOST_SUFFIXES.some((s) => h.endsWith(s))
}

/**
 * 画像の src を、読み込んでよい https のURLにする。許可できなければ null。
 * 相対URLは canvasBase（例 https://nu.instructure.com）を基準に解決する
 */
export function resolveImageSrc(src: string, canvasBase: string): string | null {
  const raw = src.trim()
  if (!raw) return null
  let url: URL
  try {
    url = new URL(raw, canvasBase)
  } catch {
    return null
  }
  if (url.protocol !== 'https:') return null
  if (!isAllowedImageHost(url.hostname, new URL(canvasBase).hostname)) return null
  return url.toString()
}

/**
 * 問題文の HTML をサニタイズして、画像だけ後処理する。
 * - 画像は resolveImageSrc を通し、通らなければ「画像を表示できません」の文言に置き換える
 * - 遅延読み込み・参照元なし
 */
export function sanitizeQuizHtml(html: string, canvasBase: string): string {
  const doc = new DOMParser().parseFromString(sanitizeHtml(html), 'text/html')
  doc.body.querySelectorAll('img').forEach((img) => {
    const src = resolveImageSrc(img.getAttribute('src') ?? '', canvasBase)
    if (!src) {
      const alt = img.getAttribute('alt')
      const note = doc.createElement('span')
      note.className = 'quiz-img-missing'
      note.textContent = alt ? `［画像を表示できません：${alt}］` : '［画像を表示できません］'
      img.replaceWith(note)
      return
    }
    img.setAttribute('src', src)
    img.setAttribute('loading', 'lazy')
    img.setAttribute('decoding', 'async')
    img.setAttribute('referrerpolicy', 'no-referrer')
    if (!img.getAttribute('alt')) img.setAttribute('alt', '問題の画像')
  })
  return doc.body.innerHTML
}

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' }

/** 文字参照（&amp; や &#39; など）を文字に戻す。知らないものはそのまま残す */
export function decodeEntities(text: string): string {
  return text.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e: string) => {
    if (e[0] === '#') {
      const code = e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10)
      return Number.isFinite(code) && code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : m
    }
    return ENTITIES[e.toLowerCase()] ?? m
  })
}

/** HTML から文字だけ取り出す（選択肢の見出しや要約に使う。表示用ではない） */
export function plainText(html: string): string {
  return html
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<[^>]*>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&')
    .replace(/\s+/g, ' ')
    .trim()
}
