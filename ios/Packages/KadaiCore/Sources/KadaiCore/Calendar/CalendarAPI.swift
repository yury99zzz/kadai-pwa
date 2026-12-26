import Foundation

extension URLSessionKadaiAPI {
    public func fetchCalendar(start: String, end: String) async throws -> [CalendarDay] {
        try await get(
            [CalendarDay].self, "api/calendar",
            query: [URLQueryItem(name: "start", value: start), URLQueryItem(name: "end", value: end)],
            timeout: 30
        )
    }

    public func fetchClassNotices() async throws -> [ClassNotice] {
        try await get([ClassNotice].self, "api/portal/class-notices")
    }

    public func fetchWeekTimetable(quarter: Int?) async throws -> WeekTimetable {
        try await get(
            WeekTimetable.self, "api/timetable/week",
            query: [URLQueryItem(name: "quarter", value: quarter.map(String.init))]
        )
    }

    /// 予定に選べるメンバー（自分以外。表示名だけ）
    public func fetchCalendarPeople() async throws -> [Person] {
        try await get([Person].self, "api/calendar/people")
    }

    public func createEvent(_ body: EventInput) async throws {
        _ = try await call("api/calendar/events", method: "POST", json: try JSONEncoder().encode(body))
    }

    public func updateEvent(id: Int, _ body: EventInput) async throws {
        _ = try await call("api/calendar/events/\(id)", method: "PUT", json: try JSONEncoder().encode(body))
    }

    public func deleteEvent(id: Int) async throws {
        _ = try await call("api/calendar/events/\(id)", method: "DELETE")
    }

    public func leaveEvent(id: Int) async throws {
        _ = try await call("api/calendar/events/\(id)/leave", method: "POST")
    }

    public func dismissExamHint(courseId: Int, lesson: Int) async throws {
        let body = try JSONSerialization.data(withJSONObject: ["course_id": courseId, "lesson": lesson])
        _ = try await call("api/calendar/exam-hints/dismiss", method: "POST", json: body)
    }

    public func restoreExamHint(courseId: Int, lesson: Int) async throws {
        _ = try await call(
            "api/calendar/exam-hints/dismiss", method: "DELETE",
            query: [URLQueryItem(name: "course_id", value: "\(courseId)"), URLQueryItem(name: "lesson", value: "\(lesson)")]
        )
    }
}
