// 提出用PDFのファイル名（spec「提出用PDFの作成」）。
// 構造力学の先生のルール：
//   授業内演習 … 学生番号下5桁－第〇回（写真1枚につき1ファイル。2枚以上の時だけ末尾に－Ｎｏ．〇＝何枚目か）
//   課題       … 学生番号下5桁－Ｎｏ．〇（課題番号。1つの提出先に1枚）
// 学生番号以外は全角（ルールのPDFの例と同じ形）。

export type SubmissionKind =
  | { kind: 'exercise'; lecture: number }
  | { kind: 'kadai'; no: number }

// 対象のコース。今は構造力学だけ
const TARGET_COURSE = '構造力学'

const EXERCISE_RE = /^第\s*(\d+)\s*回\s*授業内演習$/
const KADAI_RE = /^課題\s*No\.?\s*(\d+)$/i

/** 全角・半角の揺れをそろえる（「第０２回」→「第02回」、「Ｎｏ．」→「No.」）。 */
function normalize(s: string): string {
  return s.normalize('NFKC').replace(/　/g, ' ').trim()
}

/** 数字を全角にする（先頭の0は落とす：2 → ２、12 → １２）。 */
export function toFullWidthNumber(n: number): string {
  return String(n).replace(/[0-9]/g, (d) => String.fromCharCode(d.charCodeAt(0) + 0xfee0))
}

/**
 * 提出用PDFを作れる課題か。作れるなら種類と番号を返す。
 * コース名に「構造力学」が入り、課題名が「第〇回授業内演習」か「課題Ｎｏ．〇」の形の課題だけ。
 * クイズなど PDF で出さないものは対象外。
 */
export function parseSubmission(
  courseName: string,
  title: string,
  type: string,
): SubmissionKind | null {
  if (type !== 'assignment' || !normalize(courseName).includes(TARGET_COURSE)) return null
  const t = normalize(title)
  const ex = EXERCISE_RE.exec(t)
  if (ex) return { kind: 'exercise', lecture: Number(ex[1]) }
  const kd = KADAI_RE.exec(t)
  if (kd) return { kind: 'kadai', no: Number(kd[1]) }
  return null
}

/** 学生番号の下5桁として正しいか。 */
export function isStudentNumber(s: string): boolean {
  return /^\d{5}$/.test(s)
}

/** 写真の枚数ぶんのファイル名（拡張子なし）。課題は1枚だけ。 */
export function buildFileNames(studentNumber: string, sub: SubmissionKind, count: number): string[] {
  if (sub.kind === 'kadai') {
    return [`${studentNumber}－Ｎｏ．${toFullWidthNumber(sub.no)}`]
  }
  const base = `${studentNumber}－第${toFullWidthNumber(sub.lecture)}回`
  // 何枚目かを付けるのは「解答が複数ページにわたる場合」だけ（ルールのPDFの本文）
  if (count === 1) return [base]
  return Array.from(
    { length: count },
    (_, i) =>
      `${base}－Ｎｏ．${toFullWidthNumber(i + 1)}`,
  )
}

/** 課題は1枚、演習・決まった名前がない課題は何枚でも（1回の提出は20ファイルまで）。 */
export function maxPhotos(sub: SubmissionKind | null): number {
  return sub?.kind === 'kadai' ? 1 : 20
}

/** 1回に提出できる合計の大きさ（サーバーの上限と同じ）。 */
export const MAX_TOTAL_BYTES = 20 * 1024 * 1024

export function isPdf(f: { name: string; type: string }): boolean {
  return f.type === 'application/pdf' || /\.pdf$/i.test(f.name)
}

/**
 * 名前の決まりがない課題の、提出するファイル名（拡張子なし）。選んだファイルの名前をそのまま使う。
 * iPhone の写真はどれも image.jpg などの同じ名前になるので、同じ名前には番号を付ける。
 */
export function plainFileNames(files: { name: string }[]): string[] {
  const used = new Map<string, number>()
  return files.map((f) => {
    const base = f.name.replace(/\.[^.]+$/, '').trim() || '提出'
    const n = (used.get(base) ?? 0) + 1
    used.set(base, n)
    return n === 1 ? base : `${base}（${n}）`
  })
}

// 学生番号はこの端末の中にだけ保存する（サーバーには送らない）。本人が手で入力する。
// 2026-09-29 まで Canvas のメールアドレスの数字から自動で入れていたが、メールの数字は
// 「入学年2桁＋学生番号の末尾3桁」で下5桁ではなかった（25B31203 → メールは25203、正しくは31203）。
// 自動で入った間違った番号が残らないよう、保存場所を新しくして全員に入れ直してもらう
const STORAGE_KEY = 'kadai.studentNumber.v2'
const OLD_KEYS = ['kadai.studentNumber', 'kadai.studentNumber.autoDone']

function dropOldKeys(): void {
  try {
    for (const k of OLD_KEYS) localStorage.removeItem(k)
  } catch {
    // 消せなくても新しい保存場所は使わないので問題ない
  }
}

export function loadStudentNumber(): string {
  dropOldKeys()
  try {
    return localStorage.getItem(STORAGE_KEY) ?? ''
  } catch {
    return ''
  }
}

export function saveStudentNumber(value: string): void {
  try {
    if (value) localStorage.setItem(STORAGE_KEY, value)
    else localStorage.removeItem(STORAGE_KEY)
  } catch {
    // 保存できない環境（プライベートブラウズなど）では毎回入力してもらう
  }
}
