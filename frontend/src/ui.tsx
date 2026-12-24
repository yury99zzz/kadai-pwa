// 画面の共通の部品（見出し・戻る・空の時・読み込み中）。見た目のルールは styles.css の先頭
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'


import Icon, { type IconName } from './Icon'

type Back = { to: string; label: string } | { onClick: () => void; label: string }

let firstPage = true

/** 画面が変わったら、読み上げとキーボードの位置を見出しに移し、タブの名前も画面の名前にする */
export function usePageTitle(title: string | null) {
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    // アプリを開いた直後は、ブラウザの普通の位置のままにする
    if (!firstPage) ref.current?.focus({ preventScroll: true })
    firstPage = false
  }, [])
  useEffect(() => {
    document.title = title ? `${title} - 課題リマインダー` : '課題リマインダー'
  }, [title])
  return ref
}

// 途中で改行すると読みにくいまとまり（カタカナ・英数字と単位）で分ける
const WORDS = /[（「]?[ァ-ヶー]{2,9}[、。）」]*|[0-9A-Za-z.:/]+(?:時間|分|日|週|件|つ|限|コマ|号館[0-9]*)?[、。）」]*|\s|[（「]?.[、。）」]*/gu

/** まとまりごとに、すっと出てくる文。読み上げには親の aria-label を使う */
export function Typed({ text, from = 0 }: { text: string; from?: number }) {
  return (
    <>
      {(text.match(WORDS) ?? []).map((w, i) => (
        <span key={i} className="w" aria-hidden="true" style={{ animationDelay: `${Math.min(from + i * 28, 320)}ms` }}>
          {w}
        </span>
      ))}
    </>
  )
}

/**
 * 画面の見出し。下の画面（詳細・設定など）は、上に「‹ 親の画面」を出す。
 * lead を渡すと、画面の名前の代わりに「いま一番知りたいこと」の文を大きく出す（名前は読み上げとタブに残る）
 */
/** lead は見出しの2行。side を渡すと2行目を小さくし、その右に side を置く（一覧を上に出したい課題の画面） */
export function PageHeader({ title, back, action, lead, side }: { title: ReactNode; back?: Back; action?: ReactNode; lead?: [string, string]; side?: ReactNode }) {
  // アプリを開いた時だけ。画面を移る時は、前の画面の文字が滑ってくる（glyphs.ts）
  const [typing] = useState(useLocation().key === 'default')
  const heading = usePageTitle(typeof title === 'string' ? title : null)
  return (
    <>
      {back && (
        <div className="topbar">
          {'to' in back ? (
            <Link className="back" to={back.to}>
              <Icon name="chevronLeft" size={20} />
              {back.label}
            </Link>
          ) : (
            <button type="button" className="back" onClick={back.onClick}>
              <Icon name="chevronLeft" size={20} />
              {back.label}
            </button>
          )}
        </div>
      )}
      <header className={`top${lead ? ' lead' : ''}${side !== undefined ? ' tight' : ''}`}>
        {lead ? (
          <h1 ref={heading} tabIndex={-1} className={typing ? 'typing' : undefined} aria-label={`${title}。${lead[0]}${lead[1]}`}>
            {/* 数字だけが変わった時（1分ごと）は、出し直さずその場で変える */}
            <Fragment key={lead.join().replace(/\d+/g, '')}>
              <Typed text={lead[0]} />
              {lead[1] && (
                <em>
                  <Typed text={lead[1]} from={110} />
                </em>
              )}
            </Fragment>
          </h1>
        ) : (
          <h1 ref={heading} tabIndex={-1}>
            {title}
          </h1>
        )}
        {action}
        {side}
      </header>
    </>
  )
}

/**
 * 前の画面に戻る。通知などから直接開いて前の画面がない時は fallback へ。
 * react-router は history.state.idx に、アプリの中で何番目の画面かを入れている
 */
export function useBack(fallback: string): () => void {
  const navigate = useNavigate()
  return () => {
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0
    if (idx > 0) navigate(-1)
    else navigate(fallback, { replace: true })
  }
}

/** 一覧が空の時。アイコン・1行の文・次にやること */
export function Empty({ icon, children, action }: { icon: IconName; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <Icon name={icon} size={24} />
      <p>{children}</p>
      {action}
    </div>
  )
}

export function Loading() {
  return (
    <p className="muted loading" role="status">
      読み込み中…
    </p>
  )
}

/** 読み込めなかった時。理由と「もう一度」だけを出す（空の一覧や「読み込み中」と一緒に出さない） */
export function LoadError({
  message,
  onRetry,
  retryLabel = 'もう一度読み込む',
}: {
  message: string
  onRetry: () => void
  retryLabel?: string
}) {
  return (
    <div className="load-error" role="alert">
      <div className="error">{message}</div>
      <button type="button" onClick={onRetry}>
        <Icon name="refresh" />
        {retryLabel}
      </button>
    </div>
  )
}

/**
 * 下から出る入力画面。ブラウザの <dialog> を使う（フォーカスの閉じ込めと Esc は標準のもの）。
 * 外側を触っても閉じない（書きかけを失わないように。中の「やめる」で閉じる）
 */
export function Sheet({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    // 閉じたら、開いたボタンへ戻す（キーボードと読み上げで、画面の先頭に戻されないように）
    const from = document.activeElement
    d?.showModal()
    return () => {
      d?.close()
      if (from instanceof HTMLElement) from.focus({ preventScroll: true })
    }
  }, [])
  return (
    <dialog
      ref={ref}
      className="sheet"
      aria-label={label}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
    >
      {children}
    </dialog>
  )
}

/** カードの見出し */
export function CardTitle({ children }: { children: ReactNode }) {
  return <h2 className="card-title">{children}</h2>
}

/**
 * 押すとすぐ変わる設定の1行。左に名前（と補足）、右にスイッチ。行のどこを押しても切り替わる。
 * children は名前の下に出す、別に押せるもの（リンクなど）
 */
export function SwitchRow({
  id,
  label,
  note,
  checked,
  disabled,
  onChange,
  children,
}: {
  id: string
  label: ReactNode
  note?: ReactNode
  checked: boolean
  disabled?: boolean
  onChange: (on: boolean) => void
  children?: ReactNode
}) {
  return (
    <div className="switch-row">
      <label htmlFor={id}>
        <span>
          {label}
          {note && <small>{note}</small>}
        </span>
        <input
          id={id}
          type="checkbox"
          role="switch"
          className="switch"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
        />
      </label>
      {children}
    </div>
  )
}
