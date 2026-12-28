import Foundation

/// New Quizzes をアプリで受けるための起動情報。トークンを含むので保存しない・ログに出さない。
public struct QuizLaunch: Codable, Sendable {
    public var ltiOrigin: String
    public var accessToken: String
    public var accountUuid: String
    public var participantSessionId: String
}

/// クラシッククイズの受験の状態（サーバーが Canvas から読んで返す）
public struct ClassicQuizSession: Sendable, Equatable {
    public var submissionId: Int?
    public var attempt: Int?
    public var workflowState: String
    public var questions: [QuizQuestion]
    public var responses: [Int: JSONValue]
    public var fingerprint: String

    public var isCompleted: Bool { workflowState == "complete" || workflowState == "pending_review" }

    public init(_ raw: JSONValue) {
        let sub = raw["submission"]
        submissionId = sub?["id"]?.intValue
        attempt = sub?["attempt"]?.intValue
        workflowState = sub?["workflow_state"]?.stringValue ?? ""
        questions = (raw["items"]?.arrayValue ?? []).compactMap(QuizQuestion.init)
        var map: [Int: JSONValue] = [:]
        for (key, value) in raw["responses"]?.objectValue ?? [:] {
            if let position = Int(key) { map[position] = value }
        }
        responses = map
        fingerprint = raw["fingerprint"]?.stringValue ?? ""
    }

    /// classic-submit に送る本文
    public func submitBody(_ values: [Int: JSONValue]) -> [String: Any] {
        let answers: [[String: Any]] = questions.compactMap { q in
            guard let value = values[q.position], let id = Int(q.itemId) else { return nil }
            return ["id": id, "answer": QuizAnswers.classicAnswer(q, value).foundationObject]
        }
        return [
            "submission_id": submissionId ?? 0, "attempt": attempt ?? 0,
            "fingerprint": fingerprint, "answers": answers,
        ]
    }
}

/// 集計と記名の詳細は、利用者がそれぞれの画面を開いた時だけ取得する。
public struct QuizResponseSummary: Decodable, Sendable {
    public struct Question: Decodable, Sendable {
        public struct Answer: Decodable, Sendable {
            public let text: String
            public let count: Int
            public let percent: Int
            public let correct: Bool?
        }
        public let body: String
        public let label: String
        public let longCount: Int
        public let answers: [Answer]
    }
    public let respondents: Int
    public let questions: [Question]
}

public struct QuizResponseDetail: Decodable, Sendable {
    public struct Member: Decodable, Sendable {
        public struct Answer: Decodable, Sendable {
            public let body: String
            public let label: String
            public let values: [String]
            public let correct: Bool?
        }
        public let name: String
        public let score: Double?
        public let pointsPossible: Double?
        public let submittedAt: Date?
        public let answers: [Answer]
    }
    public let members: [Member]
}

extension URLSessionKadaiAPI {
    public func quizResponseSummary(_ id: String) async throws -> QuizResponseSummary {
        try await get(QuizResponseSummary.self, "api/assignments/\(id)/quiz-responses")
    }

    public func quizResponseDetail(_ id: String) async throws -> QuizResponseDetail {
        try await get(QuizResponseDetail.self, "api/assignments/\(id)/quiz-responses/detail")
    }

    private func classic(_ id: String, _ action: String, method: String, body: [String: Any]? = nil) async throws -> ClassicQuizSession {
        let json = try body.map { try JSONSerialization.data(withJSONObject: $0) }
        let data = try await call("api/assignments/\(id)/\(action)", method: method, json: json, timeout: 90)
        do {
            return ClassicQuizSession(try JSONDecoder().decode(JSONValue.self, from: data))
        } catch {
            throw KadaiAPIError.decoding
        }
    }

    public func fetchQuizInfo(assignmentId: String, refresh: Bool = false) async throws -> QuizInfo {
        try await get(QuizInfo.self, "api/assignments/\(assignmentId)/quiz-info",
                      query: refresh ? [URLQueryItem(name: "refresh", value: "true")] : [], timeout: 45)
    }

    public func launchQuiz(assignmentId: String) async throws -> QuizLaunch {
        let data = try await call("api/assignments/\(assignmentId)/quiz-launch", method: "POST", timeout: 60)
        return try decode(QuizLaunch.self, from: data)
    }

    public func classicSession(assignmentId: String) async throws -> ClassicQuizSession {
        try await classic(assignmentId, "classic-session", method: "GET")
    }

    /// 受験を始める（受験回数を1回使う）
    public func classicStart(assignmentId: String) async throws -> ClassicQuizSession {
        try await classic(assignmentId, "classic-start", method: "POST")
    }

    /// 提出（取り消せない）
    public func classicSubmit(assignmentId: String, session: ClassicQuizSession, values: [Int: JSONValue]) async throws -> ClassicQuizSession {
        try await classic(assignmentId, "classic-submit", method: "POST", body: session.submitBody(values))
    }

    /// 提出した直後に、自分の分の取得を急いでもらう（提出済みをすぐ反映する）
    public func refreshCanvasNow() async throws {
        _ = try await call("api/me/canvas/refresh", method: "POST", query: [URLQueryItem(name: "force", value: "true")])
    }
}
