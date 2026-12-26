import Foundation
import GRDB

/// 解いている途中の下書き（この端末だけ。提出するまでサーバーには送らない）
public struct QuizDraftEntry: Sendable, Equatable {
    public var identity: String
    public var value: JSONValue
    public init(identity: String, value: JSONValue) {
        self.identity = identity
        self.value = value
    }
}

extension LocalDatabase {
    public func saveQuizDraft(
        assignmentId: String, kind: String, attemptKey: String, questions: [QuizQuestion], values: [Int: JSONValue], at now: Date = Date()
    ) throws {
        let saved = KadaiDate.format(now)
        try writer.write { db in
            try db.execute(
                sql: "DELETE FROM quiz_drafts WHERE assignment_id = ? AND attempt_key = ?", arguments: [assignmentId, attemptKey]
            )
            for q in questions {
                guard let value = values[q.position] else { continue }
                try db.execute(
                    sql: """
                    INSERT INTO quiz_drafts (assignment_id, quiz_kind, attempt_key, item_key, identity_hash, response_json, saved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    arguments: [assignmentId, kind, attemptKey, String(q.position), QuizIdentity.identity(q), try value.jsonString(), saved]
                )
            }
        }
    }

    /// 問題の中身が同じ下書きだけを返す
    public func quizDraft(assignmentId: String, attemptKey: String, questions: [QuizQuestion]) throws -> [Int: JSONValue] {
        let rows: [(String, String, String)] = try writer.read { db in
            try Row.fetchAll(
                db, sql: "SELECT item_key, identity_hash, response_json FROM quiz_drafts WHERE assignment_id = ? AND attempt_key = ?",
                arguments: [assignmentId, attemptKey]
            ).map { ($0["item_key"], $0["identity_hash"], $0["response_json"]) }
        }
        let identities = Dictionary(questions.map { (String($0.position), QuizIdentity.identity($0)) }, uniquingKeysWith: { a, _ in a })
        var out: [Int: JSONValue] = [:]
        for (key, identity, text) in rows where identities[key] == identity {
            if let position = Int(key), let value = try? JSONValue.parse(text) { out[position] = value }
        }
        return out
    }

    public func clearQuizDraft(assignmentId: String, attemptKey: String) throws {
        try writer.write { db in
            try db.execute(
                sql: "DELETE FROM quiz_drafts WHERE assignment_id = ? AND attempt_key = ?", arguments: [assignmentId, attemptKey]
            )
        }
    }
}
