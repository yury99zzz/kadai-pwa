#if canImport(UIKit) && canImport(PDFKit)
import Foundation
import PDFKit
import UIKit

public enum PDFBuildError: Error, Equatable, LocalizedError {
    case countMismatch
    case renderFailed(name: String)

    public var errorDescription: String? {
        switch self {
        case .countMismatch:
            return "画像とファイル名の数が一致しません"
        case .renderFailed(let name):
            return "PDF を生成できませんでした（\(name)）"
        }
    }
}

/// オンデバイス専用の PDF 生成器（写真・PDF は端末内のみで処理する）。
/// 24MP / 48MP 写真も比率維持のまま 1,670 万画素以内に縮小し、EXIF 向きを正立に焼き直す。
public enum SubmissionPDFBuilder {
    public static let maxPixels: CGFloat = 16_700_000
    public static let maxPDFPageDimension: CGFloat = 1440

    /// EXIF Orientation を正立方向に焼き直し、1,670 万画素を超える場合のみ比率を維持して縮小する（切り取りなし）。
    public static func normalizeImage(_ image: UIImage) -> UIImage {
        let pixelW = max(1, image.size.width * image.scale)
        let pixelH = max(1, image.size.height * image.scale)
        let totalPixels = pixelW * pixelH
        let ratio = totalPixels > maxPixels ? sqrt(maxPixels / totalPixels) : 1.0
        let targetSize = CGSize(
            width: max(1, floor(pixelW * ratio)),
            height: max(1, floor(pixelH * ratio))
        )

        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let renderer = UIGraphicsImageRenderer(size: targetSize, format: format)
        return renderer.image { ctx in
            UIColor.white.setFill()
            ctx.fill(CGRect(origin: .zero, size: targetSize))
            image.draw(in: CGRect(origin: .zero, size: targetSize))
        }
    }

    /// 1 枚の画像を 1 ページ PDF（先頭 `%PDF-`）に変換する。
    public static func makeSinglePagePDF(from image: UIImage, jpegQuality: CGFloat = 0.82) -> Data? {
        autoreleasepool {
            let normalized = normalizeImage(image)
            guard let jpegData = normalized.jpegData(compressionQuality: jpegQuality),
                  let compressed = UIImage(data: jpegData) else {
                return nil
            }
            let rawW = max(1, compressed.size.width)
            let rawH = max(1, compressed.size.height)
            let maxSide = max(rawW, rawH)
            let pageScale = maxSide > maxPDFPageDimension ? (maxPDFPageDimension / maxSide) : 1.0
            let bounds = CGRect(
                origin: .zero,
                size: CGSize(width: floor(rawW * pageScale), height: floor(rawH * pageScale))
            )

            let renderer = UIGraphicsPDFRenderer(bounds: bounds)
            return renderer.pdfData { ctx in
                ctx.beginPage()
                compressed.draw(in: bounds)
            }
        }
    }

    /// 複数画像をそれぞれ 1 ファイルの PDF に変換する。合計 20MB を超える場合は品質を下げて再圧縮する。
    public static func buildPDFs(from images: [UIImage], fileNames: [String]) throws -> [PDFUploadFile] {
        guard images.count == fileNames.count else { throw PDFBuildError.countMismatch }

        let qualities: [CGFloat] = [0.82, 0.62, 0.45]
        var lastBuilt: [PDFUploadFile] = []

        for quality in qualities {
            var current: [PDFUploadFile] = []
            current.reserveCapacity(images.count)
            var totalBytes = 0
            for (img, name) in zip(images, fileNames) {
                guard let data = makeSinglePagePDF(from: img, jpegQuality: quality) else {
                    throw PDFBuildError.renderFailed(name: name)
                }
                totalBytes += data.count
                current.append(PDFUploadFile(name: name, data: data))
            }
            lastBuilt = current
            if totalBytes <= MultipartFormData.maxTotalBytes {
                try MultipartFormData.validate(current)
                return current
            }
        }

        try MultipartFormData.validate(lastBuilt)
        return lastBuilt
    }
}
#endif
