import Foundation

/// DemoMode の管理画面の見本。名前や番号はすべて架空。
extension DemoServer {
    static func adminRespond(method: String, path: String) -> Any? {
        let iso = ISO8601DateFormatter()
        func later(_ hours: Double) -> String { iso.string(from: Date().addingTimeInterval(hours * 3600)) }
        let null = NSNull()
        let parts = path.split(separator: "/")
        let userID = parts.count > 3 ? Int(parts[3]) ?? 2 : 2
        func profile(_ id: Int) -> [String: Any] {
            ["user_id": id, "display_name": id == 1 ? "テスト 太郎" : "見本 花子",
             "student_id": "DEMO-0\(id)", "login_id": "demo\(id)", "email": "demo\(id)@example.invalid"]
        }
        if path == "/api/admin/canvas-profiles" { return [profile(1), profile(2)] }
        if path.hasSuffix("/canvas-profile") { return profile(userID) }
        if path == "/api/admin/view-logs" {
            return [["id": 1, "target_name": "見本 花子", "kind": "profile", "created_at": later(-1)] as [String: Any]]
        }
        if path.hasSuffix("/device-code") { return ["code": "DEMO-2468", "expires_at": later(24)] }
        if path == "/api/admin/timetable/sync" { return ["status": "unchanged", "message": "見本です"] }
        if path == "/api/admin/portal/sync" { return ["ok": true] }
        if path.hasPrefix("/api/admin/users/"), path.hasSuffix("/courses") {
            return user(userID, "見本 花子", false, 1, "ok")
        }
        if path.hasPrefix("/api/admin/courses/") { return course(userID, "測量学", nil, true) }
        if path == "/api/admin/academic-days", method == "POST" {
            return ["id": 3, "start_date": "2027-01-20", "end_date": "2027-01-20",
                    "kind": "no_class", "title": "休講の見本", "as_weekday": null] as [String: Any]
        }
        if method == "DELETE", path.hasPrefix("/api/admin/") { return ["ok": true] }
        if path.hasSuffix("/api/admin/status") {
            return [
                "last_sync_at": later(0), "last_sync_age_sec": 12, "last_error": null, "last_error_at": null, "fail_count": 0,
                "interval_sec": 60, "token_invalid": false, "user_count": 3, "push_count": 4, "course_count": 4,
                "assignment_count": 42, "canvas_linked_count": 2, "canvas_invalid_count": 1,
                "admin_token_expires_at": later(24 * 20), "admin_token_last_extended_at": later(-24 * 3),
                "token_auto_extend_enabled": true, "admin_token_extend_state": null,
            ] as [String: Any]
        }
        if path.hasSuffix("/api/admin/portal/status") {
            return [
                "enabled": true, "running": false, "sync_times": ["07:00", "17:00"], "last_ok_at": later(-3),
                "last_check_at": later(-3), "last_error": null, "last_error_at": null, "auth_invalid": false,
                "next_retry_at": null, "summary": ["notices_new": 0, "messages_new": 1, "requests": 6],
                "notices_active": 2, "messages_total": 8, "messages_visible": 5,
            ] as [String: Any]
        }
        if path.hasSuffix("/api/admin/timetable") {
            return [
                "enabled": true, "year": 2026, "last_ok_at": later(-20), "last_check_at": later(-20), "last_error": null,
                "last_error_at": null, "fail_count": 0, "auth_invalid": false, "row_count": 1900, "active_row_count": 1874,
                "last_summary": ["total": 1874, "changed": 3, "added": 0, "removed": 1], "pending_change_count": 0,
            ] as [String: Any]
        }
        if path.hasSuffix("/api/admin/courses") {
            return [course(101, "構造力学及び演習Ⅱ(4Q)", "構造力学Ⅱ", true), course(102, "測量学(4Q)", nil, true),
                    course(103, "英語コミュニケーション(4Q)", nil, true), course(90, "材料力学(2Q)", nil, false)]
        }
        if path.hasSuffix("/api/admin/users") {
            return [user(1, "テスト 太郎", true, 2, "ok"), user(2, "見本 花子", false, 1, "ok"), user(3, "例 次郎", false, 0, "invalid")]
        }
        if path.hasSuffix("/api/admin/canvas-blocks") { return [Int]() }
        if path.hasSuffix("/api/admin/quarters") {
            let periods = [(1, "04-06", "06-06"), (2, "06-08", "07-25"), (3, "09-21", "11-14"), (4, "11-16", "01-23")].map {
                ["year": 2026, "quarter": $0.0, "start_date": "2026-\($0.1)", "end_date": ($0.0 == 4 ? "2027-" : "2026-") + $0.2] as [String: Any]
            }
            return [
                "periods": periods, "next_year_entered": false,
                "current": ["year": 2026, "quarter": 4, "start_date": "2026-11-16", "end_date": "2027-01-23", "estimated": false],
            ] as [String: Any]
        }
        if path.hasSuffix("/api/admin/academic-days") && method == "GET" {
            return [
                ["id": 1, "start_date": "2026-12-28", "end_date": "2027-01-04", "kind": "no_class", "title": "冬季休業", "as_weekday": null],
                ["id": 2, "start_date": "2027-01-11", "end_date": "2027-01-11", "kind": "class", "title": "成人の日（授業あり）", "as_weekday": null],
            ] as [[String: Any]]
        }
        return nil
    }

    private static func course(_ id: Int, _ name: String, _ display: String?, _ current: Bool) -> [String: Any] {
        ["id": id, "name": name, "course_code": "DEMO\(id)", "display_name": display.map { $0 as Any } ?? NSNull(), "is_hidden": false,
         "is_default": current, "is_active": true, "selected_count": 3, "term_label": current ? "2026年度 4Q" : "2026年度 2Q",
         "is_current": current, "is_past": !current]
    }

    private static func user(_ id: Int, _ name: String, _ admin: Bool, _ push: Int, _ canvas: String) -> [String: Any] {
        let iso = ISO8601DateFormatter()
        let now = iso.string(from: Date())
        return ["id": id, "display_name": name, "is_admin": admin, "created_at": "2026-09-21T03:00:00Z", "last_seen_at": now,
                "push_count": push, "last_push_at": push > 0 ? now as Any : NSNull(), "course_ids": [101, 102, 103],
                "canvas_linked": true, "canvas_status": canvas,
                "canvas_expires_at": iso.string(from: Date().addingTimeInterval(20 * 86_400)),
                "canvas_auto_extend": true, "canvas_last_extended_at": NSNull(), "canvas_extend_state": NSNull()]
    }
}
