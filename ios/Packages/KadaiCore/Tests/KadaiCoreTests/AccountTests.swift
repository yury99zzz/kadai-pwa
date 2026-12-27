import XCTest
@testable import KadaiCore

final class AccountTests: XCTestCase {
    // backend/tests/test_bark_push.py の test_web_url_to_kadai_url が出す形をそのまま読めること
    func testDeepLinksFromBackendTable() {
        let cases: [(String, DeepLink?)] = [
            ("kadai://home", .home),
            ("kadai://assignment/assignment:162549", .assignment(id: "assignment:162549")),
            ("kadai://quiz/quiz:99?shared=1", .quiz(id: "quiz:99", shared: true)),
            ("kadai://quiz/quiz:99", .quiz(id: "quiz:99", shared: false)),
            ("kadai://calendar?d=2026-12-17", .calendar(date: "2026-12-17")),
            ("kadai://calendar", .calendar(date: nil)),
            ("kadai://timetable", .timetable),
            ("kadai://materials", .materials),
            ("kadai://notices", .notices),
            ("kadai://patch-notes?id=2026-12-17", .patchNotes(id: "2026-12-17")),
            ("kadai://settings", .settings(paired: false)),
            ("kadai://settings?paired=1", .settings(paired: true)),
            ("kadai://admin", .admin),
            ("kadai://custom/path", nil),
            ("https://example.com/a/b", nil),
        ]
        for (text, expected) in cases {
            XCTAssertEqual(URL(string: text).flatMap(DeepLink.parse), expected, text)
        }
    }

    func testCipherKeyRulesMatchBackend() {
        for _ in 0..<50 { XCTAssertTrue(BarkPairing.isValidCipherKey(BarkPairing.generateCipherKey())) }
        XCTAssertEqual(BarkPairing.generateCipherKey().count, 32)
        XCTAssertNotEqual(BarkPairing.generateCipherKey(), BarkPairing.generateCipherKey())
        XCTAssertTrue(BarkPairing.isValidCipherKey(String(repeating: "!", count: 32)))   // 0x21
        XCTAssertTrue(BarkPairing.isValidCipherKey(String(repeating: "~", count: 32)))   // 0x7E
        XCTAssertFalse(BarkPairing.isValidCipherKey(String(repeating: "a", count: 31)))
        XCTAssertFalse(BarkPairing.isValidCipherKey(String(repeating: "a", count: 33)))
        XCTAssertFalse(BarkPairing.isValidCipherKey(String(repeating: "a", count: 31) + " "))   // 空白は不可
        XCTAssertFalse(BarkPairing.isValidCipherKey(String(repeating: "a", count: 31) + "あ"))   // 非 ASCII
    }

    func testParseDeviceKey() {
        XCTAssertEqual(BarkPairing.parseDeviceKey(from: "https://kadai.duckdns.org/bark/AbCdEfGh1234/"), "AbCdEfGh1234")
        XCTAssertEqual(BarkPairing.parseDeviceKey(from: "https://kadai.duckdns.org/bark/AbCdEfGh1234"), "AbCdEfGh1234")
        XCTAssertEqual(BarkPairing.parseDeviceKey(from: "  AbCdEfGh1234\n"), "AbCdEfGh1234")
        XCTAssertEqual(BarkPairing.parseDeviceKey(from: "https://kadai.duckdns.org/bark/AbCdEfGh1234/本文"), "AbCdEfGh1234")
        XCTAssertNil(BarkPairing.parseDeviceKey(from: "short"))                              // 8 文字未満
        XCTAssertNil(BarkPairing.parseDeviceKey(from: ""))
        XCTAssertNil(BarkPairing.parseDeviceKey(from: "https://example.com/a/b/c"))
    }

    func testServerURLNormalization() {
        XCTAssertEqual(SessionStore.normalizeServerURL("kadai.duckdns.org")?.absoluteString, "https://kadai.duckdns.org")
        XCTAssertEqual(SessionStore.normalizeServerURL(" https://kadai.duckdns.org/ ")?.absoluteString, "https://kadai.duckdns.org")
        XCTAssertEqual(SessionStore.normalizeServerURL("http://localhost:8000")?.absoluteString, "http://localhost:8000")
        XCTAssertNil(SessionStore.normalizeServerURL("http://example.com"))   // 平文の http は拒否
        XCTAssertNil(SessionStore.normalizeServerURL(""))
    }

    func testSessionStoreKeepsServerURLWhenTokenCleared() throws {
        let store = SessionStore(storage: SharedStorage(service: "test.\(UUID().uuidString)", useKeychain: false))
        XCTAssertFalse(store.isLoggedIn)
        try store.save(token: "tok", serverURL: URL(string: "https://kadai.duckdns.org")!)
        XCTAssertTrue(store.isLoggedIn)
        store.clearToken()
        XCTAssertFalse(store.isLoggedIn)
        XCTAssertNil(store.token)
        XCTAssertEqual(store.serverURL?.absoluteString, "https://kadai.duckdns.org")
    }

    func testAuthAndSubmissionDecode() throws {
        let auth = """
        {"session_token":"abc","me":{"id":1,"display_name":"次郎","is_admin":false,"notify_24h":true,"notify_3h":true,"notify_1h":true,"notify_new":true,"notify_feedback":true,"notify_patch":true,"notify_calendar":true,"quiet_start":0,"quiet_end":7,"course_count":1,"push_count":0}}
        """
        let a = try KadaiJSON.decoder.decode(IosAuth.self, from: Data(auth.utf8))
        XCTAssertEqual(a.sessionToken, "abc")
        XCTAssertEqual(a.me.displayName, "次郎")

        let sub = """
        {"available":true,"submitted_at":"2026-12-17T05:35:45.123456","attempt":2,"files":[{"name":"31356－第３回.pdf","size":1234}],"grade":"A","score":9.5,"comments":[{"author":"先生","comment":"よくできました","created_at":null}]}
        """
        let s = try KadaiJSON.decoder.decode(MySubmission.self, from: Data(sub.utf8))
        XCTAssertEqual(s.files.first?.name, "31356－第３回.pdf")
        XCTAssertEqual(s.score, 9.5)
        XCTAssertNotNil(s.submittedAt)
        XCTAssertNil(s.comments[0].createdAt)
    }

    func testDeviceUpdateOnlyEncodesGivenFields() throws {
        let body = DeviceUpdate(notifMode: .hybrid, barkDeviceKey: "AbCdEfGh1234")
        let obj = try JSONSerialization.jsonObject(with: try JSONEncoder().encode(body)) as! [String: Any]
        XCTAssertEqual(Set(obj.keys), ["notif_mode", "bark_device_key"])
        XCTAssertEqual(obj["notif_mode"] as? String, "hybrid")
    }

    /// 応答が返らなかった提出が届いていたかの判定（時計のずれは 2 分まで）
    func testSubmissionCheck() {
        let sent = jst(2026, 12, 17, 9)
        func submission(_ available: Bool, _ at: Date?) -> MySubmission {
            MySubmission(available: available, submittedAt: at, files: [], comments: [])
        }
        XCTAssertEqual(submission(true, sent.addingTimeInterval(-60)).check(sentAt: sent), .arrived)
        XCTAssertEqual(submission(true, sent.addingTimeInterval(-600)).check(sentAt: sent), .notArrived)
        XCTAssertEqual(submission(true, nil).check(sentAt: sent), .notArrived)
        XCTAssertEqual(submission(false, nil).check(sentAt: sent), .unreadable)
    }

    func testManagedNotificationIDsExcludeSnooze() {
        let a = assignment("x", due: jst(2026, 12, 20, 12))
        let plan = LocalNotificationAllocator.plan(now: jst(2026, 12, 17, 9), assignments: [a], settings: NotificationSettings(), mode: .hybrid)
        XCTAssertTrue(plan.allSatisfy { LocalNotificationAllocator.isManagedID($0.id) })
        let snooze = LocalNotificationAllocator.snooze(a, now: jst(2026, 12, 17, 9))
        XCTAssertFalse(LocalNotificationAllocator.isManagedID(snooze.id))
        XCTAssertEqual(snooze.fireAt, jst(2026, 12, 17, 9, 30))
    }
}
