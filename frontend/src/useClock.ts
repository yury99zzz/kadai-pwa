import { useEffect, useState } from 'react'

/** 決まった間隔と、アプリに戻ってきた時に描き直す。開いたままでも「今日」「あと◯時間」が古くならないように */
export function useClock(ms = 60_000): void {
  const [, tick] = useState(0)
  useEffect(() => {
    const go = () => {
      if (document.visibilityState === 'visible') tick((n) => n + 1)
    }
    const t = window.setInterval(go, ms)
    document.addEventListener('visibilitychange', go)
    return () => {
      window.clearInterval(t)
      document.removeEventListener('visibilitychange', go)
    }
  }, [ms])
}
