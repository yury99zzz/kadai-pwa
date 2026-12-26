import Foundation

/// 回答の作り方・判定・送信の本文（通信はしない）。Web 版の quiz/response.ts と同じ形にする。
public enum QuizAnswers {
    public static func defaultValue(_ q: QuizQuestion) -> JSONValue {
        switch q.slug {
        case QuizSlug.multiAnswer, QuizSlug.fillBlank, QuizSlug.richFillBlank, QuizSlug.fileUpload:
            return .array([])
        case QuizSlug.ordering:
            return .array(q.choices.map { .string($0.id) })
        case QuizSlug.matching:
            return .object([:])
        case QuizSlug.categorization:
            return categories(q.categoryOrder.map { ($0, []) })
        case QuizSlug.numeric, QuizSlug.formula, QuizSlug.essay:
            return .string("")
        default:
            return .null
        }
    }

    public static func hasResponse(_ q: QuizQuestion, _ value: JSONValue?) -> Bool {
        guard let value, value != .null else { return false }
        switch q.slug {
        case QuizSlug.noInteraction:
            return true
        case QuizSlug.multiAnswer, QuizSlug.fileUpload:
            return !(value.arrayValue ?? []).isEmpty
        case QuizSlug.matching:
            let v = value.objectValue ?? [:]
            return q.matchingQuestions.count == v.count && v.values.allSatisfy { $0.stringValue != "" }
        case QuizSlug.categorization:
            return (value.arrayValue ?? []).contains { !($0["value"]?.arrayValue ?? []).isEmpty }
        case QuizSlug.fillBlank, QuizSlug.richFillBlank:
            return q.blanks.count == (value.arrayValue ?? []).filter { !($0["value"]?.stringValue ?? "").isEmpty }.count
        case QuizSlug.ordering:
            return value.arrayValue != nil
        case QuizSlug.hotSpot:
            return !hotspotPoints(value).isEmpty
        case QuizSlug.numeric, QuizSlug.formula, QuizSlug.essay:
            return !(value.stringValue ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        default:
            return value.stringValue != ""
        }
    }

    public static func strings(_ value: JSONValue?) -> [String] {
        (value?.arrayValue ?? []).compactMap(\.stringValue)
    }

    public static func toggleMulti(_ current: JSONValue?, _ id: String) -> JSONValue {
        var list = strings(current)
        if let i = list.firstIndex(of: id) { list.remove(at: i) } else { list.append(id) }
        return .array(list.map { .string($0) })
    }

    /// 並べ替え：index の要素を delta（-1 で上・+1 で下）だけ動かす
    public static func move(_ ids: [String], _ index: Int, _ delta: Int) -> [String] {
        let j = index + delta
        guard ids.indices.contains(index), ids.indices.contains(j) else { return ids }
        var next = ids
        next.swapAt(index, j)
        return next
    }

    public static func blankValue(_ current: JSONValue?, _ blankId: String) -> String {
        (current?.arrayValue ?? []).first { $0["id"]?.idString == blankId }?["value"]?.stringValue ?? ""
    }

    public static func setBlank(_ current: JSONValue?, _ blankId: String, _ value: String) -> JSONValue {
        var rest = (current?.arrayValue ?? []).filter { $0["id"]?.idString != blankId }
        if !value.isEmpty {
            rest.append(.object(["id": .string(blankId), "value": .string(value), "type": .string("Text")]))
        }
        return .array(rest)
    }

    public static func matchValue(_ current: JSONValue?, _ questionId: String) -> String {
        current?[questionId]?.stringValue ?? ""
    }

    public static func setMatch(_ current: JSONValue?, _ questionId: String, _ answer: String) -> JSONValue {
        var next = current?.objectValue ?? [:]
        next[questionId] = answer.isEmpty ? nil : .string(answer)
        return .object(next)
    }

    private static func categories(_ list: [(String, [String])]) -> JSONValue {
        .array(list.map { id, values in
            .object(["id": .string(id), "value": .array(values.map { .string($0) }), "type": .string("ArrayText")])
        })
    }

    /// カテゴリ分け：項目を categoryId へ移す（nil なら未分類に戻す）
    public static func setCategory(_ current: JSONValue?, order: [String], item: String, to categoryId: String?) -> JSONValue {
        categories(order.map { id in
            let found = (current?.arrayValue ?? []).first { $0["id"]?.idString == id }
            var values = strings(found?["value"]).filter { $0 != item }
            if id == categoryId { values.append(item) }
            return (id, values)
        })
    }

    public static func categoryOf(_ current: JSONValue?, _ item: String) -> String {
        (current?.arrayValue ?? []).first { strings($0["value"]).contains(item) }?["id"]?.idString ?? ""
    }

    public struct Point: Sendable, Equatable {
        public var x: Double
        public var y: Double
        public init(x: Double, y: Double) {
            self.x = x
            self.y = y
        }
    }

    public static func hotspotPoints(_ value: JSONValue?) -> [Point] {
        let list = value?.arrayValue ?? value.map { [$0] } ?? []
        return list.compactMap { p in
            guard let x = p["x"]?.doubleValue, let y = p["y"]?.doubleValue else { return nil }
            return Point(x: x, y: y)
        }
    }

    /// 点が1つの設定は {x,y}、複数なら配列
    public static func addPoint(_ current: JSONValue?, _ point: Point, count: Int) -> JSONValue {
        func json(_ p: Point) -> JSONValue {
            .object(["x": .number(min(1, max(0, p.x))), "y": .number(min(1, max(0, p.y)))])
        }
        if count <= 1 { return json(point) }
        return .array((hotspotPoints(current) + [point]).suffix(count).map(json))
    }

    /// 記述式：入力した文章を HTML の段落にする
    public static func textToHTML(_ text: String) -> String {
        if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return "" }
        return text.components(separatedBy: "\n").map { line in
            let escaped = line.replacingOccurrences(of: "&", with: "&amp;")
                .replacingOccurrences(of: "<", with: "&lt;")
                .replacingOccurrences(of: ">", with: "&gt;")
            return "<p>\(escaped.isEmpty ? "<br>" : escaped)</p>"
        }.joined()
    }

    private static func replace(_ s: String, _ pattern: String, _ template: String) -> String {
        s.replacingOccurrences(of: pattern, with: template, options: [.regularExpression, .caseInsensitive])
    }

    /// HTML の回答を、入力欄に戻す文章にする（再開の時）
    public static func htmlToText(_ html: String) -> String {
        guard html.range(of: #"</?[a-z][^>]*>"#, options: [.regularExpression, .caseInsensitive]) != nil else {
            return HTMLText.decodeEntities(html)
        }
        let block = "p|div|li|h[1-6]|tr|blockquote|pre"
        var s = replace(html, #">\s*\n\s*<"#, "><")
        s = replace(s, #"\s*\n\s*"#, " ")
        s = replace(s, "<br\\s*/?>(?=</(?:\(block))>)", "")
        s = replace(s, #"<br\s*/?>"#, "\n")
        s = replace(s, "(?:</(?:\(block))>)+", "\n")
        s = replace(s, "([^\\n>])(?=<(?:\(block))\\b[^>]*>)", "$1\n")
        s = replace(s, #"</?[a-z][^>]*>"#, "")
        if s.hasSuffix("\n") { s.removeLast() }
        return HTMLText.decodeEntities(s)
    }

    /// 入力欄に出せない書式（太字・画像など）が入っているか
    public static func hasFormatting(_ html: String) -> Bool {
        replace(html, #"</?(?:p|div|br)\b[^>]*>"#, "")
            .range(of: #"</?[a-z][^>]*>"#, options: [.regularExpression, .caseInsensitive]) != nil
    }

    public static func unsupported(_ questions: [QuizQuestion]) -> [QuizQuestion] {
        questions.filter { !$0.isAnswerable }
    }

    public static func unansweredNumbers(_ questions: [QuizQuestion], _ values: [Int: JSONValue], onlyRequired: Bool = false) -> [Int] {
        questions.filter { $0.isQuestion && (!onlyRequired || $0.required) && !hasResponse($0, values[$0.position]) }
            .map(\.number)
            .sorted()
    }

    /// New Quizzes の提出（POST …/submit）の本文。回答した問題ぶんだけを順に入れる
    public static func submitBody(
        _ questions: [QuizQuestion], _ values: [Int: JSONValue], quizSessionId: String, browserSessionId: String, nowMilliseconds: Int
    ) -> [String: Any] {
        let list: [[String: Any]] = questions.sorted { $0.position < $1.position }.compactMap { q in
            guard let value = values[q.position] else { return nil }
            return [
                "position": q.position,
                "itemId": q.itemId,
                "userResponse": ["value": value.foundationObject],
                "clientTimestamp": nowMilliseconds,
                "quizSessionId": quizSessionId,
                "id": "\(quizSessionId)_\(q.position)",
            ]
        }
        return ["session_item_responses": list, "submission_source": "browser_session_id:\(browserSessionId)"]
    }

    /// クラシッククイズの回答の形（サーバーの classic-submit）
    public static func classicAnswer(_ q: QuizQuestion, _ value: JSONValue) -> JSONValue {
        func number(_ v: JSONValue) -> JSONValue {
            if let n = v.doubleValue { return .number(n) }
            if let s = v.stringValue, let n = Double(s) { return .number(n) }
            return v
        }
        switch q.classicType {
        case "multiple_choice_question"?, "true_false_question"?:
            return number(value)
        case "multiple_answers_question"?:
            return .array((value.arrayValue ?? []).map(number))
        case "fill_in_multiple_blanks_question"?, "multiple_dropdowns_question"?:
            var out: [String: JSONValue] = [:]
            for blank in value.arrayValue ?? [] {
                guard let id = blank["id"]?.idString, let text = blank["value"]?.stringValue, !text.isEmpty else { continue }
                out[id] = q.classicType == "multiple_dropdowns_question" ? number(.string(text)) : .string(text)
            }
            return .object(out)
        default:
            return value
        }
    }
}
