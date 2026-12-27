import Foundation

public struct HTMLSpan: Sendable, Equatable {
    public var text: String
    public var bold: Bool
    public var italic: Bool
    public var link: String?
    public init(text: String, bold: Bool = false, italic: Bool = false, link: String? = nil) {
        self.text = text
        self.bold = bold
        self.italic = italic
        self.link = link
    }
}

public enum HTMLBlock: Sendable, Equatable {
    case heading(level: Int, spans: [HTMLSpan])
    case paragraph([HTMLSpan])
    case listItem(marker: String, spans: [HTMLSpan])

    public var spans: [HTMLSpan] {
        switch self {
        case .heading(_, let s), .paragraph(let s), .listItem(_, let s): return s
        }
    }
}

/// Canvas の課題説明（HTML）を、画面で描ける小さなブロック列に変換する。
/// NSAttributedString の HTML 取り込みは WebKit に依存して遅くメインスレッド限定なので使わず、必要なタグだけ自前で読む。
/// 読むタグ：p / div / br / h1〜h6 / ul / ol / li / strong・b / em・i / a(href)。script・style の中身は捨てる。
public enum HTMLText {
    /// リンクごとに作り直さない
    private static let hrefPattern = try? NSRegularExpression(
        pattern: #"href\s*=\s*(?:"([^"]*)"|'([^']*)')"#, options: [.caseInsensitive]
    )

    public static func parse(_ html: String) -> [HTMLBlock] {
        var p = Parser()
        p.run(html)
        return p.blocks
    }

    /// 全部つなげた素のテキスト（検索・一覧の 1 行説明用）。
    public static func plain(_ html: String) -> String {
        parse(html).map { $0.spans.map(\.text).joined() }.joined(separator: "\n")
    }

    private enum Kind: Equatable {
        case paragraph
        case heading(Int)
        case item(String)
    }

    private struct Parser {
        var blocks: [HTMLBlock] = []
        var spans: [HTMLSpan] = []
        var kind: Kind = .paragraph
        var bold = 0
        var italic = 0
        var links: [String?] = []
        var lists: [(ordered: Bool, count: Int)] = []
        var skipDepth = 0
        var pendingSpace = false

        mutating func run(_ html: String) {
            let chars = Array(html)
            var i = 0
            var text = ""
            while i < chars.count {
                if chars[i] == "<" {
                    if i + 3 < chars.count, String(chars[i..<(i + 4)]) == "<!--" {
                        if let end = find("-->", in: chars, from: i + 4) { i = end + 3 } else { i = chars.count }
                        continue
                    }
                    if let close = chars[i...].firstIndex(of: ">") {
                        addText(text)
                        text = ""
                        tag(String(chars[(i + 1)..<close]))
                        i = close + 1
                        continue
                    }
                }
                text.append(chars[i])
                i += 1
            }
            addText(text)
            flush()
        }

        func find(_ needle: String, in chars: [Character], from: Int) -> Int? {
            let n = Array(needle)
            guard chars.count >= n.count, from <= chars.count - n.count else { return nil }
            for s in from...(chars.count - n.count) where Array(chars[s..<(s + n.count)]) == n { return s }
            return nil
        }

        mutating func addText(_ raw: String) {
            if raw.isEmpty || skipDepth > 0 { return }
            let decoded = HTMLText.decodeEntities(raw)
            // 空白（改行を含む）は 1 つにまとめる。ブロックの先頭の空白は捨てる
            var out = ""
            var lastSpace = false
            for ch in decoded {
                if ch == "\n" || ch == "\r" || ch == "\t" || ch == " " {
                    if !lastSpace { out.append(" ") }
                    lastSpace = true
                } else {
                    out.append(ch)
                    lastSpace = false
                }
            }
            if spans.isEmpty { while out.first == " " { out.removeFirst() } }
            if out.isEmpty { return }
            // 直前のスパンが空白で終わっていたら二重にしない
            if let last = spans.last, last.text.hasSuffix(" "), out.hasPrefix(" ") { out.removeFirst() }
            if out.isEmpty { return }
            spans.append(HTMLSpan(text: out, bold: bold > 0, italic: italic > 0, link: links.last ?? nil))
        }

        mutating func flush() {
            if var last = spans.last {
                while last.text.hasSuffix(" ") { last.text.removeLast() }
                spans[spans.count - 1] = last
                if last.text.isEmpty { spans.removeLast() }
            }
            defer { spans = [] }
            if spans.isEmpty { return }
            switch kind {
            case .paragraph: blocks.append(.paragraph(spans))
            case .heading(let n): blocks.append(.heading(level: n, spans: spans))
            case .item(let m): blocks.append(.listItem(marker: m, spans: spans))
            }
        }

        mutating func tag(_ body: String) {
            var s = body.trimmingCharacters(in: .whitespacesAndNewlines)
            let closing = s.hasPrefix("/")
            if closing { s.removeFirst() }
            if s.hasSuffix("/") { s.removeLast() }
            let name = String(s.prefix { !$0.isWhitespace }).lowercased()
            if name == "script" || name == "style" {
                skipDepth = closing ? max(0, skipDepth - 1) : skipDepth + 1
                return
            }
            if skipDepth > 0 { return }
            switch name {
            case "p", "div", "blockquote", "table", "tr", "section":
                flush()
                kind = .paragraph
            case "br":
                flush()
            case "h1", "h2", "h3", "h4", "h5", "h6":
                flush()
                kind = closing ? .paragraph : .heading(Int(name.dropFirst()) ?? 3)
            case "ul", "ol":
                flush()
                kind = .paragraph
                if closing { if !lists.isEmpty { lists.removeLast() } } else { lists.append((name == "ol", 0)) }
            case "li":
                flush()
                if closing {
                    kind = .paragraph
                } else {
                    var marker = "•"
                    if !lists.isEmpty {
                        lists[lists.count - 1].count += 1
                        if lists[lists.count - 1].ordered { marker = "\(lists[lists.count - 1].count)." }
                    }
                    kind = .item(marker)
                }
            case "strong", "b":
                bold = closing ? max(0, bold - 1) : bold + 1
            case "em", "i":
                italic = closing ? max(0, italic - 1) : italic + 1
            case "a":
                if closing {
                    if !links.isEmpty { links.removeLast() }
                } else {
                    links.append(href(in: s))
                }
            default:
                break
            }
        }

        func href(in tag: String) -> String? {
            guard let re = HTMLText.hrefPattern else { return nil }
            let range = NSRange(tag.startIndex..., in: tag)
            guard let m = re.firstMatch(in: tag, options: [], range: range) else { return nil }
            for g in 1...2 {
                if let r = Range(m.range(at: g), in: tag) { return HTMLText.decodeEntities(String(tag[r])) }
            }
            return nil
        }
    }

    static func decodeEntities(_ s: String) -> String {
        if !s.contains("&") { return s }
        let named: [String: String] = [
            "amp": "&", "lt": "<", "gt": ">", "quot": "\"", "apos": "'", "nbsp": " ", "yen": "¥", "copy": "©",
        ]
        var out = ""
        var i = s.startIndex
        while i < s.endIndex {
            if s[i] == "&", let semi = s[i...].firstIndex(of: ";"), s.distance(from: i, to: semi) <= 10 {
                let name = String(s[s.index(after: i)..<semi])
                var replacement: String?
                if name.hasPrefix("#x") || name.hasPrefix("#X") {
                    if let v = UInt32(name.dropFirst(2), radix: 16), let u = Unicode.Scalar(v) { replacement = String(Character(u)) }
                } else if name.hasPrefix("#") {
                    if let v = UInt32(name.dropFirst(1)), let u = Unicode.Scalar(v) { replacement = String(Character(u)) }
                } else {
                    replacement = named[name]
                }
                if let r = replacement {
                    out += r
                    i = s.index(after: semi)
                    continue
                }
            }
            out.append(s[i])
            i = s.index(after: i)
        }
        return out
    }
}
