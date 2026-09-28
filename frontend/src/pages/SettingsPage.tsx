import { useState } from 'react'

import { api, type Me } from './../api'

const HOURS = Array.from({ length: 24 }, (_, i) => i)

export default function SettingsPage({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  const [name, setName] = useState(me.display_name)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [deviceCode, setDeviceCode] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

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
      <header className="top">
        <h1>設定</h1>
      </header>

      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}

      <div className="card">
        <label className="field">
          <span>表示名</span>
          <input type="text" value={name} maxLength={32} onChange={(e) => setName(e.target.value)} />
        </label>
        <button
          disabled={busy || name.trim() === '' || name === me.display_name}
          onClick={() => void patch({ display_name: name.trim() })}
        >
          表示名を保存
        </button>
      </div>

      <div className="card">
        <p className="muted" style={{ marginTop: 0 }}>
          通知のタイミング
        </p>
        {(
          [
            ['notify_24h', '締切の24時間前'],
            ['notify_3h', '締切の3時間前'],
            ['notify_1h', '締切の1時間前'],
            ['notify_new', '新しい課題が出た時'],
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
        <p className="muted" style={{ marginTop: 0 }}>
          深夜は通知を止める（日本時間）。止めた分は終了時刻にまとめて届きます。
          締切が間に合わない通知だけはそのまま送ります。
        </p>
        <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end' }}>
          <label className="field" style={{ flex: 1, marginBottom: 0 }}>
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
          <label className="field" style={{ flex: 1, marginBottom: 0 }}>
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
        <p className="muted" style={{ marginTop: 0 }}>
          通知（この端末：{me.push_count > 0 ? `${me.push_count}台 登録済み` : '未登録'}）
        </p>
        <div className="btn-row" style={{ marginBottom: 0 }}>
          <button onClick={() => void testPush()}>テスト通知を送る</button>
        </div>
        <p className="muted" style={{ marginBottom: 0 }}>
          通知の許可はステップ6で組み込みます。
        </p>
      </div>

      <div className="card">
        <p className="muted" style={{ marginTop: 0 }}>
          別の端末でも使う
        </p>
        <div className="btn-row" style={{ marginTop: 0 }}>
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
        <p className="muted" style={{ marginTop: 0 }}>
          登録の削除
        </p>
        <p className="muted">
          自分のデータ（表示名、選んだコース、提出済み・ミュート、通知の送り先）をすべて消します。
        </p>
        <button className="danger" onClick={() => void removeMe()}>
          登録を削除する
        </button>
      </div>
    </>
  )
}
