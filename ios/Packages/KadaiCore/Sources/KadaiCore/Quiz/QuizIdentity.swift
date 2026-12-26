import Foundation

/// 「同じ問題か」の見分け。下書きを戻す時と、提出の直前に問題が変わっていないかを確かめる時に使う。
public enum QuizIdentity {
    public static func identity(_ q: QuizQuestion) -> String {
        func pairs(_ list: [QuizChoice]) -> JSONValue {
            .array(list.sorted { ($0.id, $0.body) < ($1.id, $1.body) }.map { .array([.string($0.id), .string($0.body)]) })
        }
        let settings = (q.data.objectValue ?? [:]).filter { !["choices", "blanks", "shuffled_order"].contains($0.key) }
        let value = JSONValue.object([
            "id": .string(q.itemId), "body": .string(q.body), "slug": .string(q.slug),
            "choices": pairs(q.choices),
            "blanks": .array(q.blanks.map { .array([.string($0.id), .string($0.answerType), pairs($0.choices)]) }),
            "context": .object([
                "stimulus": q.raw["stimulus"] ?? .null, "stimulus_key": q.raw["stimulus_key"] ?? .null,
                "properties": q.raw["item"]?["properties"] ?? .object([:]),
                "response_type": q.raw["item"]?["user_response_type"] ?? .null,
                "settings": .object(settings),
            ]),
        ])
        return canonical(normalized(value))
    }

    public static func canonical(_ value: JSONValue) -> String {
        (try? value.jsonString()) ?? ""
    }

    private static func normalized(_ value: JSONValue) -> JSONValue {
        switch value {
        case .array(let a): return .array(a.map(normalized))
        case .object(let o): return .object(o.mapValues(normalized))
        case .string(let s): return .string(s.contains("<img") ? stripImageSignatures(s) : s)
        default: return value
        }
    }

    /// 画像の URL の、取り直すたびに変わる署名だけを外す（配信先とパスは残す）
    static func stripImageSignatures(_ html: String) -> String {
        guard let regex = try? NSRegularExpression(pattern: #"\bsrc=(["'])(https://.*?)\1"#, options: [.caseInsensitive]) else { return html }
        var out = html
        let matches = regex.matches(in: html, range: NSRange(html.startIndex..., in: html))
        for m in matches.reversed() {
            guard let range = Range(m.range(at: 2), in: out) else { continue }
            let src = String(out[range]).replacingOccurrences(of: "&amp;", with: "&")
            guard var comps = URLComponents(string: src), let host = comps.host else { continue }
            var keys: Set<String> = []
            if host.hasSuffix(".cloudfront.net") { keys = ["Signature", "Policy", "Key-Pair-Id", "Expires"] }
            if host.hasSuffix(".instructure.com") && comps.path.range(of: #"/files/\d+(?:/|$)"#, options: .regularExpression) != nil {
                keys = ["verifier", "download_frd"]
            }
            if host.hasSuffix(".inscloudgate.net") && comps.path.range(of: #"^/files/[0-9a-f-]{36}/"#, options: .regularExpression) != nil {
                keys = ["token"]
            }
            let items = comps.queryItems ?? []
            guard items.contains(where: { keys.contains($0.name) }) else { continue }
            let kept = items.filter { !keys.contains($0.name) }.sorted { $0.name < $1.name }
            comps.queryItems = kept.isEmpty ? nil : kept
            if let text = comps.string { out.replaceSubrange(range, with: text) }
        }
        return out
    }

    /// 全問題を取得できているか（問題数の一致・重複なし）
    public static func isComplete(_ questions: [QuizQuestion], expected: Int?) -> Bool {
        guard let expected, expected > 0, expected == questions.count else { return false }
        return Set(questions.map(\.position)).count == questions.count && questions.allSatisfy { $0.position >= 0 }
    }

    public static func fingerprint(_ questions: [QuizQuestion], _ values: [Int: JSONValue]) -> String {
        let items = questions.sorted { $0.position < $1.position }
            .map { JSONValue.array([.number(Double($0.position)), .string(identity($0))]) }
        let entries = values.sorted { $0.key < $1.key }.map { JSONValue.array([.number(Double($0.key)), $0.value]) }
        return canonical(.object(["items": .array(items), "entries": .array(entries)]))
    }

    /// 問題が変わっていない回答だけを残す
    public static func retain(_ previous: [QuizQuestion], _ current: [QuizQuestion], _ values: [Int: JSONValue]) -> [Int: JSONValue] {
        let old = Dictionary(previous.map { ($0.position, identity($0)) }, uniquingKeysWith: { a, _ in a })
        var out: [Int: JSONValue] = [:]
        for q in current where old[q.position] == identity(q) {
            out[q.position] = values[q.position]
        }
        return out
    }
}
