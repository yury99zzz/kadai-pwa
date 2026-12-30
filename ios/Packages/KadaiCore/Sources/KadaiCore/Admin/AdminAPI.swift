import Foundation

// 運用者だけが使う画面の読み書き（backend/app/api/admin.py ほか）。サーバー側でも運用者かを確かめている。

public struct AdminStatus: Codable, Sendable, Equatable {
    public var lastSyncAt: Date?
    public var lastSyncAgeSec: Int?
    public var lastError: String?
    public var lastErrorAt: Date?
    public var failCount: Int
    public var intervalSec: Int
    public var tokenInvalid: Bool
    public var userCount: Int
    public var pushCount: Int
    public var courseCount: Int
    public var assignmentCount: Int
    public var canvasLinkedCount: Int
    public var canvasInvalidCount: Int
    public var adminTokenExpiresAt: Date?
    public var adminTokenLastExtendedAt: Date?
    public var tokenAutoExtendEnabled: Bool
    public var adminTokenExtendState: String?

    /// 運用者のトークンの自動延長の状態。赤くするかも返す
    public var extendSummary: (text: String, isError: Bool) {
        if !tokenAutoExtendEnabled {
            return ("オフ（止め弁 TOKEN_AUTO_EXTEND_ENABLED=false。全員分が止まっています）", false)
        }
        let last = adminTokenLastExtendedAt.map { "・最後に延ばした日 \(JSTFormat.full($0))" } ?? "・まだ延ばしていません"
        switch adminTokenExtendState {
        case "denied": return ("オン\(last)・運用者のトークンでは更新できません（発行し直して.envを差し替えてください）", true)
        case "error": return ("オン\(last)・運用者のトークンの延長が一時的に失敗しています（やり直します）", false)
        default: return ("オン\(last)", false)
        }
    }
}

public struct AdminTimetable: Codable, Sendable, Equatable {
    public var enabled: Bool
    public var year: Int?
    public var lastOkAt: Date?
    public var lastError: String?
    public var failCount: Int
    public var authInvalid: Bool
    public var lastSummary: [String: JSONValue]?
    public var activeRowCount: Int
    public var pendingChangeCount: Int
}

public struct AdminTimetableSync: Codable, Sendable, Equatable {
    public var status: String
    public var message: String
    public var summary: [String: JSONValue]?

    public var text: String {
        let label = ["ok": "取得しました", "unchanged": "前回から変わっていません",
                     "failed": "取得に失敗しました", "auth_invalid": "Google の許可が無効です"]
        if status == "ok", let s = summary {
            func n(_ key: String) -> Int { s[key]?.intValue ?? 0 }
            return "\(label["ok"]!)（\(n("total"))行 / 変更\(n("changed"))・追加\(n("added"))・削除\(n("removed"))）"
        }
        return (label[status] ?? status) + (message.isEmpty ? "" : "：\(message)")
    }
}

public struct AdminPortal: Codable, Sendable, Equatable {
    public var enabled: Bool
    public var running: Bool
    public var syncTimes: [String]
    public var lastOkAt: Date?
    public var lastError: String?
    public var lastErrorAt: Date?
    public var authInvalid: Bool
    public var summary: [String: JSONValue]?
    public var noticesActive: Int
    public var messagesTotal: Int
    public var messagesVisible: Int
}

public struct AdminCourse: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String
    public var courseCode: String?
    public var displayName: String?
    public var isHidden: Bool
    public var isDefault: Bool
    public var isActive: Bool
    public var selectedCount: Int
    public var termLabel: String?
    public var isCurrent: Bool
    public var isPast: Bool

    public var shownName: String { displayName?.isEmpty == false ? displayName! : name }
}

public struct AdminDevice: Codable, Sendable, Equatable, Identifiable {
    public var kind: String
    public var lastSeenAt: Date
    public var appVersion: String?

    public var id: String { kind }
}

public struct AdminHealth: Codable, Sendable, Equatable {
    public struct Attention: Codable, Sendable, Equatable, Identifiable {
        public var userId: Int
        public var displayName: String
        public var problems: [String]
        public var id: Int { userId }
    }

    public struct Scheduled: Codable, Sendable, Equatable {
        public var userId: Int
        public var displayName: String
        public var title: String
        public var submitAt: Date
        public var status: String
        public var error: String?

        public var statusText: String {
            ["pending": "待機中", "submitting": "提出中", "done": "提出した", "failed": "失敗"][status] ?? status
        }
    }

    public struct QuizProblem: Codable, Sendable, Equatable {
        public var userId: Int
        public var displayName: String
        public var title: String
        public var createdAt: Date
        public var status: String

        public var statusText: String { status == "stopped" ? "自動提出を停止" : "自動提出の結果が未確認" }
    }

    public var problems: [String]
    public var attention: [Attention]
    public var scheduled: [Scheduled]
    public var quizProblems: [QuizProblem]
    public var backupLastOkAt: Date?
    public var backupFullOkAt: Date?
    public var materialsBytes: Int
    public var materialsMaxBytes: Int
}

public struct AdminUser: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var displayName: String
    public var isAdmin: Bool
    public var textbookAllowed: Bool?
    public var createdAt: Date
    public var lastSeenAt: Date?
    public var pushCount: Int
    public var lastPushAt: Date?
    public var courseIds: [Int]
    public var canvasLinked: Bool
    public var canvasStatus: String?
    public var canvasExpiresAt: Date?
    public var canvasAutoExtend: Bool
    public var canvasLastExtendedAt: Date?
    public var canvasExtendState: String?
    // ここから下は、古いサーバーでは返らない
    public var devices: [AdminDevice]?
    public var syncLastAt: Date?
    public var syncFailCount: Int?
    public var syncError: String?
    public var problems: [String]?

    /// iOS アプリにまだ入っていない人（移行を案内する相手）
    public var isWebOnly: Bool { !(devices ?? []).contains { $0.kind == "iOSアプリ" } }
    public var needsAttention: Bool { !(problems ?? []).isEmpty }

    public var extendText: String {
        if !canvasAutoExtend { return "自動延長：オフ" }
        let last = canvasLastExtendedAt.map { "・最後に延ばした日 \(JSTFormat.full($0))" } ?? ""
        switch canvasExtendState {
        case "denied": return "自動延長：オン（更新できない）\(last)"
        case "error": return "自動延長：オン（一時的に失敗・やり直します）\(last)"
        default: return "自動延長：オン\(last)"
        }
    }
}

public struct AdminCanvasProfile: Codable, Sendable, Equatable, Identifiable {
    public var userId: Int
    public var displayName: String
    public var studentId: String?
    public var loginId: String?
    public var email: String?
    public var error: String?

    public var id: Int { userId }
}

public struct AdminViewLog: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var targetName: String
    public var kind: String
    public var createdAt: Date
}

public struct AdminQuarterPeriod: Codable, Sendable, Equatable {
    public var year: Int
    public var quarter: Int
    public var startDate: String
    public var endDate: String
}

public struct AdminCurrentQuarter: Codable, Sendable, Equatable {
    public var year: Int
    public var quarter: Int
    public var startDate: String
    public var endDate: String
    public var estimated: Bool
}

public struct AdminQuarters: Codable, Sendable, Equatable {
    public var periods: [AdminQuarterPeriod]
    public var current: AdminCurrentQuarter?
    public var nextYearEntered: Bool
}

public struct AdminAcademicDay: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    public var startDate: String
    public var endDate: String
    public var kind: String
    public var title: String
    public var asWeekday: Int?

    public static let kindLabels = ["no_class": "授業なし", "class": "授業あり（祝日でも）", "event": "行事"]
    public static let weekdays = ["月", "火", "水", "木", "金"]
}

extension URLSessionKadaiAPI {
    private func adminRequest<T: Decodable>(_ type: T.Type, _ path: String, method: String, body: [String: Any]? = nil, timeout: TimeInterval = 30) async throws -> T {
        let json = try body.map { try JSONSerialization.data(withJSONObject: $0) }
        return try decode(type, from: try await call(path, method: method, json: json, timeout: timeout))
    }

    public func adminStatus() async throws -> AdminStatus { try await get(AdminStatus.self, "api/admin/status") }
    public func adminHealth() async throws -> AdminHealth { try await get(AdminHealth.self, "api/admin/health") }
    public func adminTimetable() async throws -> AdminTimetable { try await get(AdminTimetable.self, "api/admin/timetable") }
    public func adminTimetableSync() async throws -> AdminTimetableSync {
        try await adminRequest(AdminTimetableSync.self, "api/admin/timetable/sync", method: "POST", timeout: 120)
    }
    public func adminPortal() async throws -> AdminPortal { try await get(AdminPortal.self, "api/admin/portal/status") }
    public func adminPortalSync() async throws { _ = try await call("api/admin/portal/sync", method: "POST") }

    /// 最新のパッチノートの通知を、運用者の端末にだけ試しに送る。戻り値は送れた件数
    public func adminPatchTestPush() async throws -> Int {
        let data = try await call("api/patch-notes/test-push", method: "POST", timeout: 30)
        let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        return object?["sent"] as? Int ?? 0
    }

    public func adminCourses() async throws -> [AdminCourse] { try await get([AdminCourse].self, "api/admin/courses") }
    public func adminPatchCourse(id: Int, displayName: String? = nil, isHidden: Bool? = nil) async throws -> AdminCourse {
        var body: [String: Any] = [:]
        if let displayName { body["display_name"] = displayName }
        if let isHidden { body["is_hidden"] = isHidden }
        return try await adminRequest(AdminCourse.self, "api/admin/courses/\(id)", method: "PATCH", body: body)
    }

    public func adminUsers() async throws -> [AdminUser] { try await get([AdminUser].self, "api/admin/users") }
    public func adminSetTextbookAccess(userId: Int, allowed: Bool) async throws -> Bool {
        try await adminRequest(Bool.self, "api/admin/users/\(userId)/textbooks", method: "PUT", body: ["allowed": allowed])
    }

    public func adminPutUserCourses(userId: Int, courseIds: [Int]) async throws -> AdminUser {
        try await adminRequest(AdminUser.self, "api/admin/users/\(userId)/courses", method: "PUT", body: ["course_ids": courseIds])
    }
    public func adminCanvasProfile(userId: Int) async throws -> AdminCanvasProfile {
        try await get(AdminCanvasProfile.self, "api/admin/users/\(userId)/canvas-profile", timeout: 60)
    }
    public func adminCanvasProfiles() async throws -> [AdminCanvasProfile] {
        try await get([AdminCanvasProfile].self, "api/admin/canvas-profiles", timeout: 120)
    }
    public func adminDeviceCode(userId: Int) async throws -> DeviceCodeInfo {
        try await adminRequest(DeviceCodeInfo.self, "api/admin/users/\(userId)/device-code", method: "POST")
    }
    public func adminDeleteUser(id: Int) async throws { _ = try await call("api/admin/users/\(id)", method: "DELETE", timeout: 60) }
    public func adminViewLogs() async throws -> [AdminViewLog] { try await get([AdminViewLog].self, "api/admin/view-logs") }

    public func adminBlocks() async throws -> [Int] {
        try await get([Int].self, "api/admin/canvas-blocks")
    }
    public func adminUnblock(id: Int) async throws {
        _ = try await call("api/admin/canvas-blocks/\(id)", method: "DELETE")
    }

    public func adminQuarters() async throws -> AdminQuarters { try await get(AdminQuarters.self, "api/admin/quarters") }
    public func adminPutQuarters(year: Int, periods: [(quarter: Int, start: String, end: String)]) async throws -> AdminQuarters {
        let list = periods.map { ["quarter": $0.quarter, "start_date": $0.start, "end_date": $0.end] as [String: Any] }
        return try await adminRequest(AdminQuarters.self, "api/admin/quarters", method: "PUT", body: ["year": year, "periods": list])
    }

    public func adminAcademicDays() async throws -> [AdminAcademicDay] {
        try await get([AdminAcademicDay].self, "api/admin/academic-days")
    }
    public func adminAddAcademicDay(start: String, end: String?, kind: String, title: String, asWeekday: Int?) async throws {
        _ = try await adminRequest(AdminAcademicDay.self, "api/admin/academic-days", method: "POST", body: [
            "start_date": start, "end_date": end.map { $0 as Any } ?? NSNull(), "kind": kind, "title": title,
            "as_weekday": asWeekday.map { $0 as Any } ?? NSNull(),
        ])
    }
    public func adminDeleteAcademicDay(id: Int) async throws {
        _ = try await call("api/admin/academic-days/\(id)", method: "DELETE")
    }
}
