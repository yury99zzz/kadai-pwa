import Foundation

/// GET /api/me/canvas（Canvas 連携状態と直接提出の可否）。
public struct CanvasLinkStatus: Codable, Sendable, Equatable {
    public var available: Bool
    public var linked: Bool
    public var status: String?
    public var expiresAt: Date?
    public var adminToken: Bool
    public var tokenPageUrl: String?

    public var canSubmitDirectly: Bool {
        (linked && status == "ok") || adminToken
    }

    public init(
        available: Bool,
        linked: Bool,
        status: String? = nil,
        expiresAt: Date? = nil,
        adminToken: Bool = false,
        tokenPageUrl: String? = nil
    ) {
        self.available = available
        self.linked = linked
        self.status = status
        self.expiresAt = expiresAt
        self.adminToken = adminToken
        self.tokenPageUrl = tokenPageUrl
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            available: try c.decodeIfPresent(Bool.self, forKey: .available) ?? false,
            linked: try c.decodeIfPresent(Bool.self, forKey: .linked) ?? false,
            status: try c.decodeIfPresent(String.self, forKey: .status),
            expiresAt: try c.decodeIfPresent(Date.self, forKey: .expiresAt),
            adminToken: try c.decodeIfPresent(Bool.self, forKey: .adminToken) ?? false,
            tokenPageUrl: try c.decodeIfPresent(String.self, forKey: .tokenPageUrl)
        )
    }
}

/// POST /api/assignments/{id}/submit の応答。
public struct SubmitResult: Codable, Sendable, Equatable {
    public var submittedFiles: Int
    public var submittedAt: Date

    public init(submittedFiles: Int, submittedAt: Date) {
        self.submittedFiles = submittedFiles
        self.submittedAt = submittedAt
    }
}

public enum ScheduleStatus: String, Codable, Sendable, Equatable {
    case none
    case pending
    case submitting
    case done
    case failed
    case cancelled

    public var isActive: Bool {
        self == .pending || self == .submitting
    }
}

/// GET / POST / DELETE /api/assignments/{id}/schedule-submit の応答。
public struct ScheduleState: Codable, Sendable, Equatable {
    public var status: ScheduleStatus
    public var submitAt: Date?
    public var attempts: Int
    public var lastError: String?
    public var finishedAt: Date?
    public var fileNames: [String]

    public init(
        status: ScheduleStatus,
        submitAt: Date? = nil,
        attempts: Int = 0,
        lastError: String? = nil,
        finishedAt: Date? = nil,
        fileNames: [String] = []
    ) {
        self.status = status
        self.submitAt = submitAt
        self.attempts = attempts
        self.lastError = lastError
        self.finishedAt = finishedAt
        self.fileNames = fileNames
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawStatus = try c.decodeIfPresent(String.self, forKey: .status) ?? "none"
        self.init(
            status: ScheduleStatus(rawValue: rawStatus) ?? .none,
            submitAt: try c.decodeIfPresent(Date.self, forKey: .submitAt),
            attempts: try c.decodeIfPresent(Int.self, forKey: .attempts) ?? 0,
            lastError: try c.decodeIfPresent(String.self, forKey: .lastError),
            finishedAt: try c.decodeIfPresent(Date.self, forKey: .finishedAt),
            fileNames: try c.decodeIfPresent([String].self, forKey: .fileNames) ?? []
        )
    }
}

/// GET /api/assignments?status=pending（AssignmentOut）の要素。Share Extension での対象課題ピッカー用。
public struct PendingAssignmentSummary: Codable, Sendable, Equatable, Identifiable {
    public var id: String
    public var courseId: Int
    public var courseName: String
    public var type: String
    public var title: String
    public var dueAt: Date?
    public var unlockAt: Date?

    public var submissionKind: SubmissionKind? {
        SubmissionNaming.parseSubmission(courseName: courseName, title: title, type: type)
    }

    public func isOverdue(now: Date) -> Bool {
        guard let dueAt else { return false }
        return dueAt <= now
    }

    /// 共有からの提出で並べる順：これからの締切が近い順 → 締切なし → 締切を過ぎたもの（最近のものから）
    public static func orderedForShare(_ items: [PendingAssignmentSummary], now: Date) -> [PendingAssignmentSummary] {
        func rank(_ a: PendingAssignmentSummary) -> Int {
            a.dueAt == nil ? 1 : (a.isOverdue(now: now) ? 2 : 0)
        }
        return items.sorted { a, b in
            let (ra, rb) = (rank(a), rank(b))
            if ra != rb { return ra < rb }
            guard let da = a.dueAt, let db = b.dueAt, da != db else { return a.id < b.id }
            return ra == 2 ? da > db : da < db
        }
    }

    public init(
        id: String,
        courseId: Int,
        courseName: String,
        type: String,
        title: String,
        dueAt: Date? = nil,
        unlockAt: Date? = nil
    ) {
        self.id = id
        self.courseId = courseId
        self.courseName = courseName
        self.type = type
        self.title = title
        self.dueAt = dueAt
        self.unlockAt = unlockAt
    }
}

public enum SubmissionAPIError: Error, Equatable, LocalizedError {
    case unauthorized
    case network
    case serverMessage(status: Int, detail: String)
    case decoding
    case validation(SubmissionValidationError)

    /// 失敗に見えても Canvas には出ているかもしれないか（出し直す前に確かめる）。
    public var mayHaveBeenSubmitted: Bool {
        switch self {
        case .network, .decoding: return true
        case .serverMessage(let status, _): return status >= 500
        case .unauthorized, .validation: return false
        }
    }

    public var errorDescription: String? {
        switch self {
        case .unauthorized:
            return "ログインが切れました。アプリを開いてログインし直してください。"
        case .network:
            return "通信できませんでした。電波の良い場所でやり直してください。"
        case .serverMessage(_, let detail):
            return detail
        case .decoding:
            return "サーバーの応答を読み取れませんでした。"
        case .validation(let err):
            return err.errorDescription
        }
    }
}
