import Foundation

/// 提出用 PDF のファイル名（frontend/src/submission.ts と同じ規則）。
/// 構造力学の先生のルール：
///   授業内演習 … 学生番号下5桁－第〇回（1 枚の時。2 枚以上の時だけ末尾に－Ｎｏ．〇）
///   課題       … 学生番号下5桁－Ｎｏ．〇（1 つの提出先に 1 枚）
/// 学生番号以外は全角。
public enum SubmissionKind: Sendable, Equatable {
    case exercise(lecture: Int)
    case kadai(no: Int)
}

public enum SubmissionNaming {
    static let targetCourse = "構造力学"

    /// 全角・半角の揺れをそろえる（「第０２回」→「第02回」、「Ｎｏ．」→「No.」）。
    static func normalize(_ s: String) -> String {
        s.precomposedStringWithCompatibilityMapping
            .replacingOccurrences(of: "\u{3000}", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 数字を全角にする（先頭の 0 は落とす：2 → ２、12 → １２）。
    public static func toFullWidthNumber(_ n: Int) -> String {
        String(String(n).unicodeScalars.map { scalar -> Character in
            if scalar.value >= 0x30 && scalar.value <= 0x39, let s = Unicode.Scalar(scalar.value + 0xFEE0) {
                return Character(s)
            }
            return Character(scalar)
        })
    }

    private static func firstCapture(_ pattern: String, in text: String, options: NSRegularExpression.Options = []) -> Int? {
        guard let re = try? NSRegularExpression(pattern: pattern, options: options) else { return nil }
        let range = NSRange(text.startIndex..., in: text)
        guard let m = re.firstMatch(in: text, options: [], range: range), m.numberOfRanges >= 2,
              let r = Range(m.range(at: 1), in: text) else { return nil }
        return Int(text[r])
    }

    /// 提出用 PDF を作れる課題か。コース名に「構造力学」が入り、課題名が「第〇回授業内演習」か「課題Ｎｏ．〇」の形の課題だけ。
    public static func parseSubmission(courseName: String, title: String, type: String) -> SubmissionKind? {
        guard type == "assignment", normalize(courseName).contains(targetCourse) else { return nil }
        let t = normalize(title)
        if let n = firstCapture(#"^第\s*(\d+)\s*回\s*授業内演習$"#, in: t) { return .exercise(lecture: n) }
        if let n = firstCapture(#"^課題\s*No\.?\s*(\d+)$"#, in: t, options: [.caseInsensitive]) { return .kadai(no: n) }
        return nil
    }

    /// 学生番号の下 5 桁として正しいか（半角数字 5 桁のみ）。
    public static func isStudentNumber(_ s: String) -> Bool {
        s.utf8.count == 5 && s.utf8.allSatisfy { $0 >= 0x30 && $0 <= 0x39 }
    }

    /// 枚数ぶんのファイル名（拡張子なし）。課題は 1 枚だけ。
    public static func buildFileNames(studentNumber: String, kind: SubmissionKind, count: Int) -> [String] {
        switch kind {
        case .kadai(let no):
            return ["\(studentNumber)－Ｎｏ．\(toFullWidthNumber(no))"]
        case .exercise(let lecture):
            let base = "\(studentNumber)－第\(toFullWidthNumber(lecture))回"
            if count <= 1 { return [base] }
            return (1...count).map { "\(base)－Ｎｏ．\(toFullWidthNumber($0))" }
        }
    }

    /// 拡張子付き（.pdf）。
    public static func buildPDFFileNames(studentNumber: String, kind: SubmissionKind, count: Int) -> [String] {
        buildFileNames(studentNumber: studentNumber, kind: kind, count: count).map { $0 + ".pdf" }
    }

    /// 課題は 1 枚、演習は 20 枚まで。
    public static func maxPhotos(_ kind: SubmissionKind) -> Int {
        if case .kadai = kind { return 1 }
        return 20
    }
}
