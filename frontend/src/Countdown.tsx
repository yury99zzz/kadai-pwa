import { useEffect, useState } from 'react'

import { remainingText } from './time'

const p2 = (n: number) => String(n).padStart(2, '0')

/** 残り時間を [数字, 単位] に分ける。1日を切ったら秒まで出し、1時間を切ったら「0時間」は出さない */
export function countParts(ms: number): [string, string][] {
  const s = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(s / 3600)
  const m = Math.floor(s / 60) % 60
  if (h >= 24) return [[String(Math.floor(h / 24)), '日'], [String(h % 24), '時間'], [p2(m), '分']]
  if (h === 0) return [[String(m), '分'], [p2(s % 60), '秒']]
  return [[String(h), '時間'], [p2(m), '分'], [p2(s % 60), '秒']]
}

/** 1桁。最初に出た時は動かさず、変わった時だけ回る */
function Digit({ c, live }: { c: string; live: boolean }) {
  const [roll] = useState(live)
  return <b className={roll ? 'roll' : undefined}>{c}</b>
}

/** 締切までの大きな残り時間。変わった桁だけが回る。読み上げは1分単位の文 */
export default function Countdown({ iso, className, link }: { iso: string; className: string; link?: string }) {
  const [first] = useState(Date.now)
  const [now, setNow] = useState(first)
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [])
  return (
    <p className={className} data-m={link}>
      <span className="sr-only">{remainingText(iso, new Date(now))}</span>
      <span aria-hidden="true">
        {countParts(Date.parse(iso) - now).map(([n, unit]) => (
          <span key={unit} className="cd">
            {[...n].map((c, i) => (
              <span key={n.length - i} className="dg">
                <Digit key={c} c={c} live={now !== first} />
              </span>
            ))}
            <i>{unit}</i>
          </span>
        ))}
      </span>
    </p>
  )
}
