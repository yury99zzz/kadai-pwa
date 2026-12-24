// 小テストの受験前の条件（QuizInfo）を、画面に出す文言にする。表示の判定だけの純粋な関数。

import type { QuizInfo } from './api'

export type InfoRow = { label: string; value: string }
export type Warning = { level: 'danger' | 'warn' | 'info'; text: string }

export function formatSeconds(sec: number): string {
  if (sec % 3600 === 0) return `${sec / 3600}時間`
  if (sec >= 3600) return `${Math.floor(sec / 3600)}時間${Math.round((sec % 3600) / 60)}分`
  if (sec % 60 === 0) return `${sec / 60}分`
  return `${Math.floor(sec / 60)}分${sec % 60}秒`
}

export function attemptsText(a: QuizInfo['attempts']): string {
  if (!a) return '不明'
  if (a.unlimited) return a.completed ? `回数制限なし（${a.completed}回受験済み）` : '回数制限なし'
  const used = a.completed ?? 0
  if (a.max !== null && a.max <= 1) return used >= 1 ? '1回のみ（使用済み）' : '1回のみ'
  if (a.max !== null && a.remaining !== null) return `あと${a.remaining}回（全${a.max}回・${used}回受験済み）`
  if (a.remaining !== null) return `あと${a.remaining}回`
  return '不明'
}

/** 表に出す行。分からない項目は出さない（「不明」で埋めない） */
export function infoRows(info: QuizInfo): InfoRow[] {
  const rows: InfoRow[] = []
  rows.push({ label: '受験回数', value: attemptsText(info.attempts) })
  rows.push({ label: '制限時間', value: info.time_limit_seconds ? formatSeconds(info.time_limit_seconds) : 'なし' })
  if (info.question_count !== null) rows.push({ label: '問題数', value: `${info.question_count}問` })
  if (info.points_possible !== null) rows.push({ label: '配点', value: `${info.points_possible}点` })
  if (info.one_at_a_time) {
    rows.push({ label: '出題', value: info.allow_backtracking === false ? '1問ずつ（前の問題へは戻れません）' : '1問ずつ（戻れます）' })
  } else if (info.one_at_a_time === false) {
    rows.push({ label: '出題', value: '全問を1画面で表示' })
  }
  if (info.attempts?.cooling_seconds) rows.push({ label: '再受験まで', value: `${formatSeconds(info.attempts.cooling_seconds)}あける` })
  return rows
}

/** 3列の升目で、値が何列分を使うか。長い値は途中で折らず、列をまたいで1行に収める */
export function factSpan(value: string): 1 | 2 | 3 {
  return value.length <= 6 ? 1 : value.length <= 13 ? 2 : 3
}

/** 回数を使い切って、もう受けられないか。Canvas は最後の1回を受けている途中も「残り0回」と返すので、途中なら false */
export function usedUp(info: QuizInfo): boolean {
  const a = info.attempts
  return !!a && !a.unlimited && a.remaining === 0 && info.status !== 'untaken' && info.status !== 'in_progress'
}

/** 受ける前に知っておきたい注意。1回のみ・残り1回・戻れない・アクセスコード・IP制限・複数セッション検出 */
export function warnings(info: QuizInfo): Warning[] {
  const out: Warning[] = []
  const a = info.attempts
  if (a && !a.unlimited) {
    if (a.remaining === 0) {
      if (usedUp(info)) out.push({ level: 'info', text: '受験できる回数を使い切っています。' })
    }
    else if ((a.max !== null && a.max <= 1) || a.remaining === 1) {
      out.push({ level: 'danger', text: 'この小テストは、あと1回しか受けられません。開始すると、途中でやめても1回として数えられることがあります。' })
    }
  }
  if (info.one_at_a_time && info.allow_backtracking === false) {
    out.push({ level: 'warn', text: '前の問題へは戻れません。次へ進むと、その問題の答えは変えられません。' })
  }
  if (info.time_limit_seconds) {
    out.push({ level: 'warn', text: `制限時間は${formatSeconds(info.time_limit_seconds)}です。開始するとすぐに時間が進みます。` })
  }
  if (info.access_code_required) out.push({ level: 'warn', text: 'アクセスコードが必要です（先生から案内されたもの）。' })
  if (info.ip_restricted) out.push({ level: 'warn', text: 'IPアドレスの制限があります。学内など、許可された回線からでないと受けられないことがあります。' })
  if (info.multiple_session_detection) {
    out.push({ level: 'info', text: '同じ受験を複数の端末・タブで開くと、記録に残ります。1つの画面だけで受けてください。' })
  }
  return out
}

/** 条件を読めなかった時の案内 */
export function unavailableText(info: QuizInfo): string {
  switch (info.reason) {
    case 'locked':
      return 'まだ受けられない時期（または期間外）です。解放されると、ここに受験前の条件が出ます。'
    case 'no_token':
      return '条件を表示するには、Canvasとの連携が必要です（設定から連携できます）。'
    default:
      return '条件を読み込めませんでした。受ける前に、Canvasの画面で回数と制限時間を確認してください。'
  }
}
