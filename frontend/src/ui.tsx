// 画面の共通の部品（見出し・戻る・空の時・読み込み中）。見た目のルールは styles.css の先頭
import { useEffect, useRef, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'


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
    document.title = title ? `${title} - Strokely` : 'Strokely'
  }, [title])
  return ref
}

export function PageHeader({ title, back, action, side }: { title: ReactNode; back?: Back; action?: ReactNode; side?: ReactNode }) {
  const heading = usePageTitle(typeof title === 'string' ? title : null)
  return (
    <>
      <header className={back ? 'top child' : 'top'}>
        {back && ('to' in back
          ? <Link className="back" aria-label={back.label} to={back.to}><Icon name="chevronLeft" size={20} /></Link>
          : <button className="back" aria-label={back.label} onClick={back.onClick}><Icon name="chevronLeft" size={20} /></button>)}
        <h1 ref={heading} tabIndex={-1}>{title}</h1>
        {side}
        {action}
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
