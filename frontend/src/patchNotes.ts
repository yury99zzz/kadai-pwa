// パッチノート（spec「パッチノート」）。表示用の型と整形だけ。
export type PatchNote = { id: string; date: string; title: string; summary: string; items: string[] }

/** 「2026-12-03」→「2026年12月3日」。形式が違えばそのまま返す。 */
export function formatPatchDate(date: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date)
  return m ? `${m[1]}年${Number(m[2])}月${Number(m[3])}日` : date
}

/** 通知のリンク（/patch-notes#<id>）の # 以降から、開くパッチのIDを取り出す。 */
export function patchIdFromHash(hash: string): string {
  try { return decodeURIComponent(hash.replace(/^#/, '')) } catch { return '' }
}
