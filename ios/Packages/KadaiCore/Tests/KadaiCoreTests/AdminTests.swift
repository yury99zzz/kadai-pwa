import XCTest
@testable import KadaiCore

final class AdminTests: XCTestCase {
    func testDecodesStatusAndSummaries() throws {
        let status = try KadaiJSON.decoder.decode(AdminStatus.self, from: Data("""
        {"last_sync_at":"2026-12-27T00:00:00Z","last_sync_age_sec":5,"last_error":null,"last_error_at":null,"fail_count":0,
         "interval_sec":60,"token_invalid":false,"user_count":3,"push_count":2,"course_count":4,"assignment_count":10,
         "canvas_linked_count":2,"canvas_invalid_count":1,"admin_token_expires_at":null,"admin_token_last_extended_at":null,
         "token_auto_extend_enabled":true,"admin_token_extend_state":"denied"}
        """.utf8))
        XCTAssertEqual(status.lastSyncAgeSec, 5)
        XCTAssertTrue(status.extendSummary.isError)

        let sync = try KadaiJSON.decoder.decode(AdminTimetableSync.self, from: Data("""
        {"status":"ok","message":"","summary":{"total":10,"changed":1,"added":2,"removed":0}}
        """.utf8))
        XCTAssertEqual(sync.text, "取得しました（10行 / 変更1・追加2・削除0）")

        let portal = try KadaiJSON.decoder.decode(AdminPortal.self, from: Data("""
        {"enabled":true,"running":false,"sync_times":["07:00"],"last_ok_at":null,"last_check_at":null,"last_error":null,
         "last_error_at":null,"auth_invalid":false,"next_retry_at":null,"summary":{"notices_new":1},
         "notices_active":1,"messages_total":2,"messages_visible":1}
        """.utf8))
        XCTAssertEqual(portal.summary?["notices_new"]?.intValue, 1)
    }

    func testBlockedIDs() throws {
        XCTAssertEqual(try JSONDecoder().decode([Int].self, from: Data("[123,456]".utf8)), [123, 456])
    }

    func testDecodesHealth() throws {
        let health = try KadaiJSON.decoder.decode(AdminHealth.self, from: Data("""
        {"problems":["x"],"attention":[{"user_id":2,"display_name":"a","problems":["通知オフ"]}],
         "scheduled":[{"user_id":2,"display_name":"a","title":"t","submit_at":"2026-12-31T00:00:00Z","status":"failed","error":null}],
         "quiz_problems":[],"backup_last_ok_at":null,"backup_full_ok_at":"2026-12-31T00:00:00.5Z",
         "materials_bytes":1,"materials_max_bytes":2}
        """.utf8))
        XCTAssertEqual(health.attention.first?.userId, 2)
        XCTAssertEqual(health.scheduled.first?.statusText, "失敗")
        XCTAssertNotNil(health.backupFullOkAt)
    }
}
