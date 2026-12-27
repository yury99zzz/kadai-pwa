import Foundation

/// 詳細画面の再読み込みと端末キャッシュの照合に同じ項目を使う。
public struct QuizRevision: Codable, Equatable, Sendable {
    let title: String
    let description: String?
    let unlockAt: Date?
    let dueAt: Date?
    let canvasUpdatedAt: Date?
    let type: String
    let kind: String?
    let quizVersion: Int?

    public init(_ a: LocalAssignment) {
        title = a.title
        description = a.descriptionHtml
        unlockAt = a.unlockAt
        dueAt = a.dueAt
        canvasUpdatedAt = a.canvasUpdatedAt
        type = a.type
        kind = a.quizKind
        quizVersion = a.quizVersion
    }
}

public struct SavedQuizDetail: Codable, Equatable, Sendable {
    let revision: QuizRevision
    let value: QuizDetailCache

    public init(_ value: QuizDetailCache, for assignment: LocalAssignment) {
        revision = QuizRevision(assignment)
        self.value = value
    }

    public func cached(for assignment: LocalAssignment, now: Date) -> QuizDetailCache? {
        guard revision == QuizRevision(assignment), value.reusable(now: now) else { return nil }
        return value
    }
}

extension LocalDatabase {
    public func saveQuizDetail(_ value: QuizDetailCache?, for assignment: LocalAssignment) throws {
        let key = "quiz_detail:\(assignment.id)"
        guard let value else {
            try removeMeta(key)
            return
        }
        let data = try JSONEncoder().encode(SavedQuizDetail(value, for: assignment))
        try setMeta(key, String(decoding: data, as: UTF8.self))
    }
}

public enum QuizDetailCache: Codable, Equatable, Sendable {
    case beforeUnlock(info: QuizInfo, submission: MySubmission, unlockAt: Date)
    case locked(info: QuizInfo, fetchedAt: Date)
    case finalScore(info: QuizInfo, submission: MySubmission)

    public static func unpublished(_ assignment: LocalAssignment, now: Date) -> Bool {
        (assignment.type == "quiz" || assignment.quizKind != nil)
            && (assignment.unlockAt.map { $0 > now } ?? false)
    }

    public var info: QuizInfo {
        switch self {
        case let .beforeUnlock(info, _, _), let .locked(info, _), let .finalScore(info, _): return info
        }
    }

    /// 前提条件によるロック中も採点状態は取り直す。
    public var submission: MySubmission? {
        switch self {
        case let .beforeUnlock(_, sub, _), let .finalScore(_, sub): return sub
        case .locked: return nil
        }
    }

    public func reusable(now: Date) -> Bool {
        switch self {
        case let .beforeUnlock(_, _, unlock): return now < unlock
        case let .finalScore(info, _): return Self.isClosed(info, now: now)
        case let .locked(info, fetchedAt):
            if let unlock = info.unlockAt, fetchedAt < unlock, unlock <= now { return false }
            return now >= fetchedAt && now.timeIntervalSince(fetchedAt) < 3600
        }
    }

    private static func isClosed(_ info: QuizInfo, now: Date) -> Bool {
        let exhausted = info.attempts?.unlimited != true && info.attempts?.remaining == 0
        return exhausted || (info.lockAt.map { $0 < now } ?? false)
    }

    public static func result(info: QuizInfo, fetchedAt: Date, submission: MySubmission?, now: Date,
                              unlockAt: Date? = nil) -> Self? {
        if let unlockAt, fetchedAt < unlockAt {
            guard now < unlockAt, let submission else { return nil }
            return .beforeUnlock(info: info, submission: submission, unlockAt: unlockAt)
        }
        if let submission, submission.available, submission.graded == true, submission.score != nil,
           isClosed(info, now: now) {
            return .finalScore(info: info, submission: submission)
        }
        return info.reason == "locked" ? .locked(info: info, fetchedAt: fetchedAt) : nil
    }
}
