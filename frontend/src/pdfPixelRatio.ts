import { useEffect, useState } from 'react'

// ピンチ操作が落ち着いたら、拡大率と端末の画素密度に合わせて描き直す。
export function usePdfPixelRatio(): number {
  const measure = () => (window.devicePixelRatio || 1) * (window.visualViewport?.scale || 1)
  const [pixelRatio, setPixelRatio] = useState(measure)
  useEffect(() => {
    const viewport = window.visualViewport
    let timer: number
    const update = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setPixelRatio(measure()), 150)
    }
    viewport?.addEventListener('resize', update)
    window.addEventListener('resize', update)
    return () => {
      window.clearTimeout(timer)
      viewport?.removeEventListener('resize', update)
      window.removeEventListener('resize', update)
    }
  }, [])
  return pixelRatio
}

// 1枚あたりのメモリを抑えながら、できるだけ細かく描く時の倍率（iPhone は大きすぎる絵を描けない）
export function canvasResolution(pixelRatio: number, width: number, height: number): number {
  return Math.min(pixelRatio, Math.sqrt(4_000_000 / (width * height)), 4096 / Math.max(width, height))
}
