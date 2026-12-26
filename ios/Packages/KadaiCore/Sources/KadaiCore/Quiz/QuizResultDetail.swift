import Foundation

/// 結果の「あなたの答えと正解」。正解が返らない小テストでは、あなたの答えと正誤だけを出す。
public struct QuizDetailLine: Sendable, Equatable {
    public var label: String
    public var mine: String?
    public var correct: String?
    public var ok: Bool?
}

public struct QuizItemResult: Sendable, Equatable {
    public var position: Int
    public var score: Double?
    public var pointsPossible: Double?
    public var scored: JSONValue

    public init?(_ raw: JSONValue) {
        guard let position = raw["position"]?.intValue else { return nil }
        self.position = position
        self.score = raw["score"]?.doubleValue
        self.pointsPossible = raw["points_possible"]?.doubleValue
        self.scored = raw["scored_data"] ?? .null
    }

    public var isCorrect: Bool? { scored["correct"]?.boolValue }

    private static func text(_ choices: [QuizChoice], _ id: String) -> String {
        guard let c = choices.first(where: { $0.id == id }) else { return "" }
        let plain = HTMLText.plain(c.body)
        return plain.isEmpty ? "（空）" : plain
    }

    private static func pick(_ value: JSONValue?, _ choices: [QuizChoice]) -> (mine: [String], correct: [String]) {
        var mine: [String] = []
        var correct: [String] = []
        let map = value?.objectValue ?? [:]
        let order = choices.map(\.id) + map.keys.filter { id in !choices.contains { $0.id == id } }.sorted()
        for id in order {
            guard let v = map[id] else { continue }
            let t = text(choices, id)
            if t.isEmpty { continue }
            if v["user_responded"]?.boolValue == true { mine.append(t) }
            if (v["result_score"]?.doubleValue ?? 0) > 0 { correct.append(t) }
        }
        return (mine, correct)
    }

    public func detail(_ q: QuizQuestion) -> [QuizDetailLine] {
        guard let value = scored["value"], value.objectValue != nil else { return [] }
        func joined(_ list: [String]) -> String? { list.isEmpty ? nil : list.joined(separator: "、") }
        func plainValue(_ v: JSONValue?) -> String? {
            if let s = v?.stringValue { return s }
            return v?.doubleValue.map(QuizScore.text)
        }
        switch q.slug {
        case QuizSlug.choice, QuizSlug.multiAnswer, QuizSlug.trueFalse:
            let p = Self.pick(value, q.choices)
            if p.mine.isEmpty && p.correct.isEmpty { return [] }
            return [QuizDetailLine(label: "", mine: joined(p.mine), correct: joined(p.correct), ok: isCorrect)]
        case QuizSlug.numeric:
            let mine = plainValue(value["user_response"])
            let correct = plainValue(value["correct_answer"])
            if mine == nil && correct == nil { return [] }
            return [QuizDetailLine(label: "", mine: mine, correct: correct, ok: isCorrect)]
        case QuizSlug.fillBlank, QuizSlug.richFillBlank:
            return q.blanks.enumerated().compactMap { i, b in
                guard let v = value[b.id], v.objectValue != nil else { return nil }
                let p = Self.pick(v["value"], b.choices)
                return QuizDetailLine(label: "空欄\(i + 1)", mine: joined(p.mine), correct: joined(p.correct), ok: v["correct"]?.boolValue)
            }
        default:
            return []
        }
    }
}
