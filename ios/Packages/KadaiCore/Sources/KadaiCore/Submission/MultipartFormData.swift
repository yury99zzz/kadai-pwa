import Foundation

/// サーバーへ提出（直接提出 / 予約提出）する PDF 1 ファイル。
public struct PDFUploadFile: Sendable, Equatable {
    public var name: String
    public var data: Data

    public init(name: String, data: Data) {
        self.name = name
        self.data = data
    }
}

public enum SubmissionValidationError: Error, Equatable, LocalizedError {
    case empty
    case tooManyFiles(max: Int)
    case tooLarge(maxBytes: Int)
    case invalidPDF(name: String)
    case invalidFileName(name: String)

    public var errorDescription: String? {
        switch self {
        case .empty:
            return "提出する PDF ファイルがありません"
        case .tooManyFiles(let max):
            return "ファイルは最大 \(max) 個までです"
        case .tooLarge(let maxBytes):
            return "ファイルが大きすぎます（合計 \(maxBytes / (1024 * 1024))MB まで）"
        case .invalidPDF(let name):
            return "PDF ではないファイルが含まれています（\(name)）"
        case .invalidFileName(let name):
            return "PDF のファイル名が正しくありません（\(name)）"
        }
    }
}

/// FastAPI（POST /api/assignments/{id}/submit, /schedule-submit）向けの multipart/form-data 生成器。
public enum MultipartFormData {
    public static let maxFiles = 20
    public static let maxTotalBytes = 20 * 1024 * 1024
    private static let pdfMagic: [UInt8] = [0x25, 0x50, 0x44, 0x46, 0x2D] // "%PDF-"

    public static func validate(_ files: [PDFUploadFile]) throws {
        guard !files.isEmpty else { throw SubmissionValidationError.empty }
        guard files.count <= maxFiles else { throw SubmissionValidationError.tooManyFiles(max: maxFiles) }

        var total = 0
        for file in files {
            let trimmed = file.name.trimmingCharacters(in: .whitespacesAndNewlines)
            guard trimmed.lowercased().hasSuffix(".pdf"),
                  trimmed.count > 4,
                  trimmed.count <= 200,
                  !trimmed.contains("/"),
                  !trimmed.contains("\\"),
                  !trimmed.contains("\r"),
                  !trimmed.contains("\n") else {
                throw SubmissionValidationError.invalidFileName(name: file.name)
            }
            guard file.data.count >= pdfMagic.count,
                  Array(file.data.prefix(pdfMagic.count)) == pdfMagic else {
                throw SubmissionValidationError.invalidPDF(name: file.name)
            }
            total += file.data.count
            if total > maxTotalBytes {
                throw SubmissionValidationError.tooLarge(maxBytes: maxTotalBytes)
            }
        }
    }

    /// 全角日本語ファイル名（31356－第２回－Ｎｏ．１.pdf 等）が文字化けしないよう
    /// filename と RFC 5987 filename* の両方を出力する。
    public static func build(
        files: [PDFUploadFile],
        fieldName: String = "files",
        boundary: String = "KadaiBoundary-\(UUID().uuidString)"
    ) throws -> (contentType: String, body: Data) {
        try validate(files)

        var body = Data()
        let crlf = Data("\r\n".utf8)
        for file in files {
            let escaped = file.name.replacingOccurrences(of: "\"", with: "_")
            let rfc5987 = percentEncodeRFC5987(file.name)
            body.append(Data("--\(boundary)\r\n".utf8))
            body.append(Data("Content-Disposition: form-data; name=\"\(fieldName)\"; filename=\"\(escaped)\"; filename*=UTF-8''\(rfc5987)\r\n".utf8))
            body.append(Data("Content-Type: application/pdf\r\n\r\n".utf8))
            body.append(file.data)
            body.append(crlf)
        }
        body.append(Data("--\(boundary)--\r\n".utf8))
        return ("multipart/form-data; boundary=\(boundary)", body)
    }

    private static func percentEncodeRFC5987(_ input: String) -> String {
        var out = ""
        for byte in input.utf8 {
            let isUnreserved =
                (byte >= 0x30 && byte <= 0x39) || // 0-9
                (byte >= 0x41 && byte <= 0x5A) || // A-Z
                (byte >= 0x61 && byte <= 0x7A) || // a-z
                byte == 0x2D || byte == 0x2E || byte == 0x5F || byte == 0x7E // - . _ ~
            if isUnreserved {
                out.append(Character(UnicodeScalar(byte)))
            } else {
                out.append(String(format: "%%%02X", byte))
            }
        }
        return out
    }
}
