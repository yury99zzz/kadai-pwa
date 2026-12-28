// PDF を描くライブラリ（PDF.js）の設定。PDF を開く所はどこもここを通す
import * as pdfjsLib from 'pdfjs-dist'
import type { DocumentInitParameters } from 'pdfjs-dist/types/src/display/api'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.js?url'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

// 文字の対応表と標準の書体。これがないと、日本語の書体を埋め込んでいない PDF で文字が消える。
// ビルドの時に /pdfjs/ へ写す（vite.config.ts）。必要な分だけ、開いた時に読まれる
const DATA = import.meta.env.DEV ? '/node_modules/pdfjs-dist/' : '/pdfjs/'

export function openPdf(source: DocumentInitParameters): ReturnType<typeof pdfjsLib.getDocument> {
  return pdfjsLib.getDocument({
    cMapUrl: `${location.origin}${DATA}cmaps/`,
    cMapPacked: true,
    // 細工した PDF の書体から JavaScript を動かされる弱点（CVE-2024-4367）を塞ぐ。source からも外せないよう下で固定する
    standardFontDataUrl: `${location.origin}${DATA}standard_fonts/`,
    ...source,
    isEvalSupported: false,
  })
}

// Read only the requested slices, including on browsers without blob URL Range support.
export function localPdf(file: Blob) {
  const range = new pdfjsLib.PDFDataRangeTransport(file.size, new Uint8Array())
  const task = openPdf({ range, disableStream: true, disableAutoFetch: true, rangeChunkSize: 1024 * 1024 })
  range.requestDataRange = (start, end) => {
    void file.slice(start, end).arrayBuffer().then(data => {
      if (data.byteLength !== end - start) throw Error('PDFを読み込めません')
      range.onDataRange(start, new Uint8Array(data))
    }).catch(() => { void task.destroy() })
  }
  return task
}

export async function inspectBook(file: File) {
  if (!(await file.slice(0, 1024).text()).includes('%PDF-')) throw Error('PDFを選んでください')
  const tail = await file.slice(Math.max(0, file.size - 65536)).text()
  if (!tail.includes('%%EOF')) throw Error('PDFの末尾がありません')
  const task = localPdf(file)
  try {
    const pdf = await task.promise
    const page = await pdf.getPage(1)
    await pdf.getPage(pdf.numPages)
    const canvas = document.createElement('canvas')
    const view = page.getViewport({ scale: 168 / page.getViewport({ scale: 1 }).height })
    canvas.width = Math.min(336, view.width)
    canvas.height = 168
    await page.render({ canvasContext: canvas.getContext('2d')!, viewport: view }).promise
    return { cover: canvas.toDataURL('image/jpeg', 0.85), pages: pdf.numPages }
  } finally { await task.destroy() }
}
