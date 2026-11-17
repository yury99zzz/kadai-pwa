// Canvas の説明文（HTML）を表示する前に、危ないものを落とす。
// 教員が書いた HTML をそのまま描画するので、script や on* 属性は必ず取り除く。

const ALLOWED_TAGS = new Set([
  'A', 'B', 'BR', 'DD', 'DIV', 'DL', 'DT', 'EM', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
  'HR', 'I', 'IMG', 'LI', 'OL', 'P', 'PRE', 'CODE', 'SPAN', 'STRONG', 'SUB', 'SUP',
  'TABLE', 'TBODY', 'TD', 'TH', 'THEAD', 'TR', 'U', 'UL', 'BLOCKQUOTE',
])

const ALLOWED_ATTRS: Record<string, Set<string>> = {
  A: new Set(['href', 'title']),
  IMG: new Set(['src', 'alt', 'title']),
}

function isSafeUrl(value: string): boolean {
  const v = value.trim().toLowerCase()
  if (v.startsWith('javascript:') || v.startsWith('data:') || v.startsWith('vbscript:')) return false
  return true
}

export function sanitizeHtml(html: string): string {
  const doc = new DOMParser().parseFromString(html, 'text/html')

  const walk = (node: Element) => {
    for (const child of Array.from(node.children)) {
      if (!ALLOWED_TAGS.has(child.tagName)) {
        // 許可していないタグは、中身だけ残して外す。中身は外す前に調べておく
        // （外してから残すだけだと、中にあった要素の on* や style がそのまま通ってしまう）
        walk(child)
        child.replaceWith(...Array.from(child.childNodes))
        continue
      }
      for (const attr of Array.from(child.attributes)) {
        const allowed = ALLOWED_ATTRS[child.tagName]
        if (!allowed?.has(attr.name.toLowerCase()) || !isSafeUrl(attr.value)) {
          child.removeAttribute(attr.name)
        }
      }
      if (child.tagName === 'A') {
        child.setAttribute('target', '_blank')
        child.setAttribute('rel', 'noreferrer noopener')
      }
      walk(child)
    }
  }

  // script / style は中身ごと消す
  doc.body.querySelectorAll('script, style, iframe, object, embed, form').forEach((el) => el.remove())
  walk(doc.body)
  return doc.body.innerHTML
}
