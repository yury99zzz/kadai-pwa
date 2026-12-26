import Foundation

extension JSONValue {
    public var doubleValue: Double? {
        if case .number(let n) = self { return n }
        return nil
    }

    public var boolValue: Bool? {
        if case .bool(let b) = self { return b }
        return nil
    }

    public var arrayValue: [JSONValue]? {
        if case .array(let a) = self { return a }
        return nil
    }

    public var objectValue: [String: JSONValue]? {
        if case .object(let o) = self { return o }
        return nil
    }

    /// 文字の ID。数で返るものも文字にそろえる
    public var idString: String? {
        if let s = stringValue { return s }
        if let n = doubleValue, n == n.rounded(), abs(n) < 1e15 { return String(Int(n)) }
        return nil
    }

    /// JSONSerialization に渡す形。小数点のない数は整数のまま書く
    public var foundationObject: Any {
        switch self {
        case .null: return NSNull()
        case .bool(let b): return b
        case .number(let n): return n == n.rounded() && abs(n) < 1e15 ? Int(n) as Any : n as Any
        case .string(let s): return s
        case .array(let a): return a.map(\.foundationObject)
        case .object(let o): return o.mapValues(\.foundationObject)
        }
    }
}

/// 問題の形式（New Quizzes の interaction_type.slug）
public enum QuizSlug {
    public static let choice = "choice"
    public static let multiAnswer = "multi-answer"
    public static let trueFalse = "true-false"
    public static let ordering = "ordering"
    public static let matching = "matching"
    public static let categorization = "categorization"
    public static let fillBlank = "fill-blank"
    public static let richFillBlank = "rich-fill-blank"
    public static let numeric = "numeric"
    public static let formula = "formula"
    public static let essay = "essay"
    public static let hotSpot = "hot-spot"
    public static let fileUpload = "file-upload"
    public static let noInteraction = "no-interaction"

    /// アプリで答えられる形式。ここにないもの（ファイル提出・未知の形式）が1つでもあれば、アプリでは提出させない
    static let answerable: Set<String> = [
        choice, multiAnswer, trueFalse, ordering, matching, categorization, fillBlank, richFillBlank,
        numeric, formula, essay, hotSpot, noInteraction,
    ]
}

public struct QuizChoice: Identifiable, Sendable, Equatable {
    public var id: String
    public var body: String
}

public struct QuizBlank: Identifiable, Sendable, Equatable {
    public var id: String
    public var answerType: String
    public var choices: [QuizChoice]
}

/// 1問。API が返した形（snake_case）をそのまま持ち、画面で使う所だけ読み出す。
public struct QuizQuestion: Identifiable, Sendable, Equatable {
    public let raw: JSONValue
    public let position: Int
    public let number: Int
    public var id: Int { position }

    public init?(_ raw: JSONValue) {
        guard let position = raw["position"]?.intValue, raw["item"]?["id"]?.idString != nil else { return nil }
        self.raw = raw
        self.position = position
        self.number = raw["question_number"]?.intValue ?? position + 1
    }

    var item: JSONValue { raw["item"] ?? .null }
    public var itemId: String { item["id"]?.idString ?? "" }
    public var body: String { item["item_body"]?.stringValue ?? "" }
    public var slug: String { item["interaction_type"]?["slug"]?.stringValue ?? "" }
    public var typeName: String { item["interaction_type"]?["name"]?.stringValue ?? slug }
    public var data: JSONValue { item["interaction_data"] ?? .object([:]) }
    public var classicType: String? { item["properties"]?["classic_type"]?.stringValue }
    public var points: Double? { raw["points_possible"]?.doubleValue }
    public var required: Bool { raw["required"]?.boolValue ?? false }
    public var stimulusTitle: String? { raw["stimulus"]?["title"]?.stringValue }
    public var stimulusBody: String? { raw["stimulus"]?["body"]?.stringValue }

    public var isAnswerable: Bool { QuizSlug.answerable.contains(slug) }
    /// 回答欄のある問題（説明文だけの欄は問題に数えない）
    public var isQuestion: Bool { slug != QuizSlug.noInteraction && !slug.isEmpty }

    private static func choice(_ value: JSONValue) -> QuizChoice? {
        guard let id = value["id"]?.idString else { return nil }
        return QuizChoice(id: id, body: value["item_body"]?.stringValue ?? "")
    }

    /// 選択肢は、返された順のまま。オブジェクト形（並べ替え）は shuffled_order の順
    public static func choices(in data: JSONValue) -> [QuizChoice] {
        if let list = data["choices"]?.arrayValue { return list.compactMap(choice) }
        guard let map = data["choices"]?.objectValue else { return [] }
        let order = data["shuffled_order"]?.arrayValue?.compactMap(\.idString) ?? map.keys.sorted()
        return order.compactMap { map[$0].flatMap(choice) }
    }

    public var choices: [QuizChoice] { Self.choices(in: data) }

    public var blanks: [QuizBlank] {
        (data["blanks"]?.arrayValue ?? []).compactMap { b in
            guard let id = b["id"]?.idString else { return nil }
            return QuizBlank(
                id: id, answerType: b["answer_type"]?.stringValue ?? "",
                choices: (b["choices"]?.arrayValue ?? []).compactMap(Self.choice)
            )
        }
    }

    /// 穴埋めで、空欄ごとの候補がない時に使う共通の候補
    public var wordBank: [QuizChoice] { (data["word_bank_choices"]?.arrayValue ?? []).compactMap(Self.choice) }

    public var trueLabel: String { data["true_choice"]?.stringValue ?? "正しい" }
    public var falseLabel: String { data["false_choice"]?.stringValue ?? "誤り" }

    public var matchingQuestions: [QuizChoice] { (data["questions"]?.arrayValue ?? []).compactMap(Self.choice) }
    public var matchingAnswers: [String] { (data["answers"]?.arrayValue ?? []).compactMap(\.stringValue) }

    public var categoryOrder: [String] {
        data["category_order"]?.arrayValue?.compactMap(\.idString) ?? (data["categories"]?.objectValue?.keys.sorted() ?? [])
    }
    public func categoryName(_ id: String) -> String { data["categories"]?[id]?["item_body"]?.stringValue ?? "" }
    public var distractors: [QuizChoice] {
        (data["distractors"]?.objectValue ?? [:]).sorted { $0.key < $1.key }.compactMap { Self.choice($0.value) }
    }

    public var imageURL: String? { data["image_url"]?.stringValue }
    public var hotspotsCount: Int { max(1, data["hotspots_count"]?.intValue ?? 1) }
}
