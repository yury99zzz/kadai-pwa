import { createElement, Fragment, useMemo, type ReactNode } from 'react'

import { sanitizeQuizHtml, splitBlanks } from './html'

// 問題文の HTML を、サニタイズしたうえで React の要素に変換して表示する。
// dangerouslySetInnerHTML を使わないので、許可していない属性・タグは React に渡る前に必ず落ちている。
// 穴埋めの空欄は、文の流れの中（段落の途中）にそのまま入力欄を差し込む。

const BLANK_TOKEN = /⟦BLANK:([^⟧]+)⟧/g
const VOID_TAGS = new Set(['br', 'hr', 'img'])
const PASS_ATTRS: Record<string, Record<string, string>> = {
  a: { href: 'href', title: 'title', target: 'target', rel: 'rel' },
  img: { src: 'src', alt: 'alt', title: 'title', loading: 'loading', decoding: 'decoding', referrerpolicy: 'referrerPolicy' },
}

function textWithBlanks(text: string, renderBlank: (id: string) => ReactNode, key: string): ReactNode {
  const parts: ReactNode[] = []
  let last = 0
  let n = 0
  for (const m of text.matchAll(BLANK_TOKEN)) {
    const i = m.index ?? 0
    if (i > last) parts.push(text.slice(last, i))
    parts.push(<Fragment key={`${key}-b${n++}`}>{renderBlank(m[1])}</Fragment>)
    last = i + m[0].length
  }
  if (last === 0) return text
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

function convert(node: ChildNode, renderBlank: (id: string) => ReactNode, key: string): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return textWithBlanks(node.textContent ?? '', renderBlank, key)
  if (node.nodeType !== Node.ELEMENT_NODE) return null
  const el = node as Element
  const tag = el.tagName.toLowerCase()
  const props: Record<string, string> = { key }
  const pass = PASS_ATTRS[tag]
  if (pass) {
    for (const [attr, prop] of Object.entries(pass)) {
      const v = el.getAttribute(attr)
      if (v !== null) props[prop] = v
    }
  }
  // サニタイズ後に私たちが足した「画像を表示できません」の印だけ、見た目の class を通す（それ以外の class は渡さない）
  if (tag === 'span' && el.getAttribute('class') === 'quiz-img-missing') props.className = 'quiz-img-missing'
  if (VOID_TAGS.has(tag)) return createElement(tag, props)
  return createElement(
    tag,
    props,
    Array.from(el.childNodes).map((c, i) => convert(c, renderBlank, `${key}.${i}`)),
  )
}

type Props = {
  html: string
  canvasBase: string
  /** 空欄の印の位置に出すもの。指定がなければ空欄の印は何も出さない */
  renderBlank?: (blankId: string) => ReactNode
  className?: string
}

export default function RichHtml({ html, canvasBase, renderBlank, className }: Props) {
  const nodes = useMemo(() => {
    // 空欄の印は span の id なのでサニタイズで落ちる。先に、文字の目印に置き換えておく
    const marked = splitBlanks(html)
      .map((s) => (s.kind === 'blank' ? `⟦BLANK:${s.id}⟧` : s.html))
      .join('')
    const clean = sanitizeQuizHtml(marked, canvasBase)
    const doc = new DOMParser().parseFromString(clean, 'text/html')
    return Array.from(doc.body.childNodes).map((n, i) => convert(n, renderBlank ?? (() => null), `n${i}`))
  }, [html, canvasBase, renderBlank])
  return <div className={`quiz-html${className ? ' ' + className : ''}`}>{nodes}</div>
}
