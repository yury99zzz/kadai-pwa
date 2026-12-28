import Foundation
import KadaiCore

/// DemoMode のお知らせとパッチノート。
extension DemoServer {
    static func resetNotices() { visibility = [:] }
    nonisolated(unsafe) private static var visibility: [Int: String] = [:]

    static func noticeRespond(method: String, path: String, sent: [String: Any]) -> Any? {
        if path == "/api/portal/messages" {
            return [
                message(1, "冬季休業中の事務室の窓口について", "教務課", days: -1, attach: true, students: 2400),
                message(2, "後学期の定期試験の受験上の注意", "教務課", days: -4, attach: false, students: 2400),
                message(3, "学生呼出（見本）", "学生課", days: -6, attach: false, students: 1),
            ]
        }
        if path == "/api/patch-notes" {
            return [
                [
                    "id": "demo-2", "date": "2026-12-25", "title": "授業のタブで、教科書を上に出すようにしました",
                    "summary": "授業のタブの並びを、教科書、授業資料の順に入れ替えました。",
                    "items": ["授業のタブで、教科書が授業資料の上に出ます"],
                ],
                [
                    "id": "demo-1", "date": "2026-12-20", "title": "カレンダーに予定を足せるようになりました",
                    "summary": "自分だけ・メンバーと・授業の予定を作れます。", "items": ["右上の＋から追加します"],
                ],
            ] as [[String: Any]]
        }
        let parts = path.split(separator: "/").map(String.init)
        if path.hasPrefix("/api/portal/messages/"), parts.count >= 4, let id = Int(parts[3]) {
            if parts.count == 6 { return Data("添付ファイルの見本です。".utf8) }
            return [
                "id": id, "body": "冬季休業中の窓口は次のとおりです。\n詳しくは https://example.com/info を確認してください。",
                "urls": [String](), "posted_to": NSNull(), "detail_ok": true,
                "attachments": id == 1
                    ? [["index": 0, "name": "窓口の案内.txt", "filename": "窓口の案内.txt", "size": 1200, "available": true] as [String: Any]]
                    : [[String: Any]](),
            ] as [String: Any]
        }
        if path.hasPrefix("/api/admin/portal/messages/"), parts.count >= 5, let id = Int(parts[4]) {
            visibility[id] = sent["visibility"] as? String
            return ["ok": true]
        }
        return nil
    }

    private static func message(_ id: Int, _ title: String, _ sender: String, days: Int, attach: Bool, students: Int) -> [String: Any] {
        let v = visibility[id] ?? "auto"
        return [
            "id": id, "title": title, "sender": sender, "received_at": DemoServer.iso(days: days, 9, 0),
            "has_attachments": attach, "visible": v == "show" || (v == "auto" && students >= 300), "visibility": v,
            "recipients_students": students, "detail_ok": true,
        ]
    }
}
