import Foundation

/// サーバー（Pydantic）が返す日時文字列を寛容に読む。
/// 「Z なし（UTC 扱い）」「小数秒が 0〜6 桁」「+09:00 などのオフセット」「日付だけ」を許す。
public enum KadaiDate {
    private static let utc: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }()

    public static let jstZone = TimeZone(identifier: "Asia/Tokyo")!

    public static let jst: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = jstZone
        return c
    }()

    public static func parse(_ input: String) -> Date? {
        var s = input.trimmingCharacters(in: .whitespaces)
        if s.isEmpty { return nil }
        var offsetSeconds = 0
        if s.hasSuffix("Z") || s.hasSuffix("z") {
            s.removeLast()
        } else if let r = s.range(of: #"[+-]\d{2}:?\d{2}$"#, options: .regularExpression), s.contains("T") {
            let tz = String(s[r]).replacingOccurrences(of: ":", with: "")
            let sign = tz.hasPrefix("-") ? -1 : 1
            let digits = tz.dropFirst()
            let h = Int(digits.prefix(2)) ?? 0
            let m = Int(digits.suffix(2)) ?? 0
            offsetSeconds = sign * (h * 3600 + m * 60)
            s.removeSubrange(r)
        }
        var fraction = 0.0
        if let dot = s.firstIndex(of: ".") {
            let fracStr = String(s[s.index(after: dot)...])
            s = String(s[..<dot])
            fraction = Double("0." + fracStr) ?? 0
        }
        let parts = s.split(whereSeparator: { $0 == "T" || $0 == " " }).map(String.init)
        guard let datePart = parts.first else { return nil }
        let d = datePart.split(separator: "-").compactMap { Int($0) }
        guard d.count == 3 else { return nil }
        var comps = DateComponents()
        comps.year = d[0]
        comps.month = d[1]
        comps.day = d[2]
        comps.hour = 0
        comps.minute = 0
        comps.second = 0
        if parts.count >= 2 {
            let t = parts[1].split(separator: ":").compactMap { Int($0) }
            guard t.count >= 2 else { return nil }
            comps.hour = t[0]
            comps.minute = t[1]
            comps.second = t.count >= 3 ? t[2] : 0
        }
        guard let base = utc.date(from: comps) else { return nil }
        return base.addingTimeInterval(fraction - Double(offsetSeconds))
    }

    /// DB 保存用の文字列（UTC・秒まで・末尾 Z）。
    public static func format(_ date: Date) -> String {
        let c = utc.dateComponents([.year, .month, .day, .hour, .minute, .second], from: date)
        return String(
            format: "%04d-%02d-%02dT%02d:%02d:%02dZ",
            c.year ?? 0, c.month ?? 0, c.day ?? 0, c.hour ?? 0, c.minute ?? 0, c.second ?? 0
        )
    }
}

struct AnyKey: CodingKey {
    var stringValue: String
    var intValue: Int?
    init?(stringValue: String) { self.stringValue = stringValue; self.intValue = nil }
    init?(intValue: Int) { self.stringValue = String(intValue); self.intValue = intValue }
}

/// "notify_24h" → "notify24h"、"html_url" → "htmlUrl"。先頭の語はそのまま、2 語目以降は先頭だけ大文字にする。
func snakeToCamel(_ s: String) -> String {
    if !s.contains("_") { return s }
    let parts = s.split(separator: "_", omittingEmptySubsequences: true).map(String.init)
    guard let first = parts.first else { return s }
    return first + parts.dropFirst().map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined()
}

public enum KadaiJSON {
    public static var decoder: JSONDecoder {
        let d = JSONDecoder()
        // 標準の convertFromSnakeCase は notify_24h のような「アンダースコア＋数字」を変換しないので自前で変換する
        d.keyDecodingStrategy = .custom { keys in
            let last = keys.last!
            if last.intValue != nil { return last }
            return AnyKey(stringValue: snakeToCamel(last.stringValue))!
        }
        d.dateDecodingStrategy = .custom { decoder in
            let c = try decoder.singleValueContainer()
            let s = try c.decode(String.self)
            guard let date = KadaiDate.parse(s) else {
                throw DecodingError.dataCorruptedError(in: c, debugDescription: "日時を読めません: \(s)")
            }
            return date
        }
        return d
    }

    public static var encoder: JSONEncoder {
        let e = JSONEncoder()
        e.outputFormatting = [.sortedKeys]
        e.dateEncodingStrategy = .custom { date, encoder in
            var c = encoder.singleValueContainer()
            try c.encode(KadaiDate.format(date))
        }
        return e
    }
}
