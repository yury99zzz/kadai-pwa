import Foundation

/// 名前の決まりがない授業の提出ファイル名（spec「ほかの授業の課題」、Web の plainFileNames と同じ考え方）。
public enum PlainFileNaming {
    /// 選んだファイルの名前をそのまま使い、拡張子を .pdf にする。同じ名前には「（2）」を付ける。
    public static func names(_ originals: [String]) -> [String] {
        var used = Set<String>()
        return originals.map { original in
            var base = original
            if let dot = base.lastIndex(of: "."), dot != base.startIndex { base = String(base[..<dot]) }
            base = String(base.map { "/\\\r\n\"".contains($0) ? "_" : $0 })
                .trimmingCharacters(in: .whitespacesAndNewlines)
            if base.isEmpty { base = "提出" }
            // サーバーの上限は 200 文字（番号と .pdf の分を残す）
            base = String(base.prefix(180))
            var name = "\(base).pdf"
            var n = 1
            while used.contains(name.lowercased()) {
                n += 1
                name = "\(base)（\(n)）.pdf"
            }
            used.insert(name.lowercased())
            return name
        }
    }
}
