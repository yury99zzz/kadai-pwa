#if DEBUG
import Foundation
import KadaiCore
import UIKit

/// 画面の確認用のダミーデータ。DEBUG ビルドで、起動の引数に `-kadai-demo 1` を付けた時だけ動く。
/// サーバーの代わりをこのファイルの中だけで行い、本番のサーバーにもログイン情報にも触れない。
///
///     xcrun simctl launch booted jp.ac.nu.cit.kadai.app -kadai-demo 1 -kadai-link kadai://menu
enum DemoMode {
    static var isOn: Bool { UserDefaults.standard.bool(forKey: "kadai-demo") }

    /// 起動した直後に開く画面（kadai:// の形）
    static var startLink: DeepLink? {
        guard isOn, let text = UserDefaults.standard.string(forKey: "kadai-link") else { return nil }
        return URL(string: text).flatMap(DeepLink.parse)
    }

    static func start() -> SessionStore {
        URLProtocol.registerClass(DemoServer.self)
        // 本物のログイン情報と混ざらないよう、別の入れ物を使う
        let store = SessionStore(storage: SharedStorage(service: "jp.ac.nu.cit.kadai.demo", useKeychain: false))
        try? store.save(token: "demo", serverURL: URL(string: "https://\(DemoServer.host)")!)
        return store
    }
}

final class DemoServer: URLProtocol {
    static let host = "demo.invalid"

    private static let lock = NSLock()
    nonisolated(unsafe) static var statuses: [String: String] = [:]
    nonisolated(unsafe) private static var me: [String: Any] = [
        "id": 1, "display_name": "テスト 太郎", "is_admin": true,
        "notify_24h": true, "notify_3h": true, "notify_1h": false, "notify_new": true, "notify_feedback": true,
        "notify_patch": true, "notify_calendar": true, "quiet_start": 0, "quiet_end": 7,
        "quiz_auto_submit": false, "quiz_auto_available": true,
        "quiz_share_answers": false, "quiz_share_available": true,
        "quiz_data_consent": false, "quiz_consent_available": true, "quiz_consent_required": false,
        "course_count": 4, "push_count": 0,
    ]

    override class func canInit(with request: URLRequest) -> Bool { request.url?.host == host }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let path = request.url?.path ?? ""
        if path.hasSuffix("textbooks/file") { return sendTextbook() }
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
            headerFields: ["Content-Type": "application/json"]
        )!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: data ?? Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    static let textbookPDF: Data = {
        let bounds = CGRect(x: 0, y: 0, width: 420, height: 595)
        return UIGraphicsPDFRenderer(bounds: bounds).pdfData { context in
            for n in 1...40 {
                context.beginPage()
                UIColor.white.setFill()
                context.fill(bounds)
                ("見本の教科書  \(n) ページ" as NSString).draw(at: CGPoint(x: 40, y: 60), withAttributes: [.font: UIFont.systemFont(ofSize: 24), .foregroundColor: UIColor.black])
            }
        }
    }()

    private func sendTextbook() {
        let pdf = Self.textbookPDF
        var body = pdf
        var status = 200
        if let range = request.value(forHTTPHeaderField: "Range")?.dropFirst("bytes=".count).split(separator: "-"),
           range.count == 2, let first = Int(range[0]), let last = Int(range[1]), first < pdf.count {
            body = pdf.subdata(in: first..<min(pdf.count, last + 1))
            status = 206
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "application/pdf"])!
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
            if method == "PATCH" { me.merge(sent) { _, new in new } }
            return me
        case "/api/ios/devices/me":
            return [
                "registered": true, "device_name": "iPhone", "notif_mode": sent["notif_mode"] ?? "hybrid",
                "bark_enabled": false, "has_bark_keys": false, "mute_web_push": false,
                "bark_server_url": "https://\(host)/bark",
            ] as [String: Any]
        case "/api/me/canvas/refresh": return ["refreshed": false]
        case "/api/ios/syllabus-bundle": return ["etag": "demo", "count": 0, "items": [Any]()] as [String: Any]
        case "/api/courses": return courses
        case "/api/textbooks": return [["name": "英語の教科書（見本）.pdf", "size": textbookPDF.count] as [String: Any]]
        case "/api/materials/latest":
            return [["course_id": 101, "id": 1, "name": "第13回 講義資料.pdf", "backed_up_at": iso(days: -2, 10, 0)] as [String: Any]]
        default: break
        }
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
            if path.hasSuffix("/my-submission") {
                return [
                    "available": true, "submitted_at": iso(days: -1, 18, 20), "attempt": 1,
                    "files": [["name": "見本_課題.pdf", "size": 240_000] as [String: Any]],
                    "grade": NSNull(), "score": 9, "comments": [[
                        "author": "担当の先生", "comment": "よくできています。", "created_at": iso(days: 0, 9, 0),
                    ]],
                ] as [String: Any]
            }
            // 「測量学・野帳の提出」は、ファイルを受け付ける課題の見本
            if method == "GET", path.hasSuffix("/\(id)") { return ["accepts_upload": id == "assignment:5"] }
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

    private static func file(_ id: Int, _ name: String, days: Int, locked: Bool) -> [String: Any] {
        [
            "id": id, "name": name, "size": 1_830_000, "content_type": "application/pdf",
            "updated_at": iso(days: days, 10, 0), "locked": locked, "backup_id": NSNull(),
        ]
    }

    private static func sync() -> [String: Any] {
        [
            "server_now": KadaiDate.format(Date()), "me": me, "canvas_linked": true, "canvas_status": "ok",
            "pending_state_hash": "demo", "courses": courses, "assignments": assignments(),
            "timetable": [String: Any](), "calendar_days": syncDays(), "class_notices": classNotices(),
            "portal_messages": noticeRespond(method: "GET", path: "/api/portal/messages", sent: [:]) ?? [Any](),
            "patch_notes": [Any](), "syllabus_etag": "demo",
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
            "syllabus_year": NSNull(), "syllabus_code": NSNull(),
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
            task(13, 102, "測量学(4Q)", "仮の小テスト・点数固定", due: iso(days: 3, 18, 0), quiz: "new"),
            task(3, 103, "英語コミュニケーション(4Q)", "Unit 9 のふりかえり（授業のあとにフォームから出す）", due: iso(days: 2, 18, 0),
                 forms: ["https://forms.office.com/r/demo"]),
            task(4, 101, "構造力学及び演習Ⅱ(4Q)", "レポート：トラスの部材力", due: iso(days: 6, 17, 0), mismatch: true),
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
            "form_urls": forms, "done": now == "done", "done_by_canvas": now == "done" && status == "done",
            "canvas_unsubmitted": mismatch, "muted": now == "muted", "is_past": past, "quiz_kind": (quiz as Any?) ?? NSNull(),
            "status": now, "scheduled_status": NSNull(),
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
#endif
