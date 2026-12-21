import { useEffect, useState } from 'react'

import { api, type Me, type PortalMessage, type PortalMessageDetail } from '../api'
import Icon from '../Icon'
import { Empty, LoadError, Loading, PageHeader } from '../ui'

const VIS_LABEL = { auto: '自動', show: '出す', hide: '隠す' } as const

function dateText(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleString('ja-JP', {
    timeZone: 'Asia/Tokyo',
    month: 'numeric',
    day: 'numeric',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

// 時刻の柱に出す受け取った日（「12/9」と曜日）
function dayParts(iso: string | null): { date: string; weekday: string } | null {
  if (!iso) return null
  const p: Record<string, string> = {}
  for (const x of new Intl.DateTimeFormat('ja-JP', { timeZone: 'Asia/Tokyo', month: 'numeric', day: 'numeric', weekday: 'short' }).formatToParts(new Date(iso)))
    p[x.type] = x.value
  return { date: `${p.month}/${p.day}`, weekday: p.weekday }
}

function sizeText(n: number | null): string {
  if (!n) return ''
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`
}

// 本文の中の URL をリンクにする（それ以外はそのままの文字として出す）
function Linkified({ text }: { text: string }) {
  const parts = text.split(/(https?:\/\/[^\s<>「」（）()]+)/g)
  return (
    <>
      {parts.map((p, i) =>
        /^https?:\/\//.test(p) ? (
          <a key={i} href={p} target="_blank" rel="noreferrer noopener">
            {p}
          </a>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </>
  )
}

export default function NoticesPage({ me }: { me: Me }) {
  const [items, setItems] = useState<PortalMessage[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<number | null>(null)
  const [details, setDetails] = useState<Record<number, PortalMessageDetail>>({})

  function load() {
    api
      .portalMessages()
      .then((x) => {
        setItems(x)
        setError(null)
      })
      .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
  }
  useEffect(load, [])

  function toggle(id: number) {
    if (open === id) {
      setOpen(null)
      return
    }
    setOpen(id)
    if (!details[id]) {
      api
        .portalMessage(id)
        .then((d) => setDetails((cur) => ({ ...cur, [id]: d })))
        .catch((e) => setError(e instanceof Error ? e.message : '読み込めませんでした'))
    }
  }

  async function setVisibility(id: number, v: 'auto' | 'show' | 'hide') {
    try {
      await api.setPortalMessageVisibility(id, v)
      load()
    } catch (e) {
      setError(e instanceof Error ? e.message : '変更できませんでした')
    }
  }

  return (
    <>
      <PageHeader title="大学からのお知らせ" back={{ to: '/menu', label: 'メニュー' }} />
      <p className="muted">
        大学のポータルに届いたお知らせです（朝7時と夕方17時に取り込みます）。学生全体などに送られたものだけを表示しています。
      </p>
      {error && items === null && <LoadError message={error} onRetry={load} />}
      {error && items !== null && <div className="error">{error}</div>}
      {items === null && !error && <Loading />}
      {items !== null && items.length === 0 && <Empty icon="notices">まだお知らせはありません。</Empty>}

      {items !== null && items.length > 0 && (
        <div className="card pn-list">
          {items.map((m) => {
            const d = details[m.id]
            const isOpen = open === m.id
            const day = dayParts(m.received_at)
            return (
              <div key={m.id} className={`pn-item${isOpen ? ' open' : ''}${me.is_admin && m.visible === false ? ' pn-hidden' : ''}`}>
                <button className="pn-head" aria-expanded={isOpen} onClick={() => toggle(m.id)}>
                  <span className="when">
                    {day ? (
                      <>
                        <b>{day.date}</b>
                        <small>{day.weekday}</small>
                      </>
                    ) : null}
                  </span>
                  <span className="pn-main">
                    <span className="pn-title">
                      {m.title}
                      {m.has_attachments && (
                        <span role="img" aria-label="添付ファイルあり">
                          <Icon name="clip" size={16} />
                        </span>
                      )}
                    </span>
                    <small>
                      {m.sender} ・ {dateText(m.received_at)}
                    </small>
                    {me.is_admin && (
                      <small>
                        {m.visible ? 'メンバーに表示' : 'メンバーには非表示'}
                        {m.recipients_students != null && `（宛先の学生 ${m.recipients_students}人）`}
                        {!m.detail_ok && '・本文は未取得'}
                      </small>
                    )}
                  </span>
                  <Icon name="chevronRight" className="chev" />
                </button>
                {isOpen && (
                  <div className="pn-body">
                    {!d ? (
                      <Loading />
                    ) : (
                      <>
                        {d.body ? (
                          <p className="pn-text">
                            <Linkified text={d.body} />
                          </p>
                        ) : (
                          <p className="muted">{d.detail_ok === false ? '本文は取り込んでいません。' : '本文はありません。'}</p>
                        )}
                        {d.urls.length > 0 && (
                          <p>
                            {d.urls.map((u) => (
                              <a key={u} href={u} target="_blank" rel="noreferrer noopener" className="pn-url">
                                {u}
                              </a>
                            ))}
                          </p>
                        )}
                        {d.attachments.length > 0 && (
                          <ul className="pn-files">
                            {d.attachments.map((a) => (
                              <li key={a.index}>
                                <Icon name="clip" size={16} />
                                {a.available ? (
                                  <a href={api.portalFileUrl(d.id, a.index)} target="_blank" rel="noreferrer">
                                    {a.name}
                                  </a>
                                ) : (
                                  <span className="muted">{a.name}（取り込めませんでした）</span>
                                )}
                                {a.size ? <small className="file-meta">{sizeText(a.size)}</small> : null}
                              </li>
                            ))}
                          </ul>
                        )}
                        {d.posted_to && <p className="muted">掲示期間：{dateText(d.posted_to)} まで</p>}
                        {me.is_admin && (
                          <div className="seg pn-vis" role="group" aria-label="メンバーへの表示">
                            {(['auto', 'show', 'hide'] as const).map((v) => (
                              <button
                                key={v}
                                className={(m.visibility ?? 'auto') === v ? 'on' : ''}
                                onClick={() => setVisibility(m.id, v)}
                              >
                                {VIS_LABEL[v]}
                              </button>
                            ))}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
      <p className="muted cal-foot">元のお知らせは大学のポータルで見られます。</p>
    </>
  )
}
