import Foundation
import KadaiCore
import UIKit

/// ログイン画面から起動する端末内のお試し。起動引数は開発時のみ使う。
enum DemoMode {
    #if DEBUG
    static var isOn: Bool { UserDefaults.standard.bool(forKey: "kadai-demo") }

    /// 起動した直後に開く画面（kadai:// の形）
    static var startLink: DeepLink? {
        guard isOn, let text = UserDefaults.standard.string(forKey: "kadai-link") else { return nil }
        return URL(string: text).flatMap(DeepLink.parse)
    }

    #else
    static let isOn = false
    #endif

    static func start() -> SessionStore {
        DemoServer.reset()
        // 本物のログイン情報と混ざらないよう、別の入れ物を使う
        let store = SessionStore(storage: SharedStorage(service: "com.yury99zzz.kadai.demo", useKeychain: false))
        try? store.save(token: "demo", serverURL: URL(string: "https://\(DemoServer.host)")!)
        return store
    }
}

final class DemoServer: URLProtocol {
    static let host = "demo.invalid"

    private static let lock = NSLock()
    nonisolated(unsafe) private static var scheduledIDs = Set<String>()
    nonisolated(unsafe) static var statuses: [String: String] = [:]
    nonisolated(unsafe) private static var me = initialMe
    nonisolated(unsafe) private static let initialMe: [String: Any] = [
        "id": 1, "display_name": "テスト 太郎", "is_admin": true,
        "notify_24h": true, "notify_3h": true, "notify_1h": false, "notify_new": true, "notify_feedback": true,
        "notify_patch": true, "notify_calendar": true, "quiet_start": 0, "quiet_end": 7,
        "quiz_auto_submit": false, "quiz_auto_available": true,
        "quiz_share_answers": false, "quiz_share_available": true,
        "quiz_data_consent": false, "quiz_consent_available": true, "quiz_consent_required": true,
        "course_count": 4, "push_count": 0,
    ]

    static func reset() {
        lock.lock()
        defer { lock.unlock() }
        me = initialMe
        statuses = [:]
        scheduledIDs.removeAll()
        resetQuiz()
        resetCalendar()
        resetNotices()
        resetSettings()
    }

    // デモ専用のセッションでは、未知の宛先も通常の通信処理に渡さない。
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        guard request.url?.host == Self.host else {
            client?.urlProtocol(self, didFailWithError: URLError(.unsupportedURL))
            return
        }
        let path = request.url?.path ?? ""
        if path.hasPrefix("/api/backups/") || path.hasSuffix("textbooks/file") || (path.hasPrefix("/api/materials/") && path != "/api/materials/latest") { return sendPDF(path.hasSuffix("textbooks/file") ? Self.textbookPDF : Self.lessonPDF) }
        let method = request.httpMethod ?? "GET"
        Self.lock.lock()
        let items = URLComponents(url: request.url!, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let query = Dictionary(items.map { ($0.name, $0.value ?? "") }, uniquingKeysWith: { a, _ in a })
        let body = Self.respond(method: method, path: path, query: query, sent: sentJSON())
        Self.lock.unlock()
        let data = (body as? Data)
            ?? body.flatMap { try? JSONSerialization.data(withJSONObject: $0, options: .fragmentsAllowed) }
        let response = HTTPURLResponse(
            url: request.url!, statusCode: data == nil ? 404 : 200, httpVersion: "HTTP/1.1",
            headerFields: ["Content-Type": path == "/api/textbooks/cover" ? "image/png" : "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data ?? Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    // 表紙と提出練習用の画像を端末で描く。
    static let sampleImage: Data = {
        let bounds = CGRect(x: 0, y: 0, width: 420, height: 595)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        return UIGraphicsImageRenderer(bounds: bounds, format: format).pngData { context in
            UIColor(red: 0.05, green: 0.18, blue: 0.30, alpha: 1).setFill()
            context.fill(bounds)
            ("橋のある町" as NSString).draw(at: CGPoint(x: 36, y: 56),
                withAttributes: [.font: UIFont.boldSystemFont(ofSize: 51), .foregroundColor: UIColor.white])
            ("観察と測量　練習帳　／　見本" as NSString).draw(at: CGPoint(x: 40, y: 148),
                withAttributes: [.font: UIFont.systemFont(ofSize: 19), .foregroundColor: UIColor.white])
            UIColor.systemTeal.setStroke()
            for i in 0..<3 {
                let arc = UIBezierPath(arcCenter: CGPoint(x: CGFloat(70 + i * 140), y: 424), radius: 70,
                                       startAngle: .pi, endAngle: 2 * .pi, clockwise: true)
                arc.lineWidth = 10
                arc.stroke()
            }
        }
    }()

    static let textbookPDF: Data = {
        let bounds = CGRect(x: 0, y: 0, width: 420, height: 595)
        return UIGraphicsPDFRenderer(bounds: bounds).pdfData { context in
            for n in 1...40 {
                context.beginPage()
                UIColor.white.setFill()
                context.fill(bounds)
                ("橋のある町　練習帳  \(n) ページ" as NSString).draw(at: CGPoint(x: 40, y: 60), withAttributes: [.font: UIFont.systemFont(ofSize: 24), .foregroundColor: UIColor.black])
                ("川沿いに三つの橋があります。\n東から順に青橋、白橋、緑橋と呼びます。\n\n問　町の橋は何本ですか？" as NSString)
                    .draw(in: CGRect(x: 40, y: 134, width: 350, height: 300), withAttributes: [.font: UIFont.systemFont(ofSize: 16), .foregroundColor: UIColor.black])
            }
        }
    }()

    static let lessonPDF: Data = {
        let bounds = CGRect(x: 0, y: 0, width: 600, height: 390)
        return UIGraphicsPDFRenderer(bounds: bounds).pdfData { context in
            for title in ["観測地点を決める", "標高差を記録する", "往復の誤差を比べる"] {
                context.beginPage()
                UIColor.white.setFill()
                context.fill(bounds)
                ("測量実習　／　講義資料" as NSString).draw(at: CGPoint(x: 50, y: 48),
                    withAttributes: [.font: UIFont.systemFont(ofSize: 20), .foregroundColor: UIColor.darkGray])
                (title as NSString).draw(at: CGPoint(x: 50, y: 138),
                    withAttributes: [.font: UIFont.boldSystemFont(ofSize: 38), .foregroundColor: UIColor.black])
                UIColor.systemTeal.setFill()
                context.fill(CGRect(x: 50, y: 214, width: 500, height: 6))
            }
        }
    }()

    private func sendPDF(_ pdf: Data) {
        var body = pdf
        var status = 200
        var headers = ["Content-Type": "application/pdf", "Accept-Ranges": "bytes"]
        if let range = request.value(forHTTPHeaderField: "Range")?.dropFirst("bytes=".count).split(separator: "-"),
           range.count == 2, let first = Int(range[0]), let last = Int(range[1]), first >= 0, first <= last, first < pdf.count {
            body = pdf.subdata(in: first..<(min(pdf.count - 1, last) + 1))
            status = 206
            headers["Content-Range"] = "bytes \(first)-\(first + body.count - 1)/\(pdf.count)"
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    private func sentJSON() -> [String: Any] {
        var data = request.httpBody ?? Data()
        if let stream = request.httpBodyStream {
            stream.open()
            defer { stream.close() }
            var buffer = [UInt8](repeating: 0, count: 4096)
            while true {
                let n = stream.read(&buffer, maxLength: buffer.count)
                if n <= 0 { break }
                data.append(buffer, count: n)
            }
        }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    }

    // MARK: - 返事

    private static func respond(method: String, path: String, query: [String: String], sent: [String: Any]) -> Any? {
        if let body = calendarRespond(method: method, path: path, query: query, sent: sent) { return body }
        if let body = noticeRespond(method: method, path: path, sent: sent) { return body }
        if let body = settingsRespond(method: method, path: path, sent: sent) { return body }
        if let body = quizRespond(method: method, path: path) { return body }
        if let body = widgetRespond(path: path) { return body }
        if let body = adminRespond(method: method, path: path) { return body }
        switch path {
        case "/api/ios/sync": return sync()
        case "/api/me":
            if method == "PATCH" {
                if sent["quiz_auto_submit"] as? Bool == true { simulateAutoSubmit() }
                me.merge(sent) { _, new in new }
                if let choice = sent["quiz_data_consent"] as? Bool {
                    me["quiz_consent_required"] = false
                    me["quiz_share_answers"] = choice
                }
            }
            return me
        case "/api/ios/devices/me":
            return [
                "registered": true, "device_name": "iPhone", "notif_mode": sent["notif_mode"] ?? "hybrid",
                "mute_web_push": false, "apns_active": true,
            ] as [String: Any]
        case "/api/me/canvas/refresh": return ["refreshed": false]
        case "/api/ios/syllabus-bundle": return ["etag": "demo", "count": courses.count, "items": courses.map(syllabus)] as [String: Any]
        case "/api/courses": return courses
        case "/api/textbooks/answers":
            return Dictionary(uniqueKeysWithValues: (1...40).map { (String($0), ["練習問題": ["架空の町の橋は何本ですか？", "答え　3本"]]) })
        case "/api/textbooks/cover": return sampleImage
        case "/api/textbooks":
            return [["name": "橋のある町（見本）.pdf", "size": textbookPDF.count,
                     "cover_id": String(repeating: "a", count: 64)] as [String: Any]]
        case "/api/materials/latest":
            return [["course_id": 101, "id": 1, "name": "第13回 講義資料.pdf", "backed_up_at": iso(days: -2, 10, 0)] as [String: Any]]
        default: break
        }
        if path.hasPrefix("/api/syllabus/"), let course = courses.first(where: { path.hasSuffix("/D\($0["id"]!)") }) {
            return syllabus(course)
        }
        if path.hasSuffix("/room") { return ["ok": true] }
        if path.hasPrefix("/api/courses/"), path.hasSuffix("/materials") {
            return [
                "available": true, "reason": NSNull(), "unblocked": [Any](), "backups": [Any](),
                "groups": [["name": "講義資料", "files": [
                    file(11, "第13回 講義資料.pdf", days: -2, locked: false),
                    file(12, "第14回 講義資料.pdf", days: 5, locked: true),
                ]] as [String: Any]],
            ] as [String: Any]
        }
        if path.hasPrefix("/api/assignments/") {
            let id = path.split(separator: "/").map(String.init)[2]
            if path.hasSuffix("/schedule-submit") {
                if method == "POST" { scheduledIDs.insert(id) }
                if method == "DELETE" { scheduledIDs.remove(id) }
                if scheduledIDs.contains(id) {
                    return ["status": "pending", "submit_at": iso(days: 1, 9, 0), "attempts": 0,
                            "file_names": ["測量.pdf"]] as [String: Any]
                }
                return ["status": "none", "attempts": 0, "file_names": [String]()] as [String: Any]
            }
            if path.hasSuffix("/my-submission") {
                if ["assignment:1", "assignment:5", "assignment:15"].contains(id), statuses[id] != "done" {
                    return ["available": true, "files": [Any](), "comments": [Any]()] as [String: Any]
                }
                return [
                    "available": true, "submitted_at": iso(days: -1, 18, 20), "attempt": 1,
                    "files": [["name": "見本_課題.pdf", "size": 240_000] as [String: Any]],
                    "grade": NSNull(), "score": 9, "comments": [[
                        "author": "担当の先生", "comment": "よくできています。", "created_at": iso(days: 0, 9, 0),
                    ]],
                ] as [String: Any]
            }
            // 「測量学・野帳の提出」は、ファイルを受け付ける課題の見本
            if method == "GET", path.hasSuffix("/\(id)") { return ["accepts_upload": id == "assignment:5" || id == "assignment:15"] }
            if method == "POST", path.hasSuffix("/submit") {
                statuses[id] = "done"
                return ["submitted_files": 1, "submitted_at": KadaiDate.format(Date())] as [String: Any]
            }
            if path.hasSuffix("/done") { statuses[id] = method == "PUT" ? "done" : "pending" }
            else if path.hasSuffix("/mute") { statuses[id] = method == "PUT" ? "muted" : "pending" }
            else { return nil }
            return ["ok": true]
        }
        return nil
    }

    private static func syllabus(_ course: [String: Any]) -> [String: Any] {
        [
            "year": 2026, "code": "D\(course["id"]!)", "name": course["name"]!, "name_en": "",
            "teachers": "見本 一郎", "dept": "工学科", "grade": "2", "credits": "2",
            "term_text": "後期", "slots_text": "月3", "quarters": "4", "purpose": "身近な橋を題材に学びます。",
            "goals": "観察結果を説明できる", "grading": "演習とレポート", "notes": "見本",
            "position": "", "contact": "", "plan_json": "[]", "textbooks_json": "[]",
            "plan": [["no": "1", "teacher": "見本 一郎", "body": "橋の観察"]], "extra": [String: String](),
            "textbooks": [Any](), "references": [Any](), "classrooms": [Any](),
        ]
    }

    private static func file(_ id: Int, _ name: String, days: Int, locked: Bool) -> [String: Any] {
        [
            "id": id, "name": name, "size": lessonPDF.count, "content_type": "application/pdf",
            "updated_at": iso(days: days, 10, 0), "locked": locked, "backup_id": NSNull(),
        ]
    }

    private static func sync() -> [String: Any] {
        [
            "server_now": KadaiDate.format(Date()), "me": me, "canvas_linked": canvasLinked, "canvas_status": canvasLinked ? "ok" : "invalid",
            "pending_state_hash": "demo", "courses": courses, "assignments": assignments(),
            "timetable": [String: Any](), "calendar_days": syncDays(), "class_notices": classNotices(),
            "portal_messages": noticeRespond(method: "GET", path: "/api/portal/messages", sent: [:]) ?? [Any](),
            "patch_notes": noticeRespond(method: "GET", path: "/api/patch-notes", sent: [:]) ?? [Any](), "syllabus_etag": "demo",
        ]
    }

    static let courses: [[String: Any]] = [
        course(101, "構造力学及び演習Ⅱ(4Q)", slots: [("月3", "39号館301"), ("木3", "39号館301")]),
        course(102, "測量学(4Q)", slots: [("火1", "5号館201")]),
        course(103, "英語コミュニケーション(4Q)", slots: [("水2", "7号館402 または 7号館403")], certain: false),
        course(104, "基礎物理学(3Q)", slots: [("金2", "2号館101")], past: true),
    ]

    private static func course(
        _ id: Int, _ name: String, slots: [(String, String)], certain: Bool = true, past: Bool = false
    ) -> [String: Any] {
        [
            "id": id, "name": name, "selected": true, "term_label": past ? "2026年度 3Q" : "2026年度 4Q",
            "is_current": !past, "is_past": past,
            "timetable": slots.map {
                ["slot": $0.0, "rooms": $0.1, "certain": certain, "options": certain ? [] : $0.1.components(separatedBy: " または ")] as [String: Any]
            },
            "syllabus_year": 2026, "syllabus_code": "D\(id)",
        ]
    }

    static func assignments() -> [[String: Any]] {
        [
            // 「24 時間以内」（赤）が、何時に起動しても必ず 1 件出るようにする
            task(1, 101, "構造力学及び演習Ⅱ(4Q)", "第13回 授業内演習", due: KadaiDate.format(Date().addingTimeInterval(3 * 3600 + 1200))),
            task(2, 102, "測量学(4Q)", "第6回 小テスト", due: iso(days: 1, 23, 59), quiz: "classic"),
            task(10, 102, "測量学(4Q)", "仮の小テスト・公開前", due: iso(days: 3, 18, 0), quiz: "new",
                 unlock: iso(days: 1, 9, 0)),
            task(11, 102, "測量学(4Q)", "仮の小テスト・前提条件でロック", due: iso(days: 3, 18, 0), quiz: "new"),
            task(12, 102, "測量学(4Q)", "仮の小テスト・公開中", due: iso(days: 3, 18, 0), quiz: "classic"),
            task(14, 102, "測量学(4Q)", "橋の測量（自動提出の見本）", due: iso(days: 2, 19, 0), quiz: "new"),
            task(13, 102, "測量学(4Q)", "仮の小テスト・点数固定", due: iso(days: 3, 18, 0), quiz: "new"),
            task(3, 103, "英語コミュニケーション(4Q)", "Unit 9 のふりかえり（授業のあとにフォームから出す）", due: iso(days: 2, 18, 0),
                 forms: ["https://demo.invalid/form"]),
            task(4, 101, "構造力学及び演習Ⅱ(4Q)", "レポート：トラスの部材力", due: iso(days: 6, 17, 0), mismatch: true),
            task(15, 102, "測量学(4Q)", "観測記録（予約提出の見本）", due: iso(days: 4, 17, 0), unlock: iso(days: 1, 9, 0)),
            task(5, 102, "測量学(4Q)", "野帳の提出", due: nil),
            task(6, 103, "英語コミュニケーション(4Q)", "Unit 8 単語テスト", due: iso(days: -3, 23, 59)),
            task(7, 104, "基礎物理学(3Q)", "第7回 演習", due: iso(days: -40, 23, 59), past: true),
            task(8, 101, "構造力学及び演習Ⅱ(4Q)", "第12回 授業内演習", due: iso(days: -4, 23, 59), status: "done"),
            task(9, 102, "測量学(4Q)", "アンケート（任意）", due: iso(days: 4, 12, 0), status: "muted"),
        ]
    }

    private static func task(
        _ n: Int, _ courseId: Int, _ course: String, _ title: String, due: String?, quiz: String? = nil,
        unlock: String? = nil, forms: [String] = [], mismatch: Bool = false, past: Bool = false, status: String = "pending"
    ) -> [String: Any] {
        let id = "assignment:\(n)"
        let now = statuses[id] ?? status
        return [
            "id": id, "course_id": courseId, "course_name": course, "type": quiz == nil ? "assignment" : "quiz",
            "title": title, "due_at": (due as Any?) ?? NSNull(), "unlock_at": (unlock as Any?) ?? NSNull(), "html_url": "https://\(host)/a/\(n)",
            "form_urls": forms, "done": now == "done", "done_by_canvas": now == "done" && (status == "done" || n == 14),
            "canvas_unsubmitted": mismatch, "muted": now == "muted", "is_past": past, "quiz_kind": (quiz as Any?) ?? NSNull(),
            "status": now, "scheduled_status": scheduledIDs.contains(id) ? "pending" as Any : NSNull(),
            "description": "<p>教科書の<b>例題 5.2</b> を参考に、問題 1〜3 を解いて提出してください。</p><ul><li>途中の式も書く</li><li>PDF 1つにまとめる</li></ul>",
        ]
    }

    /// 今日から days 日後の、日本時間の h:m
    static func iso(days: Int, _ h: Int, _ m: Int) -> String {
        let cal = KadaiDate.jst
        let day = cal.date(byAdding: .day, value: days, to: cal.startOfDay(for: Date()))!
        return KadaiDate.format(cal.date(bySettingHour: h, minute: m, second: 0, of: day)!)
    }
}
