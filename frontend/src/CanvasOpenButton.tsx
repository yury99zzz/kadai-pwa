import { useState } from 'react'
import { openCanvas } from './canvasNavigation'

export default function CanvasOpenButton({ id, url, label = 'Canvasで開く', className = 'btn' }: { id: string; url: string | null; label?: string; className?: string }) {
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState<string | null>(null)
  return <><button className={className} disabled={busy} onClick={() => {
    setBusy(true); setNotice(null)
    void openCanvas(id, url).then(setNotice).finally(() => setBusy(false))
  }}>{busy ? '開いています…' : label}</button>{notice && <p role="status" className="notice">{notice}</p>}</>
}
