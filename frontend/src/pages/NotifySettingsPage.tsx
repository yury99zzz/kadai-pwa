import { useEffect, useState } from 'react'

import { api, type Me } from './../api'
import { currentPushState, disablePush, enablePush, type PushState } from './../push'
import Icon from '../Icon'
import { CardTitle, PageHeader, SwitchRow } from '../ui'
import NextNotices from '../NextNotices'
import { usePending } from '../useAhead'
import { useSaver } from './settingsShared'

const HOURS = Array.from({ length: 24 }, (_, i) => i)

const TIMINGS = [
  ['notify_24h', '締切の24時間前'],
  ['notify_3h', '締切の3時間前'],
  ['notify_1h', '締切の1時間前'],
] as const

const OTHERS = [
  ['notify_new', '新しい課題が出た時'],
  ['notify_feedback', '採点・コメント・再提出の依頼'],
  ['notify_calendar', 'カレンダーの予定に入れられた時'],
  ['notify_patch', 'アプリの更新のお知らせ'],
] as const

// 設定「通知」。いちばん上に、この端末に届くかどうかを置く
export default function NotifySettingsPage({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  const { busy, run, patch, toast } = useSaver(onChange)
  const pending = usePending()
  const [pushState, setPushState] = useState<PushState | null>(null)

  useEffect(() => {
    void currentPushState().then(setPushState)
  }, [])

  const togglePush = (on: boolean) =>
    run(
      async () => {
        try {
          if (on) await enablePush()
          else await disablePush()
        } finally {
          setPushState(await currentPushState())
        }
        onChange(await api.me())
      },
      on ? '通知を許可しました。テスト通知を送ってみてください。' : 'この端末の通知を止めました。',
      '通知を設定できませんでした',
    )

  const switches = (rows: readonly (readonly [keyof Me, string])[]) =>
    rows.map(([key, label]) => (
      <SwitchRow
        key={key}
        id={key}
        label={label}
        checked={!!me[key]}
        disabled={busy}
        onChange={(on) => void patch({ [key]: on } as Partial<Me>)}
      />
    ))

  const hourSelect = (label: string, key: 'quiet_start' | 'quiet_end') => (
    <label className="field">
      <span>{label}</span>
      <select value={me[key]} disabled={busy} onChange={(e) => void patch({ [key]: Number(e.target.value) })}>
        {HOURS.map((h) => (
          <option key={h} value={h}>
            {h}:00
          </option>
        ))}
      </select>
    </label>
  )

  return (
    <>
      <PageHeader title="通知" back={{ to: '/menu', label: 'メニュー' }} />
      {toast}

      <div className="card" id="this-device">
        <CardTitle>この端末の通知</CardTitle>
        {pushState === 'granted' && (
          <p>
            <span className="badge ok">オン</span>
            <span className="muted"> 通知が届く端末：{me.push_count}台</span>
          </p>
        )}
        {pushState === 'default' && (
          <p>
            <span className="badge">オフ</span>
            <span className="muted"> この端末には、締切の前のお知らせが届きません。</span>
          </p>
        )}
        {pushState === 'needs-home-screen' && (
          <p>
            iPhone では、<strong>ホーム画面に追加したアイコンから開いた時だけ</strong>通知を
            受け取れます。共有ボタン →「ホーム画面に追加」をしてから、もう一度開いてください。
          </p>
        )}
        {pushState === 'unsupported' && <p>この端末のブラウザは通知に対応していません。</p>}
        {pushState === 'denied' && (
          <p>通知が拒否されています。端末の設定（iPhone：設定 → 通知 → Strokely）から許可してください。</p>
        )}

        {pushState === 'granted' && (
          <div className="btn-row">
            <button
              disabled={busy}
              onClick={() => void run(async () => { await api.testPush() }, 'テスト通知を送りました。', 'テスト通知を送れませんでした')}
            >
              テスト通知を送る
            </button>
            <button disabled={busy} onClick={() => void togglePush(false)}>
              この端末の通知を止める
            </button>
          </div>
        )}
        {pushState === 'default' && (
          <button className="primary" disabled={busy} onClick={() => void togglePush(true)}>
            <Icon name="bell" />
            通知を許可する
          </button>
        )}
      </div>

      {pending && <NextNotices items={pending} me={me} />}

      <div className="card">
        <CardTitle>締切の前</CardTitle>
        <div className="switches">{switches(TIMINGS)}</div>
      </div>

      <div className="card">
        <CardTitle>そのほかのお知らせ</CardTitle>
        <div className="switches">{switches(OTHERS)}</div>
        <p className="muted">採点などのお知らせは、Canvasと連携している時だけ届きます。</p>
      </div>

      <div className="card">
        <CardTitle>深夜は通知を止める</CardTitle>
        <p className="muted">
          止めた分は、終わりの時刻にまとめて届きます。待つと締切に間に合わない通知だけは、すぐ送ります。
        </p>
        <div className="field-pair">
          {hourSelect('開始', 'quiet_start')}
          {hourSelect('終了', 'quiet_end')}
        </div>
      </div>
    </>
  )
}
