import Foundation

public enum TextbookAnswerHelper {
    public static let vocabSectionLabel = "本文の単語（出てくる順）"
    public static let biologyTitle = "やさしい基礎生物学"

    public struct VocabItem: Sendable, Equatable {
        public var raw: String
        public var english: String
        public var katakana: String?
        public var rest: String

        public init(raw: String, english: String, katakana: String?, rest: String) {
            self.raw = raw
            self.english = english
            self.katakana = katakana
            self.rest = rest
        }
    }

    public enum TextbookListEntry: Sendable, Equatable, Identifiable {
        case single(TextbookInfo)
        case biologyGroup(title: String, lessons: [BiologyLessonEntry])

        public var id: String {
            switch self {
            case .single(let book): return "single-\(book.name)"
            case .biologyGroup(let title, _): return "group-\(title)"
            }
        }
    }

    public struct BiologyLessonEntry: Sendable, Equatable, Identifiable {
        public var book: TextbookInfo
        public var label: String

        public var id: String { book.name }

        public init(book: TextbookInfo, label: String) {
            self.book = book
            self.label = label
        }
    }

    /// 例: `"ampere (amps)［アンピア（アンプス）］（名）：アンペア（電流の単位）"`
    public static func parseVocabLine(_ line: String) -> VocabItem {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let openRange = trimmed.range(of: "［") else {
            return VocabItem(raw: trimmed, english: trimmed, katakana: nil, rest: "")
        }
        let english = String(trimmed[..<openRange.lowerBound]).trimmingCharacters(in: .whitespaces)
        let afterOpen = trimmed[openRange.upperBound...]
        if let closeRange = afterOpen.range(of: "］") {
            let katakana = String(afterOpen[..<closeRange.lowerBound]).trimmingCharacters(in: .whitespaces)
            let rest = String(afterOpen[closeRange.upperBound...]).trimmingCharacters(in: .whitespaces)
            return VocabItem(raw: trimmed, english: english, katakana: katakana, rest: rest)
        }
        return VocabItem(raw: trimmed, english: english, katakana: nil, rest: String(afterOpen))
    }

    /// AVSpeechSynthesizer 用の英語読み上げ文字列を抽出する（記号のみの解答例等は nil）。
    public static func speechText(for line: String, isVocab: Bool) -> String? {
        if isVocab {
            var word = parseVocabLine(line).english
            if let paren = word.range(of: "(") {
                let prefix = String(word[..<paren.lowerBound]).trimmingCharacters(in: .whitespaces)
                if !prefix.isEmpty {
                    word = prefix
                }
            }
            let cleaned = word.trimmingCharacters(in: .whitespacesAndNewlines)
            return containsEnglishWord(cleaned) ? cleaned : nil
        }

        // 解答例: 全角括弧注記や記号区切りを整えて英語文/句があれば読み上げる
        var text = line.replacingOccurrences(of: #"（[^）]*）"#, with: "", options: .regularExpression)
        text = text.replacingOccurrences(of: " / ", with: ", ")
        text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return containsEnglishWord(text) ? text : nil
    }

    private static func containsEnglishWord(_ text: String) -> Bool {
        text.range(of: #"[A-Za-z]{2,}"#, options: .regularExpression) != nil
    }

    public static func isBiologyLesson(_ name: String) -> Bool {
        let pattern = #"^やさしい基礎生物学 第\d+回(?:（\d+月\d+日）)?$"#
        return name.range(of: pattern, options: .regularExpression) != nil
    }

    /// PWA 版 MaterialsPage.tsx と同じく、第N回シリーズを登場位置で 1 つのグループにまとめる。
    public static func groupTextbooks(_ books: [TextbookInfo]) -> [TextbookListEntry] {
        let biology = books
            .filter { isBiologyLesson($0.name) }
            .sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        let firstBiologyName = biology.first?.name

        // 元の配列順を基準に、最初に登場した生物学レッスンの場所へまとめたグループを差し込む
        var insertedBiology = false
        var entries: [TextbookListEntry] = []

        for book in books {
            if isBiologyLesson(book.name) {
                if !insertedBiology {
                    insertedBiology = true
                    let items = biology.map { item in
                        let prefix = biologyTitle + " "
                        let label = item.name.hasPrefix(prefix)
                            ? String(item.name.dropFirst(prefix.count))
                            : item.name
                        return BiologyLessonEntry(book: item, label: label)
                    }
                    entries.append(.biologyGroup(title: biologyTitle, lessons: items))
                }
                _ = firstBiologyName
                continue
            }
            entries.append(.single(book))
        }
        return entries
    }

    public static func formatByteSize(_ bytes: Int64?) -> String {
        guard let bytes, bytes >= 0 else { return "" }
        if bytes < 1024 * 1024 {
            let kb = max(1, Int((Double(bytes) / 1024.0).rounded()))
            return "\(kb)KB"
        }
        return String(format: "%.1fMB", Double(bytes) / 1024.0 / 1024.0)
    }

    public static func formatByteSize(_ bytes: Int?) -> String {
        formatByteSize(bytes.map(Int64.init))
    }

    public static func sortedPageLabels(_ keys: some Collection<String>) -> [String] {
        keys.sorted { $0.localizedStandardCompare($1) == .orderedAscending }
    }
}

public struct PaperPages: Sendable {
    public var anchors: [Int: Int]
    public init(anchors: [Int: Int] = [:]) { self.anchors = anchors }

    public func label(_ page: Int, original: String?) -> String {
        if let start = anchors.keys.filter({ $0 <= page }).max(), let value = anchors[start] {
            return String(value + (page - start))
        }
        if let value = original?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty {
            return value
        }
        return String(page)
    }
}

/// STROKE01, big-endian UInt32 template ID, big-endian UInt64 payload size.
public struct StrokeBookHeader: Sendable {
    public static let length = 20
    public let templateId: Int
    public let size: Int

    public init?(_ bytes: Data) {
        guard bytes.count == Self.length, bytes.prefix(8) == Data("STROKE01".utf8) else { return nil }
        let rawId = bytes.dropFirst(8).prefix(4).reduce(UInt32(0)) { ($0 << 8) | UInt32($1) }
        let rawSize = bytes.suffix(8).reduce(UInt64(0)) { ($0 << 8) | UInt64($1) }
        guard let id = Int(exactly: rawId), let count = Int(exactly: rawSize), id > 0, count > 0 else { return nil }
        templateId = id
        size = count
    }
}
