import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api, type Me } from './../api'
import { currentPushState, disablePush, enablePush, type PushState } from './../push'
import CanvasLinkCard from './CanvasLinkCard'
import Icon from '../Icon'
import { CardTitle, PageHeader } from '../ui'

const HOURS = Array.from({ length: 24 }, (_, i) => i)

export default function SettingsPage({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  const [name, setName] = useState(me.display_name)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [deviceCode, setDeviceCode] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [pushState, setPushState] = useState<PushState | null>(null)

  useEffect(() => {
    void currentPushState().then(setPushState)
  }, [])

  // 「保存しました」などは4秒で消す（エラーは、次の操作かタップまで残す）
  useEffect(() => {
    if (!notice) return
    const t = window.setTimeout(() => setNotice(null), 4000)
    return () => window.clearTimeout(t)
  }, [notice])

  async function togglePush(on: boolean) {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      if (on) await enablePush()
      else await disablePush()
      setPushState(await currentPushState())
      onChange(await api.me())
      setNotice(on ? '通知を許可しました。テスト通知を送ってみてください。' : 'この端末の通知を止めました。')
    } catch (e) {
      setError(e instanceof Error ? e.message : '通知を設定できませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function patch(patchBody: Partial<Me>) {
    setError(null)
    setNotice(null)
    setBusy(true)
    try {
      onChange(await api.patchMe(patchBody))
      setNotice('保存しました。')
    } catch (e) {
      setError(e instanceof Error ? e.message : '保存できませんでした')
    } finally {
      setBusy(false)
    }
  }

  async function issueDeviceCode() {
    setError(null)
    try {
      setDeviceCode((await api.createDeviceCode()).code)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'コードを発行できませんでした')
    }
  }

  async function testPush() {
    setError(null)
    setNotice(null)
    try {
      const r = await api.testPush()
      setNotice(`テスト通知を${r.sent}台に送りました。`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'テスト通知を送れませんでした')
    }
  }

  async function removeMe() {
    if (!window.confirm('登録と通知の設定をすべて削除します。よろしいですか？')) return
    try {
      await api.deleteMe()
      window.location.reload()
    } catch (e) {
      setError(e instanceof Error ? e.message : '削除できませんでした')
    }
  }

  return (
    <>
      <PageHeader title="設定" back={{ to: '/menu', label: 'メニュー' }} />

      {/* 結果は画面の下に浮かせて出す。上に出すと、下のほうの項目を変えた時に見えず、画面もずれる */}
      {(error || notice) && (
        <div className="toast-area">
          {error ? (
            <div className="error toast" role="alert" onClick={() => setError(null)}>
              {error}
            </div>
          ) : (
            <div className="notice toast" role="status" onClick={() => setNotice(null)}>
              {notice}
            </div>
          )}
        </div>
      )}

      <div className="card">
        <CardTitle icon="user">表示名</CardTitle>
        <label className="field">
          <input type="text" aria-label="表示名" value={name} maxLength={32} onChange={(e) => setName(e.target.value)} />
        </label>
        <button
          disabled={busy || name.trim() === '' || name === me.display_name}
          onClick={() => void patch({ display_name: name.trim() })}
        >
          表示名を保存
        </button>
      </div>

      <div className="card menu">
        <Link to="/patch-notes" className="menu-row" data-testid="patch-notes-link">
          <Icon name="history" size={20} />
          <span className="menu-text">
            <b>パッチノート</b>
            <small>アプリの更新内容</small>
          </span>
          <Icon name="chevronRight" className="chev" />
        </Link>
      </div>

      <CanvasLinkCard />

      <div className="card">
        <CardTitle icon="bell">小テストの自動提出</CardTitle>
        <div className="row">
          <input id="quiz-auto" type="checkbox" checked={!!me.quiz_auto_submit}
            disabled={busy || (!me.quiz_auto_available && !me.quiz_auto_submit)}
            onChange={(e) => {
              const enabled = e.target.checked
              if (enabled && !window.confirm('選択中の全コースで、現在公開中のものも含めて未受験の小テストを自動開始します。提出は取り消せず、途中で停止しても受験回数を消費する場合があります。有効にしますか？')) return
              void patch({ quiz_auto_submit: enabled })
            }} />
          <label htmlFor="quiz-auto">全問正解を確認したら自動で受験・提出する</label>
        </div>
        <p className="muted">Canvas連携が必要です。アプリを閉じていても、サーバーから未受験の New Quizzes を開始します。採点済みの共有正答と全問が一致した場合に提出します。満点は保証されません。</p>
        <p className="muted">締切未設定、時間制限付き、ミュート中のテストは対象外です。問題の違いや通信エラーで止まった場合は、Canvasで確認してください。</p>
        {!me.quiz_auto_available && <p>現在、このアカウントでは自動提出を利用できません。</p>}
      </div>

      <div className="card">
        <CardTitle icon="bell">通知のタイミング</CardTitle>
        {(
          [
            ['notify_24h', '締切の24時間前'],
            ['notify_3h', '締切の3時間前'],
            ['notify_1h', '締切の1時間前'],
            ['notify_new', '新しい課題が出た時'],
            ['notify_feedback', '採点・コメント・再提出の依頼（Canvasと連携している時）'],
            ['notify_patch', 'アプリの更新のお知らせ（パッチノート）'],
            ['notify_calendar', 'カレンダーの予定に入れられた時'],
          ] as const
        ).map(([key, label]) => (
          <div className="row" key={key}>
            <input
              id={key}
              type="checkbox"
              checked={me[key]}
              disabled={busy}
              onChange={(e) => void patch({ [key]: e.target.checked } as Partial<Me>)}
            />
            <label htmlFor={key}>{label}</label>
          </div>
        ))}
      </div>

      <div className="card">
        <CardTitle icon="clock">深夜は通知を止める</CardTitle>
        <p className="muted">
          日本時間です。止めた分は終了時刻にまとめて届きます。締切が間に合わない通知だけはそのまま送ります。
        </p>
        <div className="field-pair">
          <label className="field">
            <span>開始</span>
            <select
              value={me.quiet_start}
              disabled={busy}
              onChange={(e) => void patch({ quiet_start: Number(e.target.value) })}
            >
              {HOURS.map((h) => (
                <option key={h} value={h}>
                  {h}:00
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>終了</span>
            <select
              value={me.quiet_end}
              disabled={busy}
              onChange={(e) => void patch({ quiet_end: Number(e.target.value) })}
            >
              {HOURS.map((h) => (
                <option key={h} value={h}>
                  {h}:00
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="card">
        <CardTitle icon="device">この端末の通知</CardTitle>
        <p className="muted">登録済みの端末：{me.push_count}台</p>

        {pushState === 'needs-home-screen' && (
          <p>
            iPhone では、<strong>ホーム画面に追加したアイコンから開いた時だけ</strong>通知を
            受け取れます。共有ボタン →「ホーム画面に追加」をしてから、もう一度開いてください。
          </p>
        )}
        {pushState === 'unsupported' && <p>この端末のブラウザは通知に対応していません。</p>}
        {pushState === 'denied' && (
          <p>
            通知が拒否されています。端末の設定（iPhone：設定 → 通知 → 課題）から許可してください。
          </p>
        )}

        <div className="btn-row">
          {pushState === 'granted' ? (
            <>
              <button onClick={() => void testPush()} disabled={busy}>
                テスト通知を送る
              </button>
              <button onClick={() => void togglePush(false)} disabled={busy}>
                この端末の通知を止める
              </button>
            </>
          ) : (
            <button
              className="primary"
              disabled={busy || pushState === 'unsupported' || pushState === 'needs-home-screen'}
              onClick={() => void togglePush(true)}
            >
              <Icon name="bell" />
              通知を許可する
            </button>
          )}
        </div>
      </div>

      <div className="card">
        <CardTitle icon="device">別の端末でも使う</CardTitle>
        <div className="btn-row">
          <button onClick={() => void issueDeviceCode()}>この端末を追加するコードを発行</button>
        </div>
        {deviceCode && (
          <div className="center">
            <p className="code">{deviceCode}</p>
            <p className="muted">
              10分だけ使えます。別の端末で開いて「端末を追加する」に入力してください。
            </p>
          </div>
        )}
      </div>

      <div className="card">
        <CardTitle icon="trash">登録の削除</CardTitle>
        <p className="muted">
          自分のデータ（表示名、選んだコース、提出済み・ミュート、通知の送り先、Canvas連携のトークン）をすべて消します。
        </p>
        <button className="danger" onClick={() => void removeMe()}>
          <Icon name="trash" />
          登録を削除する
        </button>
      </div>

      <p className="muted center app-version" id="app-version">
        アプリの版：{__BUILD_TIME__}
      </p>
    </>
  )
}
