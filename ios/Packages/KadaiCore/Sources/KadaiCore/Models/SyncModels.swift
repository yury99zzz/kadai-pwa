import Foundation

// backend/app/api/ios.py の IosSyncOut / WidgetSummaryOut / SyllabusBundleOut に厳密に合わせる。
// デコードは KadaiJSON.decoder（snake_case → camelCase。URL は htmlUrl のように Url になる点に注意）。

public struct MeInfo: Codable, Sendable, Equatable {
    public var libraryKey: String? = nil
    public var id: Int
    public var displayName: String
    public var isAdmin: Bool
    public var notify24h: Bool
    public var notify3h: Bool
    public var notify1h: Bool
    public var notifyNew: Bool
    public var notifyFeedback: Bool
    public var notifyPatch: Bool
    public var notifyCalendar: Bool
    public var quietStart: Int
    public var quietEnd: Int
    public var courseCount: Int
    public var pushCount: Int
    public var quizShareAvailable: Bool?
    public var quizShareAnswers: Bool?
    public var quizDataConsent: Bool?
    public var quizConsentAvailable: Bool?
    public var quizConsentRequired: Bool?
    public var quizAutoSubmit: Bool?
    public var quizAutoAvailable: Bool?
    /// true の間は、Canvas と連携する画面だけを出す（古いサーバーは返さない）
    public var canvasRequired: Bool?

    /// 利用停止中でも、オンになっている設定は解除できる。
    public var canChangeQuizAutoSubmit: Bool {
        quizAutoSubmit == true || (quizAutoSubmit == false && quizAutoAvailable == true)
    }
}

public struct CourseTimetableSlot: Codable, Sendable, Equatable {
    public var slot: String
    public var rooms: String
    public var certain: Bool
    /// 自分で選べる教室の候補（分かれる授業だけ。古いサーバーは返さない）
    public var options: [String]?
}

public struct CourseInfo: Codable, Sendable, Equatable {
    public var id: Int
    public var name: String
    public var selected: Bool
    public var termLabel: String
    public var isCurrent: Bool
    public var isPast: Bool
    public var timetable: [CourseTimetableSlot]
    public var syllabusYear: Int?
    public var syllabusCode: String?
}

extension CourseInfo {
    /// サーバーは term_label を null で返すことがある（学期が決まらない授業）。空文字として読む。
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: try c.decode(Int.self, forKey: .id),
            name: try c.decode(String.self, forKey: .name),
            selected: try c.decode(Bool.self, forKey: .selected),
            termLabel: try c.decodeIfPresent(String.self, forKey: .termLabel) ?? "",
            isCurrent: try c.decode(Bool.self, forKey: .isCurrent),
            isPast: try c.decode(Bool.self, forKey: .isPast),
            timetable: try c.decode([CourseTimetableSlot].self, forKey: .timetable),
            syllabusYear: try c.decodeIfPresent(Int.self, forKey: .syllabusYear),
            syllabusCode: try c.decodeIfPresent(String.self, forKey: .syllabusCode)
        )
    }
}

public enum AssignmentStatus: String, Codable, Sendable, Equatable {
    case pending
    case done
    case muted
}

public struct AssignmentItem: Codable, Sendable, Equatable {
    public var id: String
    public var courseId: Int
    public var courseName: String
    public var type: String
    public var title: String
    public var dueAt: Date?
    public var unlockAt: Date?
    public var canvasUpdatedAt: Date?
    public var quizVersion: Int?
    public var htmlUrl: String?
    public var formUrls: [String]
    public var done: Bool
    public var doneByCanvas: Bool
    public var canvasUnsubmitted: Bool
    public var muted: Bool
    public var isPast: Bool
    public var quizKind: String?
    public var status: AssignmentStatus
    public var description: String?
    public var scheduledStatus: String?
}

public struct SyncResponse: Codable, Sendable, Equatable {
    public var serverNow: Date
    public var me: MeInfo
    public var canvasLinked: Bool
    public var canvasStatus: String?
    public var pendingStateHash: String
    public var courses: [CourseInfo]
    public var assignments: [AssignmentItem]
    public var timetable: JSONValue
    public var calendarDays: [JSONValue]
    public var classNotices: [JSONValue]
    public var portalMessages: [JSONValue]
    public var patchNotes: [JSONValue]
    public var syllabusEtag: String
}

public struct WidgetAssignment: Codable, Sendable, Equatable {
    public var id: String
    public var title: String
    public var courseName: String
    public var dueAt: Date?
    public var unlockAt: Date?
    public var quizKind: String?
    public var urgency: String
}

public struct WidgetClass: Codable, Sendable, Equatable {
    public var day: String
    public var periodNo: Int
    public var start: String
    public var end: String
    public var courseId: Int
    public var name: String
    public var rooms: String
    public var status: String
    public var roomChanged: Bool
    public var examHint: String?
}

public struct WidgetSummary: Codable, Sendable, Equatable {
    public var generatedAt: Date
    public var pendingTotal: Int
    public var urgentCount24h: Int
    public var upcomingAssignments: [WidgetAssignment]
    public var todayStatus: String
    public var todayLabel: String?
    public var upcomingClasses: [WidgetClass]
}

public struct SyllabusItem: Codable, Sendable, Equatable {
    public var year: Int
    public var code: String
    public var name: String
    public var nameEn: String
    public var teachers: String
    public var dept: String
    public var grade: String
    public var credits: String
    public var termText: String
    public var slotsText: String
    public var quarters: String
    public var purpose: String
    public var goals: String
    public var grading: String
    public var notes: String
    public var planJson: String
    public var textbooksJson: String
}

public struct SyllabusBundle: Codable, Sendable, Equatable {
    public var etag: String
    public var count: Int
    public var items: [SyllabusItem]
}

/// オフラインで溜めた操作（提出済み・ミュート）。サーバーへは作成順に送る。
public enum MutationAction: String, Codable, Sendable, Equatable {
    case done
    case undone
    case mute
    case unmute
}

public struct PendingMutation: Sendable, Equatable {
    public var id: Int64
    public var assignmentId: String
    public var action: MutationAction
    public var createdAt: Date

    public init(id: Int64, assignmentId: String, action: MutationAction, createdAt: Date) {
        self.id = id
        self.assignmentId = assignmentId
        self.action = action
        self.createdAt = createdAt
    }
}
