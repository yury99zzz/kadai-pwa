import { api } from './api'

/** クリック時に呼ぶ。認証用URLは保存・再利用せず、開くたびに発行する。 */
export async function openCanvas(id: string, fallback: string | null): Promise<string | null> {
  const tab = window.open('', '_blank')
  if (tab) tab.opener = null
  const go = (url: string) => { if (tab) tab.location.href = url; else window.location.assign(url) }
  try {
    const { url } = await api.canvasOpen(id)
    go(url)
    return null
  } catch (error) {
    if (fallback) {
      go(fallback)
      return '通常のCanvasリンクで開きました。ログインが必要な場合があります。'
    }
    tab?.close()
    return error instanceof Error ? error.message : 'Canvasを開けませんでした。'
  }
}
