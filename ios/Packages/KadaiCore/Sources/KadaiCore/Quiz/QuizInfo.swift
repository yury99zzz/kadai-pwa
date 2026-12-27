import Foundation

/// 小テストの受験前の条件（読み取りだけ。受験は始めない）。文言は Web 版の quizInfo.ts と同じ。
public struct QuizInfo: Codable, Sendable, Equatable {
    public struct Attempts: Codable, Sendable, Equatable {
        public var unlimited: Bool?
        public var max: Int?
        public var completed: Int?
        public var remaining: Int?
        public var coolingSeconds: Int?

        public init(unlimited: Bool? = nil, max: Int? = nil, completed: Int? = nil, remaining: Int? = nil, coolingSeconds: Int? = nil) {
            self.unlimited = unlimited
            self.max = max
            self.completed = completed
            self.remaining = remaining
            self.coolingSeconds = coolingSeconds
        }

        public var text: String {
            if unlimited == true {
                let used = completed ?? 0
                return used > 0 ? "回数制限なし（\(used)回受験済み）" : "回数制限なし"
            }
            let used = completed ?? 0
            if let max, max <= 1 { return used >= 1 ? "1回のみ（使用済み）" : "1回のみ" }
            if let max, let remaining { return "あと\(remaining)回（全\(max)回・\(used)回受験済み）" }
            if let remaining { return "あと\(remaining)回" }
            return "不明"
        }
    }

    public var kind: String
    public var available: Bool
    public var reason: String?
    public var unlockAt: Date?
    public var lockAt: Date?
    public var pointsPossible: Double?
    public var questionCount: Int?
    public var attempts: Attempts?
    public var timeLimitSeconds: Int?
    public var allowBacktracking: Bool?
    public var oneAtATime: Bool?
    public var accessCodeRequired: Bool?
    public var ipRestricted: Bool?
    public var multipleSessionDetection: Bool?
    public var inApp: Bool?
    public var inAppReason: String?

    public init(kind: String, available: Bool, reason: String? = nil, attempts: Attempts? = nil,
                timeLimitSeconds: Int? = nil, allowBacktracking: Bool? = nil, oneAtATime: Bool? = nil,
                inApp: Bool? = nil) {
        self.kind = kind
        self.available = available
        self.reason = reason
        self.attempts = attempts
        self.timeLimitSeconds = timeLimitSeconds
        self.allowBacktracking = allowBacktracking
        self.oneAtATime = oneAtATime
        self.inApp = inApp
    }

    public struct Row: Sendable, Equatable {
        public var label: String
        public var value: String
    }

    public enum WarningLevel: Sendable, Equatable { case danger, warn, info }

    public struct Warning: Sendable, Equatable {
        public var level: WarningLevel
        public var text: String
    }

    public static func secondsText(_ sec: Int) -> String {
        if sec % 3600 == 0 { return "\(sec / 3600)時間" }
        if sec >= 3600 { return "\(sec / 3600)時間\(Int((Double(sec % 3600) / 60).rounded()))分" }
        if sec % 60 == 0 { return "\(sec / 60)分" }
        return "\(sec / 60)分\(sec % 60)秒"
    }

    /// 表に出す行。分からない項目は出さない
    public var rows: [Row] {
        var out = [Row(label: "受験回数", value: attempts?.text ?? "不明")]
        let limit = timeLimitSeconds ?? 0
        out.append(Row(label: "制限時間", value: limit > 0 ? Self.secondsText(limit) : "制限時間なし"))
        if let questionCount { out.append(Row(label: "問題数", value: "\(questionCount)問")) }
        if let pointsPossible { out.append(Row(label: "配点", value: "\(QuizScore.text(pointsPossible))点")) }
        if oneAtATime == true {
            out.append(Row(label: "出題", value: allowBacktracking == false ? "1問ずつ（前の問題へは戻れません）" : "1問ずつ（戻れます）"))
        } else if oneAtATime == false {
            out.append(Row(label: "出題", value: "全問を1画面で表示"))
        }
        if let cooling = attempts?.coolingSeconds, cooling > 0 {
            out.append(Row(label: "再受験まで", value: "\(Self.secondsText(cooling))あける"))
        }
        return out
    }

    /// 受ける前に知っておきたい注意
    public var warnings: [Warning] {
        var out: [Warning] = []
        if let a = attempts, a.unlimited != true {
            if a.remaining == 0 {
                out.append(Warning(level: .info, text: "受験できる回数を使い切っています。"))
            } else if (a.max.map { $0 <= 1 } ?? false) || a.remaining == 1 {
                out.append(Warning(level: .danger, text: "この小テストは、あと1回しか受けられません。開始すると、途中でやめても1回として数えられることがあります。"))
            }
        }
        if oneAtATime == true && allowBacktracking == false {
            out.append(Warning(level: .warn, text: "前の問題へは戻れません。次へ進むと、その問題の答えは変えられません。"))
        }
        if let limit = timeLimitSeconds, limit > 0 {
            out.append(Warning(level: .warn, text: "制限時間は\(Self.secondsText(limit))です。開始するとすぐに時間が進みます。"))
        }
        if accessCodeRequired == true { out.append(Warning(level: .warn, text: "アクセスコードが必要です（先生から案内されたもの）。")) }
        if ipRestricted == true {
            out.append(Warning(level: .warn, text: "IPアドレスの制限があります。学内など、許可された回線からでないと受けられないことがあります。"))
        }
        if multipleSessionDetection == true {
            out.append(Warning(level: .info, text: "同じ受験を複数の端末・タブで開くと、記録に残ります。1つの画面だけで受けてください。"))
        }
        return out
    }

    /// 条件を読めなかった時の案内
    public var unavailableText: String {
        switch reason {
        case "locked"?:
            return "まだ受けられない時期（または期間外）です。解放されると、ここに受験前の条件が出ます。"
        case "no_token"?:
            return "条件を表示するには、Canvasとの連携が必要です（メニューの「Canvas連携」から連携できます）。"
        default:
            return "条件を読み込めませんでした。受ける前に、Canvasの画面で回数と制限時間を確認してください。"
        }
    }
}

public enum QuizScore {
    /// 3.0 は「3」、2.5 は「2.5」
    public static func text(_ v: Double) -> String {
        if v == v.rounded() && abs(v) < 1e12 { return String(Int(v)) }
        return String(format: "%g", v)
    }
}
