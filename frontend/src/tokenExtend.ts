// トークンの期限の自動延長の表示（spec「期限の自動延長」）。画面から切り離して、単体で試せるようにしている。
// 表示するのは期限・最後に延ばした日・うまくいっていない理由だけで、トークンそのものは扱わない。

import { daysLeftText, formatFull } from './time'

export type ExtendState = 'denied' | 'error' | null

type LinkLike = {
  auto_extend: boolean
  expires_at: string | null
  last_extended_at: string | null
  extend_state: string | null
}

export type ExtendNote = { tone: 'muted' | 'error'; text: string }

const WEEK_MS = 7 * 86_400_000

/** 期限が近いか（残り7日以内）。切れていても近い扱い。 */
export function isExpiringSoon(expiresAt: string, now: Date = new Date()): boolean {
  return new Date(expiresAt).getTime() - now.getTime() < WEEK_MS
}

/**
 * 連携欄の「連携の期限」の文と色。期限なし（期限が読めていない）なら null。
 * 延長が働いている間は赤くしない・貼り直しを求めない。うまくいっていない時だけ赤にして貼り直しを案内する。
 */
export function expiryNote(link: LinkLike, now: Date = new Date()): ExtendNote | null {
  if (!link.expires_at) return null
  const head = `連携の期限：${formatFull(link.expires_at)}（${daysLeftText(link.expires_at, now)}）。`
  const soon = isExpiringSoon(link.expires_at, now)

  if (!link.auto_extend) {
    return {
      tone: soon ? 'error' : 'muted',
      text: `${head}自動延長はオフです。期限が近づくと通知でお知らせします。切れる前にトークンを発行し直して貼り付けてください。`,
    }
  }
  if (link.extend_state === 'denied') {
    return {
      tone: 'error',
      text: `${head}このトークンでは期限を自動で延ばせませんでした。切れる前に、トークンを発行し直して貼り付けてください。`,
    }
  }
  if (link.extend_state === 'error') {
    return { tone: 'muted', text: `${head}一時的に延ばせませんでした。自動でやり直します。` }
  }
  if (soon) {
    return { tone: 'muted', text: `${head}まもなく自動で延ばします。貼り直しは要りません。` }
  }
  return { tone: 'muted', text: `${head}期限が近づくと自動で延びるので、貼り直しは要りません。` }
}

/** 「最後に延ばした日：…」。まだ延ばしていなければ null。 */
export function lastExtendedText(link: Pick<LinkLike, 'last_extended_at'>): string | null {
  return link.last_extended_at ? `最後に延ばした日：${formatFull(link.last_extended_at)}` : null
}

/** 管理画面の状況：全体の止め弁と、運用者のトークンの延長の状態。 */
export function adminExtendSummary(opts: {
  enabled: boolean
  lastExtendedAt: string | null
  state: string | null
}): { tone: 'muted' | 'error'; text: string } {
  if (!opts.enabled) {
    return { tone: 'muted', text: 'オフ（止め弁 TOKEN_AUTO_EXTEND_ENABLED=false。全員分が止まっています）' }
  }
  const last = opts.lastExtendedAt ? `・最後に延ばした日 ${formatFull(opts.lastExtendedAt)}` : '・まだ延ばしていません'
  if (opts.state === 'denied') {
    return { tone: 'error', text: `オン${last}・運用者のトークンでは更新できません（発行し直して.envを差し替えてください）` }
  }
  if (opts.state === 'error') {
    return { tone: 'muted', text: `オン${last}・運用者のトークンの延長が一時的に失敗しています（やり直します）` }
  }
  return { tone: 'muted', text: `オン${last}` }
}

/** 管理画面のメンバー1人分の自動延長の表示。連携していない人には使わない。 */
export function userExtendSummary(u: {
  canvas_auto_extend: boolean
  canvas_last_extended_at: string | null
  canvas_extend_state: string | null
}): { badge: string | null; text: string } {
  if (!u.canvas_auto_extend) return { badge: null, text: '自動延長：オフ' }
  const last = u.canvas_last_extended_at ? `・最後に延ばした日 ${formatFull(u.canvas_last_extended_at)}` : ''
  if (u.canvas_extend_state === 'denied') {
    return { badge: '自動延長ができません', text: `自動延長：オン（更新できない）${last}` }
  }
  if (u.canvas_extend_state === 'error') {
    return { badge: null, text: `自動延長：オン（一時的に失敗・やり直します）${last}` }
  }
  return { badge: null, text: `自動延長：オン${last}` }
}
