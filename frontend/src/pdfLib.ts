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
    standardFontDataUrl: `${location.origin}${DATA}standard_fonts/`,
    ...source,
  })
}
