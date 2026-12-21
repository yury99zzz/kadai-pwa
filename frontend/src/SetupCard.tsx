import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type CanvasLink, type Me } from './api'
import Icon from './Icon'

// 登録した直後の人に、ホームで出す「はじめの設定」。全部終わるか、閉じるまで出す。
// 前から使っている人には出さない（登録した時だけ印を付ける）
const SETUP_KEY = 'kadai.setup'

export function startSetup(): void {
  try {
    localStorage.setItem(SETUP_KEY, '1')
  } catch {
    // 覚えられない環境では出ないだけ。各設定はメニューから開ける
  }
}

export function inSetup(): boolean {
  try {
    return localStorage.getItem(SETUP_KEY) === '1'
  } catch {
    return false
  }
}

function endSetup(): void {
  try {
    localStorage.removeItem(SETUP_KEY)
  } catch {
    // 使えない環境では残ってもいない
  }
}

export type SetupStep = { to: string; title: string; note: string; done: boolean }

export function setupSteps(me: Pick<Me, 'course_count' | 'push_count'>, link: CanvasLink | null): SetupStep[] {
  const steps: SetupStep[] = [
    { to: '/courses', title: '受けているコースを選ぶ', note: '選んだコースの課題だけが出ます', done: me.course_count > 0 },
    { to: '/settings/notify', title: '通知を許可する', note: '締切の前にこの端末へ知らせます', done: me.push_count > 0 },
  ]
  // 連携が使えないサーバーでは出さない
  if (link?.available) {
    steps.push({
      to: '/settings/canvas',
      title: 'Canvas と連携する',
      note: '出した課題が自動で消えます（あとからでもできます）',
      done: link.linked,
    })
  }
  return steps
}

export default function SetupCard({ onClose }: { onClose: () => void }) {
  const [steps, setSteps] = useState<SetupStep[] | null>(null)

  useEffect(() => {
    let alive = true
    void Promise.all([api.me(), api.canvasLink().catch(() => null)])
      .then(([me, link]) => {
        if (!alive) return
        const next = setupSteps(me, link)
        // 連携の状態が取れなかった時は、終わったと決めつけない
        if (link !== null && next.every((s) => s.done)) {
          endSetup()
          onClose()
          return
        }
        setSteps(next)
      })
      .catch(() => undefined)
    return () => {
      alive = false
    }
    // 開くたびに1回だけ確かめる
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (steps === null) return null
  const nextIndex = steps.findIndex((s) => !s.done)
  return (
    <section className="card" aria-label="はじめの設定">
      <b>
        はじめの設定（{steps.filter((s) => s.done).length}/{steps.length}）
      </b>
      <ol className="setup-steps">
        {steps.map((s, i) => (
          <li key={s.to}>
            <Link to={s.to} className={s.done ? 'done' : i === nextIndex ? 'next' : undefined}>
              <span className="setup-mark" aria-hidden="true">
                {s.done ? <Icon name="check" size={16} /> : i + 1}
              </span>
              <span>
                {s.title}
                {s.done ? <span className="muted setup-done">（済み）</span> : <span className="muted setup-note">{s.note}</span>}
              </span>
            </Link>
          </li>
        ))}
      </ol>
      <button
        onClick={() => {
          endSetup()
          onClose()
        }}
      >
        閉じる
      </button>
    </section>
  )
}
