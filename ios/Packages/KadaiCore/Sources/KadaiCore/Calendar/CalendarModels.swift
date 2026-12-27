import Foundation

// backend/app/api/calendar.py・events.py・portal.py・timetable の返事の形。
// 端末内 DB に残っている同期の calendar_days も同じ形なので、項目が欠けていても読めるようにする。

public struct CalendarClass: Codable, Sendable, Equatable, Hashable {
    public var courseId: Int
    public var name: String
    public var periodNo: Int
    public var start: String
    public var end: String
    public var rooms: String
    public var certain: Bool
    public var year: Int?
    public var code: String?
    public var lesson: String?
    /// normal / cancelled（休講）/ makeup（補講）
    public var status: String
    public var roomChanged: Bool
    public var note: String?
    public var examHint: String?
    public var examLesson: Int?
    public var examTag: String?
    public var examDismissed: Bool

    public var isCancelled: Bool { status == "cancelled" }
    public var isMakeup: Bool { status == "makeup" }
    /// シラバスの試験の目安が出ている授業か（休講でなく、「試験はない」と消されていない）
    public var hasHint: Bool { examHint != nil && status == "normal" && !examDismissed }
}

extension CalendarClass {
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        courseId = try c.decode(Int.self, forKey: .courseId)
        name = try c.decode(String.self, forKey: .name)
        periodNo = try c.decodeIfPresent(Int.self, forKey: .periodNo) ?? 0
        start = try c.decodeIfPresent(String.self, forKey: .start) ?? ""
        end = try c.decodeIfPresent(String.self, forKey: .end) ?? ""
        rooms = try c.decodeIfPresent(String.self, forKey: .rooms) ?? ""
        certain = try c.decodeIfPresent(Bool.self, forKey: .certain) ?? true
        year = try c.decodeIfPresent(Int.self, forKey: .year)
        code = try c.decodeIfPresent(String.self, forKey: .code)
        lesson = try c.decodeIfPresent(String.self, forKey: .lesson)
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? "normal"
        roomChanged = try c.decodeIfPresent(Bool.self, forKey: .roomChanged) ?? false
        note = try c.decodeIfPresent(String.self, forKey: .note)
        examHint = try c.decodeIfPresent(String.self, forKey: .examHint)
        examLesson = try c.decodeIfPresent(Int.self, forKey: .examLesson)
        examTag = try c.decodeIfPresent(String.self, forKey: .examTag)
        examDismissed = try c.decodeIfPresent(Bool.self, forKey: .examDismissed) ?? false
    }
}

public struct CalendarDeadline: Codable, Sendable, Equatable, Identifiable {
    public var id: String
    public var title: String
    public var courseName: String
    public var type: String
    public var dueAt: Date
    public var done: Bool
}

public struct Person: Codable, Sendable, Equatable, Hashable, Identifiable {
    public var id: Int
    public var displayName: String
}

public struct CalendarEvent: Codable, Sendable, Equatable, Identifiable {
    public var id: Int
    /// personal / members / course
    public var kind: String
    public var title: String
    public var day: String
    public var startTime: String?
    public var endTime: String?
    public var place: String
    public var memo: String
    public var mine: Bool
    public var creatorName: String?
    public var members: [Person]
    public var courseId: Int?
    public var courseName: String?
    public var tag: String?
    public var periodNo: Int?
    public var examLesson: Int?

    public var timeText: String {
        guard let startTime else { return "終日" }
        if let endTime { return "\(startTime)〜\(endTime)" }
        return startTime
    }
}

extension CalendarEvent {
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? "personal"
        title = try c.decode(String.self, forKey: .title)
        day = try c.decodeIfPresent(String.self, forKey: .day) ?? ""
        startTime = try c.decodeIfPresent(String.self, forKey: .startTime)
        endTime = try c.decodeIfPresent(String.self, forKey: .endTime)
        place = try c.decodeIfPresent(String.self, forKey: .place) ?? ""
        memo = try c.decodeIfPresent(String.self, forKey: .memo) ?? ""
        mine = try c.decodeIfPresent(Bool.self, forKey: .mine) ?? false
        creatorName = try c.decodeIfPresent(String.self, forKey: .creatorName)
        members = try c.decodeIfPresent([Person].self, forKey: .members) ?? []
        courseId = try c.decodeIfPresent(Int.self, forKey: .courseId)
        courseName = try c.decodeIfPresent(String.self, forKey: .courseName)
        tag = try c.decodeIfPresent(String.self, forKey: .tag)
        periodNo = try c.decodeIfPresent(Int.self, forKey: .periodNo)
        examLesson = try c.decodeIfPresent(Int.self, forKey: .examLesson)
    }
}

public struct CalendarDay: Codable, Sendable, Equatable {
    public var date: String
    /// 0=月〜6=日
    public var weekday: Int
    public var holiday: String?
    /// class / no_class / off
    public var status: String
    public var label: String?
    public var quarter: Int?
    public var events: [String]
    public var classes: [CalendarClass]
    public var deadlines: [CalendarDeadline]
    public var items: [CalendarEvent]
}

extension CalendarDay {
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        date = try c.decode(String.self, forKey: .date)
        weekday = try c.decodeIfPresent(Int.self, forKey: .weekday) ?? CalendarDates.weekday(of: date)
        holiday = try c.decodeIfPresent(String.self, forKey: .holiday)
        status = try c.decodeIfPresent(String.self, forKey: .status) ?? "off"
        label = try c.decodeIfPresent(String.self, forKey: .label)
        quarter = try c.decodeIfPresent(Int.self, forKey: .quarter)
        events = try c.decodeIfPresent([String].self, forKey: .events) ?? []
        classes = try c.decodeIfPresent([CalendarClass].self, forKey: .classes) ?? []
        deadlines = try c.decodeIfPresent([CalendarDeadline].self, forKey: .deadlines) ?? []
        items = try c.decodeIfPresent([CalendarEvent].self, forKey: .items) ?? []
    }

    public var statusText: String {
        if status == "class" {
            if let label { return label }
            return quarter.map { "授業あり（\($0)Q）" } ?? "授業あり"
        }
        if status == "no_class" { return "授業なし（\(label ?? "休み")）" }
        return weekday >= 5 ? "土日" : "授業期間外"
    }

    /// 同期で端末に残した 1 日分（`calendar_days` の 1 行）から読む。
    public static func fromStored(_ value: JSONValue) -> CalendarDay? {
        guard let text = try? value.jsonString() else { return nil }
        return try? KadaiJSON.decoder.decode(CalendarDay.self, from: Data(text.utf8))
    }
}

/// 予定を作る・変える時に送る形（backend の EventIn）。nil の項目は送らない（サーバーでは null になる）。
public struct EventInput: Encodable, Sendable, Equatable {
    public var kind: String
    public var title: String
    public var day: String
    public var startTime: String?
    public var endTime: String?
    public var place: String
    public var memo: String
    public var memberIds: [Int]
    public var courseId: Int?
    public var tag: String?
    public var periodNo: Int?
    public var examLesson: Int?

    public init(
        kind: String, title: String, day: String, startTime: String? = nil, endTime: String? = nil,
        place: String = "", memo: String = "", memberIds: [Int] = [], courseId: Int? = nil,
        tag: String? = nil, periodNo: Int? = nil, examLesson: Int? = nil
    ) {
        self.kind = kind
        self.title = title
        self.day = day
        self.startTime = startTime
        self.endTime = endTime
        self.place = place
        self.memo = memo
        self.memberIds = memberIds
        self.courseId = courseId
        self.tag = tag
        self.periodNo = periodNo
        self.examLesson = examLesson
    }

    enum CodingKeys: String, CodingKey {
        case kind, title, day, place, memo, tag
        case startTime = "start_time"
        case endTime = "end_time"
        case memberIds = "member_ids"
        case courseId = "course_id"
        case periodNo = "period_no"
        case examLesson = "exam_lesson"
    }
}

public enum EventTag {
    public static let all: [(value: String, label: String)] = [
        ("midterm", "中間テスト"), ("final", "期末テスト"), ("cancel", "休講"), ("other", "その他"),
    ]
    public static func label(_ tag: String?) -> String {
        all.first { $0.value == tag }?.label ?? "その他"
    }
}

extension ClassNotice {
    /// 一覧の行の見分け（同じお知らせが複数の授業に当たることがある）
    public var rowID: String { "\(id)-\(courseId)-\(when)" }
}

/// 自分の授業の、これからの休講・補講・教室変更（大学のポータルから）
public struct ClassNotice: Codable, Sendable, Equatable {
    public var id: Int
    /// cancel / makeup / change
    public var kind: String
    public var kindLabel: String
    public var courseId: Int
    public var courseName: String
    public var when: String
    public var dateFrom: String?
    public var newRooms: String
    public var reason: String
    public var remark: String

    public var detail: String {
        if kind == "cancel" { return reason.isEmpty ? "" : "理由：\(reason)" }
        if !newRooms.isEmpty { return "\(kind == "makeup" ? "教室" : "変更後の教室")：\(newRooms)" }
        return remark
    }
}

public struct WeekTimetable: Codable, Sendable, Equatable {
    public struct Cell: Codable, Sendable, Equatable {
        public var courseId: Int
        public var name: String
        public var rooms: String
        public var certain: Bool
        public var year: Int?
        public var code: String?
        public var roomChanged: Bool
        public var notes: [String]
    }

    public struct Period: Codable, Sendable, Equatable {
        public var no: Int
        public var start: String
        public var end: String
    }

    public struct Unscheduled: Codable, Sendable, Equatable {
        public var courseId: Int
        public var name: String
        public var periodText: String
        public var rooms: String
    }

    public var year: Int?
    public var quarter: Int
    public var currentQuarter: Int?
    public var weekdays: [String]
    public var periods: [Period]
    /// cells[曜日][時限 - 1]
    public var cells: [[[Cell]]]
    public var unscheduled: [Unscheduled]
    public var missingCount: Int

    public var isEmpty: Bool { cells.allSatisfy { $0.allSatisfy(\.isEmpty) } }
}
