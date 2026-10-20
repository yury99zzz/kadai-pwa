// 写真1枚を PDF 1つにする（spec「提出用PDFの作成」）。すべて端末の中で行い、サーバーには送らない。
//
// 写真は一度ブラウザで描き直してから PDF に入れる。
//   - iPhone の写真は「横向きで保存し、向きの情報を別に持つ」ので、そのまま PDF に入れると
//     ページが横倒しになる。ブラウザで描くと向きの情報どおりに描かれる
//   - HEIC など PDF に直接入れられない形式も JPEG になる
// 画素数は変えない。ただし iPhone の Safari は一度に描ける画像に上限（約1,670万画素）があり、
// 24MP・48MP の写真はそのままだと描けないので、比率を保ったまま上限に収まるよう縮める（切り取りはしない）。

const MAX_PIXELS = 16_000_000
const JPEG_QUALITY = 0.92
// PDF のページ幅（A4 の幅 595pt）。高さは写真の比率に合わせる
const PAGE_WIDTH = 595

/** 写真の縦横を、Safari の上限に収まる大きさにする（比率は保つ）。 */
export function fitPixels(width: number, height: number, max = MAX_PIXELS): { width: number; height: number } {
  const area = width * height
  if (area <= max) return { width, height }
  const scale = Math.sqrt(max / area)
  return { width: Math.floor(width * scale), height: Math.floor(height * scale) }
}

async function decode(file: Blob): Promise<ImageBitmap | HTMLImageElement> {
  if ('createImageBitmap' in window) {
    try {
      // 向きの情報（EXIF）どおりに読む
      return await createImageBitmap(file, { imageOrientation: 'from-image' })
    } catch {
      // 読めない形式は <img> で試す
    }
  }
  const url = URL.createObjectURL(file)
  try {
    const img = new Image()
    img.src = url
    await img.decode()
    return img
  } finally {
    URL.revokeObjectURL(url)
  }
}

/** 写真を向きどおりに描き直して JPEG にする。 */
async function toJpeg(file: Blob): Promise<{ bytes: ArrayBuffer; width: number; height: number }> {
  const image = await decode(file)
  const srcW = 'naturalWidth' in image ? image.naturalWidth : image.width
  const srcH = 'naturalHeight' in image ? image.naturalHeight : image.height
  const { width, height } = fitPixels(srcW, srcH)

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('画像を描けませんでした')
  ctx.fillStyle = '#ffffff' // 透過のある画像でも背景を白にする
  ctx.fillRect(0, 0, width, height)
  ctx.drawImage(image, 0, 0, width, height)
  if ('close' in image) image.close()

  const blob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY),
  )
  // メモリを早めに返す（iPhone は大きな canvas をいくつも持てない）
  canvas.width = 0
  canvas.height = 0
  if (!blob) throw new Error('画像をJPEGにできませんでした')
  return { bytes: await blob.arrayBuffer(), width, height }
}

/** 写真1枚から、1ページの PDF を作る。 */
/** 画面が古い版のままで、部品を読み込めなかった（アプリを読み込み直せば直る）。 */
export class StaleAppError extends Error {}

export async function photoToPdf(photo: Blob, fileName: string): Promise<File> {
  // PDF を作る部品はこの時だけ読み込む（普段の起動を重くしない）
  let PDFDocument: typeof import('pdf-lib').PDFDocument
  try {
    ;({ PDFDocument } = await import('pdf-lib'))
  } catch {
    throw new StaleAppError('アプリの新しい版があります。読み込み直すので、もう一度お試しください。')
  }
  const { bytes, width, height } = await toJpeg(photo)

  const pdf = await PDFDocument.create()
  pdf.setTitle(fileName)
  const jpg = await pdf.embedJpg(bytes)
  const pageHeight = (PAGE_WIDTH * height) / width
  const page = pdf.addPage([PAGE_WIDTH, pageHeight])
  page.drawImage(jpg, { x: 0, y: 0, width: PAGE_WIDTH, height: pageHeight })
  const out = await pdf.save()
  // pdf-lib の出力（Uint8Array）を ArrayBuffer 型の配列にそろえてからファイルにする
  return new File([new Uint8Array(out)], `${fileName}.pdf`, { type: 'application/pdf' })
}
