import Foundation
import KadaiCore

/// DemoMode のカレンダーの返事。予定の追加・変更・削除は、起動している間だけ覚える。
extension DemoServer {
    static func resetCalendar() { extraEvents = nil; nextEventId = 100; dismissedHint = false }
    nonisolated(unsafe) private static var extraEvents: [[String: Any]]?
    nonisolated(unsafe) private static var nextEventId = 100
    nonisolated(unsafe) private static var dismissedHint = false

    private static var events: [[String: Any]] {
        get {
            if let extraEvents { return extraEvents }
            let today = CalendarDates.today()
            let seed: [[String: Any]] = [
                event(1, "members", "班の打ち合わせ", today, "21:00", "22:30", place: "図書館", memo: "レポートの分担を決める"),
                event(2, "course", "中間テスト", CalendarDates.add(today, days: 2), "10:55", "12:35", course: 102, tag: "midterm"),
                event(3, "personal", "歯医者", CalendarDates.add(today, days: 3), nil, nil),
            ]
            extraEvents = seed
            return seed
        }
        set { extraEvents = newValue }
    }

    private static func event(
        _ id: Int, _ kind: String, _ title: String, _ day: String, _ start: String?, _ end: String?,
        place: String = "", memo: String = "", course: Int? = nil, tag: String? = nil
    ) -> [String: Any] {
        var e: [String: Any] = [
            "id": id, "kind": kind, "title": title, "day": day, "place": place, "memo": memo, "mine": true,
            "start_time": (start as Any?) ?? NSNull(), "end_time": (end as Any?) ?? NSNull(), "members": [Any](),
        ]
        if kind == "members" {
            e["creator_name"] = "テスト 太郎"
            e["members"] = [["id": 2, "display_name": "見本 花子"]]
        }
        if let course {
            e["course_id"] = course
            e["course_name"] = courses.first { $0["id"] as? Int == course }?["name"] ?? "授業"
            e["tag"] = tag ?? "other"
        }
        return e
    }

    static func calendarRespond(method: String, path: String, query: [String: String], sent: [String: Any]) -> Any? {
        switch path {
        case "/api/calendar":
            return days(from: query["start"] ?? CalendarDates.today(), to: query["end"] ?? CalendarDates.today())
        case "/api/portal/class-notices": return classNotices()
        case "/api/timetable/week": return week(quarter: query["quarter"].flatMap(Int.init) ?? 4)
        case "/api/calendar/people":
            return [["id": 2, "display_name": "見本 花子"], ["id": 3, "display_name": "見本 次郎"]]
        case "/api/calendar/exam-hints/dismiss":
            dismissedHint = method == "POST"
            return ["ok": true]
        case "/api/calendar/events" where method == "POST":
            nextEventId += 1
            var e = sent
            e["id"] = nextEventId
            e["mine"] = true
            events.append(e)
            return e
        default: break
        }
        guard path.hasPrefix("/api/calendar/events/") else { return nil }
        let parts = path.split(separator: "/")
        guard let id = parts.count > 3 ? Int(parts[3]) : nil else { return nil }
        if method == "PUT", let i = events.firstIndex(where: { $0["id"] as? Int == id }) {
            var e = sent
            e["id"] = id
            e["mine"] = true
            events[i] = e
            return e
        }
        events.removeAll { $0["id"] as? Int == id }
        return ["ok": true]
    }

    static func syncDays() -> [[String: Any]] {
        let monday = CalendarDates.monday(of: CalendarDates.today())
        return days(from: monday, to: CalendarDates.add(monday, days: 34))
    }

    private static let times = [
        ("9:00", "10:40"), ("10:55", "12:35"), ("13:25", "15:05"), ("15:20", "17:00"), ("17:15", "18:55"), ("19:05", "20:45"),
    ]

    private static func lesson(
        _ courseId: Int, _ period: Int, _ rooms: String, status: String = "normal", changed: Bool = false,
        certain: Bool = true, hint: Bool = false
    ) -> [String: Any] {
        var c: [String: Any] = [
            "course_id": courseId, "name": courses.first { $0["id"] as? Int == courseId }?["name"] ?? "授業",
            "period_no": period, "start": times[period - 1].0, "end": times[period - 1].1, "rooms": rooms,
            "certain": certain, "status": status, "room_changed": changed, "lesson": "⑬",
        ]
        if hint {
            c["exam_hint"] = "第14回 授業内試験"
            c["exam_lesson"] = 14
            c["exam_tag"] = "final"
            c["exam_dismissed"] = dismissedHint
        }
        if status == "cancelled" { c["note"] = "担当教員の出張のため" }
        return c
    }

    private static func days(from start: String, to end: String) -> [[String: Any]] {
        let today = CalendarDates.today()
        let deadlines: [[String: Any]] = assignments().compactMap { a in
            guard let text = a["due_at"] as? String, KadaiDate.parse(text) != nil else { return nil }
            return [
                "id": a["id"]!, "title": a["title"]!, "course_name": a["course_name"]!, "type": a["type"]!,
                "due_at": text, "done": a["done"]!,
            ]
        }
        return CalendarDates.days(from: start, to: end).map { d -> [String: Any] in
            let weekday = CalendarDates.weekday(of: d)
            var classes: [[String: Any]] = []
            switch weekday {
            case 0: classes = [lesson(101, 3, "39号館301", hint: true)]
            case 1: classes = [lesson(102, 1, "5号館201"), lesson(102, 2, "5号館201")]
            case 2: classes = [lesson(103, 2, "7号館402 または 7号館403", certain: false)]
            case 3: classes = [lesson(101, 3, "39号館301", hint: true)]
            default: break
            }
            if d == today {
                classes = [lesson(101, 5, "39号館202", changed: true), lesson(102, 6, "", status: "cancelled")]
            }
            let holiday = d == CalendarDates.add(today, days: 5) ? "元日" : nil
            let isClass = (weekday < 5 || d == today) && holiday == nil
            let status: String = isClass ? "class" : holiday != nil ? "no_class" : "off"
            let quarter: Any = isClass ? 4 : NSNull()
            let notes: [String] = d == CalendarDates.add(today, days: 1) ? ["大掃除"] : []
            let due: [[String: Any]] = deadlines.filter {
                KadaiDate.parse($0["due_at"] as? String ?? "").map { DayAgenda.dayKey($0) } == d
            }
            let items: [[String: Any]] = events.filter { $0["day"] as? String == d }
            let row: [String: Any] = [
                "date": d, "weekday": weekday, "holiday": (holiday as Any?) ?? NSNull(),
                "status": status, "label": (holiday as Any?) ?? NSNull(), "quarter": quarter, "events": notes,
                "classes": isClass ? classes : [[String: Any]](), "deadlines": due, "items": items,
            ]
            return row
        }
    }

    static func classNotices() -> [[String: Any]] {
        let today = CalendarDates.today()
        return [
            notice(1, "cancel", "休講", 102, "測量学(4Q)", today, reason: "担当教員の出張のため"),
            notice(2, "change", "教室変更", 101, "構造力学及び演習Ⅱ(4Q)", today, rooms: "39号館202"),
        ]
    }

    private static func notice(
        _ id: Int, _ kind: String, _ label: String, _ courseId: Int, _ name: String, _ day: String,
        rooms: String = "", reason: String = ""
    ) -> [String: Any] {
        [
            "id": id, "kind": kind, "kind_label": label, "course_id": courseId, "course_name": name,
            "text": "\(name) \(label)", "when": "\(CalendarDates.title(day))", "slot_text": "", "date_from": day,
            "date_to": day, "new_rooms": rooms, "rooms_before": "", "reason": reason, "remark": "", "posted_at": NSNull(),
        ]
    }

    private static func week(quarter: Int) -> [String: Any] {
        func cell(_ id: Int, _ name: String, _ rooms: String, certain: Bool = true, notes: [String] = []) -> [String: Any] {
            [
                "course_id": id, "name": name, "rooms": rooms, "certain": certain, "teachers": "", "year": NSNull(),
                "code": NSNull(), "room_changed": false, "notes": notes,
            ]
        }
        var cells: [[[[String: Any]]]] = Array(repeating: Array(repeating: [], count: 6), count: 5)
        if quarter == 4 {
            cells[0][2] = [cell(101, "構造力学及び演習Ⅱ(4Q)", "39号館301")]
            cells[3][2] = [cell(101, "構造力学及び演習Ⅱ(4Q)", "39号館301")]
            cells[1][0] = [cell(102, "測量学(4Q)", "5号館201", notes: ["1/12(火) 休講"])]
            cells[2][1] = [cell(103, "英語コミュニケーション(4Q)", "7号館402 または 7号館403", certain: false)]
        }
        return [
            "year": 2026, "quarter": quarter, "current_quarter": 4, "weekdays": ["月", "火", "水", "木", "金"],
            "periods": times.enumerated().map { ["no": $0.offset + 1, "start": $0.element.0, "end": $0.element.1] },
            "cells": cells, "unscheduled": [Any](), "missing_count": 0,
        ]
    }
}
