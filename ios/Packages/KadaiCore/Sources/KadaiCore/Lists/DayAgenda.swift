import Foundation

// 課題の一覧を日ごとにまとめる計算（日付はすべて日本時間）。frontend/src/agenda.ts と同じ規則。
// `now` を引数で受け取るので、時刻を固定してテストできる。

public struct AssignmentDayGroup: Sendable, Equatable, Identifiable {
    /// 「2026-12-22」の形。締切なしは nil
    public var day: String?
    public var items: [LocalAssignment]

    public var id: String { day ?? "none" }

    public init(day: String?, items: [LocalAssignment]) {
        self.day = day
        self.items = items
    }
}

/// 時間割から出した 1 コマ（`/api/ios/sync` の calendar_days[].classes）。
public struct AgendaClass: Sendable, Equatable {
    public enum Status: String, Sendable { case normal, cancelled, makeup }

    public var courseId: Int
    public var name: String
    public var periodNo: Int
    public var start: String
    public var end: String
    public var rooms: String
    public var status: Status
    public var roomChanged: Bool

    public init(
        courseId: Int, name: String, periodNo: Int, start: String, end: String,
        rooms: String = "", status: Status = .normal, roomChanged: Bool = false
    ) {
        self.courseId = courseId
        self.name = name
        self.periodNo = periodNo
        self.start = start
        self.end = end
        self.rooms = rooms
        self.status = status
        self.roomChanged = roomChanged
    }

    init?(json: JSONValue) {
        guard let name = json.text("name") else { return nil }
        self.init(
            courseId: json.whole("course_id") ?? 0,
            name: name,
            periodNo: json.whole("period_no") ?? 0,
            start: json.text("start") ?? "",
            end: json.text("end") ?? "",
            rooms: json.text("rooms") ?? "",
            status: json.text("status").flatMap(Status.init(rawValue:)) ?? .normal,
            roomChanged: json.flag("room_changed")
        )
    }

    /// 画面に出す名前。見出しで今の Q と分かるので、末尾の「(4Q)」を落とす
    public var shortName: String {
        name.replacingOccurrences(of: #"\([1-4]Q\)$"#, with: "", options: .regularExpression)
    }
}

/// カレンダーに手で入れた予定（calendar_days[].items）。
public struct AgendaEvent: Sendable, Equatable {
    public var id: Int
    public var title: String
    public var startTime: String?
    public var endTime: String?
    public var place: String

    public init(id: Int, title: String, startTime: String? = nil, endTime: String? = nil, place: String = "") {
        self.id = id
        self.title = title
        self.startTime = startTime
        self.endTime = endTime
        self.place = place
    }

    init?(json: JSONValue) {
        guard let id = json.whole("id"), let title = json.text("title") else { return nil }
        self.init(
            id: id,
            title: title,
            startTime: json.text("start_time"),
            endTime: json.text("end_time"),
            place: json.text("place") ?? ""
        )
    }
}

/// ある 1 日の授業と予定。
public struct AgendaDay: Sendable, Equatable {
    public var date: String
    public var classes: [AgendaClass]
    public var events: [AgendaEvent]

    public init(date: String, classes: [AgendaClass] = [], events: [AgendaEvent] = []) {
        self.date = date
        self.classes = classes
        self.events = events
    }

    /// 端末内 DB の calendar_days の 1 行から読む。読めない授業・予定は飛ばす
    public init?(json: JSONValue) {
        guard let date = json.text("date") else { return nil }
        self.init(
            date: date,
            classes: json.list("classes").compactMap(AgendaClass.init(json:)),
            events: json.list("items").compactMap(AgendaEvent.init(json:))
        )
    }
}

public enum TodayRow: Sendable, Equatable, Identifiable {
    case lesson(AgendaClass)
    case event(AgendaEvent)
    case task(LocalAssignment)

    public var id: String {
        switch self {
        case .lesson(let c): return "class-\(c.periodNo)-\(c.courseId)-\(c.status.rawValue)"
        case .event(let e): return "event-\(e.id)"
        case .task(let a): return "task-\(a.id)"
        }
    }
}

public enum DayAgenda {
    private static let weekdays = ["日", "月", "火", "水", "木", "金", "土"]

    /// 日本時間の日付（「2026-12-22」）。
    public static func dayKey(_ date: Date) -> String {
        let c = KadaiDate.jst.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    /// 締切の日ごとに分ける。並びは受け取った順のまま（締切が近い順、締切なしは最後）。
    public static func groupByDay(_ items: [LocalAssignment]) -> [AssignmentDayGroup] {
        var groups: [AssignmentDayGroup] = []
        for a in items {
            let day = a.dueAt.map(dayKey)
            if let last = groups.indices.last, groups[last].day == day {
                groups[last].items.append(a)
            } else {
                groups.append(AssignmentDayGroup(day: day, items: [a]))
            }
        }
        return groups
    }

    /// 日の見出し。「今日 12/22（火）」と、あさってからは「6日後」を添える。
    public static func heading(_ day: String?, today: String) -> (label: String, after: String) {
        guard let day else { return ("締切なし", "") }
        guard let date = dateOf(day), let base = dateOf(today) else { return (day, "") }
        let c = KadaiDate.jst.dateComponents([.month, .day, .weekday], from: date)
        let text = "\(c.month ?? 0)/\(c.day ?? 0)（\(weekdays[((c.weekday ?? 1) - 1) % 7])）"
        let diff = KadaiDate.jst.dateComponents([.day], from: base, to: date).day ?? 0
        if diff == 0 { return ("今日 \(text)", "") }
        if diff == 1 { return ("明日 \(text)", "") }
        return (text, diff > 1 ? "\(diff)日後" : "")
    }

    /// 今日の授業・予定・締切を、時刻順の 1 本の並びにする。時刻のないもの（終日の予定など）は先頭。
    /// 終わった授業と予定は出さない。休講は、行かなくてよいと分かるように残す。
    public static func todayRows(day: AgendaDay?, tasks: [LocalAssignment], now: Date) -> [TodayRow] {
        let nowMinutes = minutesInDay(now)
        var rows: [(at: Int, row: TodayRow)] = []
        for c in day?.classes ?? [] {
            if let end = minutes(of: c.end), end <= nowMinutes { continue }
            rows.append((minutes(of: c.start) ?? -1, .lesson(c)))
        }
        for e in day?.events ?? [] {
            if let last = (e.endTime ?? e.startTime).flatMap(minutes(of:)), last < nowMinutes { continue }
            rows.append((e.startTime.flatMap(minutes(of:)) ?? -1, .event(e)))
        }
        for a in tasks {
            rows.append((a.dueAt.map(minutesInDay) ?? -1, .task(a)))
        }
        // 同じ時刻のものは入れた順（授業 → 予定 → 締切）のまま
        return rows.enumerated()
            .sorted { ($0.element.at, $0.offset) < ($1.element.at, $1.offset) }
            .map { $0.element.row }
    }

    /// 今日の「次に行く授業」（授業中ならその授業）。休講と終わった授業は除く
    public static func nextClass(day: AgendaDay?, now: Date) -> (lesson: AgendaClass, isOngoing: Bool)? {
        let nowMinutes = minutesInDay(now)
        var best: (start: Int, lesson: AgendaClass)?
        for c in day?.classes ?? [] where c.status != .cancelled {
            guard let start = minutes(of: c.start), let end = minutes(of: c.end), end > nowMinutes else { continue }
            if let current = best, current.start <= start { continue }
            best = (start, c)
        }
        return best.map { ($0.lesson, $0.start <= nowMinutes) }
    }

    private static func dateOf(_ day: String) -> Date? {
        let p = day.split(separator: "-").compactMap { Int($0) }
        guard p.count == 3 else { return nil }
        return KadaiDate.jst.date(from: DateComponents(year: p[0], month: p[1], day: p[2]))
    }

    /// 「13:25」→ 805
    private static func minutes(of text: String) -> Int? {
        let p = text.split(separator: ":").compactMap { Int($0) }
        return p.count >= 2 ? p[0] * 60 + p[1] : nil
    }

    private static func minutesInDay(_ date: Date) -> Int {
        let c = KadaiDate.jst.dateComponents([.hour, .minute], from: date)
        return (c.hour ?? 0) * 60 + (c.minute ?? 0)
    }
}

private extension JSONValue {
    func text(_ key: String) -> String? { self[key]?.stringValue }
    func whole(_ key: String) -> Int? { self[key]?.intValue }

    func flag(_ key: String) -> Bool {
        if case .bool(let b)? = self[key] { return b }
        return false
    }

    func list(_ key: String) -> [JSONValue] {
        if case .array(let a)? = self[key] { return a }
        return []
    }
}
