import XCTest
@testable import KadaiCore

final class SettingsTests: XCTestCase {
    func testQuizResponses() throws {
        let summary = """
        {"respondents":2,"questions":[{"body":"基準面","label":"","long_count":1,
        "answers":[{"text":"ジオイド","count":1,"percent":50,"correct":true}]}]}
        """
        let group = try KadaiJSON.decoder.decode(QuizResponseSummary.self, from: Data(summary.utf8))
        XCTAssertEqual(group.questions.first?.longCount, 1)
        XCTAssertEqual(group.questions.first?.answers.first?.percent, 50)
        let detail = """
        {"members":[{"name":"見本","score":null,"points_possible":2,"submitted_at":"2026-12-28T01:00:00Z",
        "answers":[{"body":"基準面","label":"","values":["ジオイド"],"correct":null}]}]}
        """
        let result = try KadaiJSON.decoder.decode(QuizResponseDetail.self, from: Data(detail.utf8))
        let member = try XCTUnwrap(result.members.first)
        XCTAssertNotNil(member.submittedAt)
        XCTAssertNil(member.score)
        XCTAssertEqual(member.pointsPossible, 2)
        XCTAssertEqual(member.answers.first?.values, ["ジオイド"])
        XCTAssertNil(member.answers.first?.correct)
    }

    func testQuizSettings() throws {
        let json = """
        {"id":1,"display_name":"次郎","is_admin":false,"notify_24h":true,"notify_3h":true,
         "notify_1h":true,"notify_new":true,"notify_feedback":true,"notify_patch":true,
         "notify_calendar":true,"quiet_start":0,"quiet_end":7,"course_count":1,"push_count":0,
         "quiz_auto_submit":true,"quiz_auto_available":false,"quiz_share_answers":false,"quiz_share_available":true,
         "quiz_data_consent":false,"quiz_consent_required":true,"quiz_consent_available":true}
        """
        var me = try KadaiJSON.decoder.decode(MeInfo.self, from: Data(json.utf8))
        XCTAssertEqual(me.quizShareAnswers, false)
        XCTAssertEqual(me.quizShareAvailable, true)
        XCTAssertEqual(me.quizConsentRequired, true)
        XCTAssertEqual(me.quizConsentAvailable, true)
        XCTAssertEqual(me.quizDataConsent, false)
        for choice in [false, true] {
            let patch = try JSONEncoder().encode(MePatch(quizDataConsent: choice))
            let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: patch) as? [String: Any])
            XCTAssertEqual(fields["quiz_data_consent"] as? Bool, choice)
            XCTAssertEqual(fields["quiz_consent_version"] as? Int, 1)
            XCTAssertEqual(fields.count, 2)
        }
        XCTAssertTrue(me.canChangeQuizAutoSubmit)
        me.quizAutoSubmit = false
        XCTAssertFalse(me.canChangeQuizAutoSubmit)
        me.quizAutoAvailable = true
        XCTAssertTrue(me.canChangeQuizAutoSubmit)

        let auto = try JSONEncoder().encode(MePatch(quizAutoSubmit: false))
        let share = try JSONEncoder().encode(MePatch(quizShareAnswers: true))
        XCTAssertEqual(String(decoding: auto, as: UTF8.self), #"{"quiz_auto_submit":false}"#)
        XCTAssertEqual(String(decoding: share, as: UTF8.self), #"{"quiz_share_answers":true}"#)
    }

    private func link(expiresIn days: Double?, autoExtend: Bool = true, state: String? = nil) -> CanvasLinkInfo {
        CanvasLinkInfo(
            available: true, linked: true, status: "ok", initialSynced: true, lastSyncAt: nil,
            expiresAt: days.map { Date(timeIntervalSince1970: $0 * 86_400) }, autoExtend: autoExtend,
            lastExtendedAt: nil, extendState: state, adminToken: false, tokenPageUrl: nil
        )
    }

    func testAwaitingFirstSync() {
        var info = link(expiresIn: nil)
        XCTAssertFalse(info.isAwaitingFirstSync)
        info.initialSynced = false
        XCTAssertTrue(info.isAwaitingFirstSync)
        info.status = "invalid"
        XCTAssertFalse(info.isAwaitingFirstSync)
    }

    func testExpiryNote() {
        let now = Date(timeIntervalSince1970: 0)
        XCTAssertNil(link(expiresIn: nil).expiryNote(now: now))
        XCTAssertEqual(link(expiresIn: 30).expiryNote(now: now)?.isError, false)
        XCTAssertEqual(link(expiresIn: 3, autoExtend: false).expiryNote(now: now)?.isError, true)
        XCTAssertEqual(link(expiresIn: 30, state: "denied").expiryNote(now: now)?.isError, true)
        XCTAssertEqual(link(expiresIn: 30, state: "error").expiryNote(now: now)?.isError, false)
    }

    func testDisplayNamePatchAndWipe() throws {
        let data = try JSONEncoder().encode(MePatch(displayName: "太郎"))
        XCTAssertEqual(String(decoding: data, as: UTF8.self), #"{"display_name":"太郎"}"#)

        let db = try LocalDatabase.inMemory()
        try db.setMeta("canvas_linked", "1")
        try db.setMeta("syllabus_etag", "x")
        try db.wipeAccountData()
        XCTAssertNil(try db.meta("canvas_linked"))
        XCTAssertEqual(try db.meta("syllabus_etag"), "x")
    }
}
