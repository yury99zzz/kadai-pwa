import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'

// 通知の送り先が1つもない人に、開いた時だけ上に小さく出す案内。5秒で消える。
// 同じ起動の間は1回だけ（画面を移るたびに出さない）。タップすると設定へ。
const SHOWN_KEY = 'kadai.notifyBannerShown'
const SHOW_MS = 5000

export default function NotifyBanner({ show }: { show: boolean }) {
  const navigate = useNavigate()
  const [visible, setVisible] = useState(false)

  useEffect(() => {
    if (!show) return
    try {
      if (sessionStorage.getItem(SHOWN_KEY)) return
      sessionStorage.setItem(SHOWN_KEY, '1')
    } catch {
      // 保存できない環境でも、この画面の間は1回だけになる
    }
    setVisible(true)
    const t = window.setTimeout(() => setVisible(false), SHOW_MS)
    return () => window.clearTimeout(t)
  }, [show])

  if (!visible) return null
  return (
    <button
      type="button"
      className="notify-banner"
      role="status"
      onClick={() => {
        setVisible(false)
        navigate('/settings')
      }}
    >
      🔕 通知がオンになっていません・<span className="notify-banner-link">設定で許可</span>
    </button>
  )
}
