// 画面の共通の部品（見出し・戻る・空の時・読み込み中）。見た目のルールは styles.css の先頭
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import Icon, { type IconName } from './Icon'

type Back = { to: string; label: string } | { onClick: () => void; label: string }

/** 画面の見出し。下の画面（詳細・設定など）は、上に「‹ 親の画面」を出す */
export function PageHeader({ title, back, action }: { title: ReactNode; back?: Back; action?: ReactNode }) {
  return (
    <header className="top">
      {back &&
        ('to' in back ? (
          <Link className="back" to={back.to}>
            <Icon name="chevronLeft" size={20} />
            {back.label}
          </Link>
        ) : (
          <button type="button" className="back" onClick={back.onClick}>
            <Icon name="chevronLeft" size={20} />
            {back.label}
          </button>
        ))}
      <h1>{title}</h1>
      {action}
    </header>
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
export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="load-error" role="alert">
      <div className="error">{message}</div>
      <button type="button" onClick={onRetry}>
        <Icon name="refresh" />
        もう一度読み込む
      </button>
    </div>
  )
}

/** カードの見出し（アイコン＋名前） */
export function CardTitle({ icon, children }: { icon: IconName; children: ReactNode }) {
  return (
    <h2 className="card-title">
      <Icon name={icon} />
      {children}
    </h2>
  )
}
