import Foundation
import KadaiCore

/// DemoMode の設定の画面（Canvas連携・端末）。
extension DemoServer {
    static func resetSettings() { canvasLinked = true; autoExtend = true }
    nonisolated(unsafe) static var canvasLinked = true
    nonisolated(unsafe) private static var autoExtend = true

    static func settingsRespond(method: String, path: String, sent: [String: Any]) -> Any? {
        switch path {
        case "/api/me/canvas":
            if method == "PUT" { canvasLinked = true }
            if method == "DELETE" { canvasLinked = false }
            if method == "PATCH" { autoExtend = sent["auto_extend"] as? Bool ?? autoExtend }
            return [
                "available": true, "linked": canvasLinked, "status": canvasLinked ? "ok" : NSNull() as Any,
                "initial_synced": canvasLinked, "last_sync_at": DemoServer.iso(days: 0, 7, 0),
                "expires_at": DemoServer.iso(days: 24, 9, 0), "auto_extend": autoExtend,
                "last_extended_at": DemoServer.iso(days: -6, 3, 0), "extend_state": NSNull(), "admin_token": false,
                "token_page_url": "https://\(host)/profile/settings",
            ] as [String: Any]
        case "/api/me/sessions":
            return [
                ["id": 1, "device": "iPhone のアプリ", "created_at": DemoServer.iso(days: -20, 9, 0),
                 "last_seen_at": DemoServer.iso(days: 0, 8, 0), "is_current": true],
                ["id": 2, "device": "Windows（Chrome）", "created_at": DemoServer.iso(days: -90, 9, 0),
                 "last_seen_at": DemoServer.iso(days: -12, 22, 0), "is_current": false],
            ]
        case "/api/device-codes":
            return ["code": "DEMO-2468", "expires_at": DemoServer.iso(days: 0, 23, 59)]
        default:
            return path.hasPrefix("/api/me/sessions/") ? ["ok": true] : nil
        }
    }
}
