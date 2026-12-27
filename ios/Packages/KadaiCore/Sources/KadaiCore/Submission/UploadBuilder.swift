#if canImport(UIKit) && canImport(PDFKit)
import Foundation
import ImageIO
import UIKit

/// 提出するファイル 1 つの元。写真は圧縮されたままの形で持ち、PDF にする時に 1 枚ずつ開く。
public enum UploadSource: Sendable {
    case pdf(Data)
    case photo(Data)

    public var byteCount: Int {
        switch self {
        case .pdf(let d), .photo(let d): return d.count
        }
    }
}

public enum UploadBuilder {
    /// PDF はそのまま、写真は 1 枚ずつ PDF にする。合計 20MB を超える時は写真を小さくして作り直す。
    public static func build(_ sources: [UploadSource], names: [String]) throws -> [PDFUploadFile] {
        guard sources.count == names.count else { throw PDFBuildError.countMismatch }
        // (長い辺の画素数, JPEG の品質)。1 段目は A4 を 300dpi で撮った大きさ
        let steps: [(Int, CGFloat)] = [(3508, 0.82), (3000, 0.62), (2400, 0.45)]
        var files: [PDFUploadFile] = []
        for (side, quality) in steps {
            files = try zip(sources, names).map { source, name in
                switch source {
                case .pdf(let data):
                    return PDFUploadFile(name: name, data: data)
                case .photo(let data):
                    let pdf = autoreleasepool {
                        downsampled(data, maxSide: side)
                            .flatMap { SubmissionPDFBuilder.makeSinglePagePDF(from: $0, jpegQuality: quality) }
                    }
                    guard let pdf else { throw PDFBuildError.renderFailed(name: name) }
                    return PDFUploadFile(name: name, data: pdf)
                }
            }
            if files.reduce(0, { $0 + $1.data.count }) <= MultipartFormData.maxTotalBytes { break }
        }
        try MultipartFormData.validate(files)
        return files
    }

    /// 受け取った写真を、抱えておける大きさにする。画像でなければ nil。
    /// 小さいものはそのまま、大きいものは提出に使う大きさの JPEG にする（共有拡張はメモリが少ないため）。
    public static func shrinkPhoto(_ data: Data, threshold: Int = 3_000_000, maxSide: Int = 3508) -> Data? {
        autoreleasepool { () -> Data? in
            guard let source = CGImageSourceCreateWithData(data as CFData, nil),
                  CGImageSourceCopyPropertiesAtIndex(source, 0, nil) != nil else { return nil }
            if data.count <= threshold { return data }
            guard let image = downsampled(data, maxSide: maxSide) else { return nil }
            // 透けた所は白にしてから JPEG にする
            return SubmissionPDFBuilder.normalizeImage(image).jpegData(compressionQuality: 0.9)
        }
    }

    /// 一覧に出す小さい画像（向きは正してある）。画像でなければ nil
    public static func thumbnail(_ data: Data, maxSide: Int = 240) -> UIImage? {
        autoreleasepool { downsampled(data, maxSide: maxSide) }
    }

    /// 原寸を丸ごと展開せず、必要な大きさで読み込む（向きも正す）。
    static func downsampled(_ data: Data, maxSide: Int) -> UIImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: maxSide,
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
        return UIImage(cgImage: image)
    }
}
#endif
