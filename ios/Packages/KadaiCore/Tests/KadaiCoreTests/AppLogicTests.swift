import Foundation
import XCTest
@testable import KadaiCore

/// 画面の側にあった判断（行き先の振り分け・失敗の言葉・小テストの照合・通知とカウントダウンの対象）
final class AppLogicTests: XCTestCase {
    // MARK: - 行き先

    func testRoutePlan() {
        let cases: [(DeepLink, AppTab, RouteTarget?)] = [
            (.home, .assignments, nil),
            (.assignment(id: "assignment:1"), .assignments, .assignment("assignment:1")),
            (.quiz(id: "quiz:2", shared: true), .assignments, .assignment("quiz:2")),
            (.calendar(date: nil), .calendar, .calendarToday),
            (.calendar(date: "2026-12-27"), .calendar, .calendarDay("2026-12-27")),
            (.timetable, .calendar, .timetable),
            (.materials, .materials, nil),
            (.courses, .materials, nil),
            (.syllabus, .materials, .syllabus),
            (.settings(paired: false), .menu, .notifySettings),
            (.notices, .menu, .notices),
            (.patchNotes(id: "a"), .menu, .patchNotes("a")),
            (.menu, .menu, nil),
        ]
        for (link, tab, target) in cases {
            XCTAssertEqual(RoutePlan(link, isAdmin: false), RoutePlan(tab: tab, target: target), "\(link)")
        }
    }

    func testAdminLinkIsDroppedOnlyWhenKnownNotAdmin() {
        XCTAssertEqual(RoutePlan(.admin, isAdmin: true).target, .admin)
        XCTAssertEqual(RoutePlan(.admin, isAdmin: nil).target, .admin)
        XCTAssertNil(RoutePlan(.admin, isAdmin: false).target)
    }

    // MARK: - 登録・ログインの失敗の言葉

    func testLoginMessages() {
        func text(_ error: Error, registering: Bool = true) -> String {
            LoginRules.message(for: error, registering: registering)
        }
        XCTAssertEqual(
            text(ServerMessage(status: 400, text: "招待コードの期限が切れています")),
            "招待コードの期限が切れています。運用者に新しい招待コードをもらってください"
        )
        XCTAssertEqual(
            text(ServerMessage(status: 400, text: "この招待コードは使用上限に達しています")),
            "この招待コードは使用上限に達しています。運用者に新しい招待コードをもらってください"
        )
        XCTAssertEqual(text(ServerMessage(status: 400, text: "招待コードが正しくありません")), "招待コードが正しくありません")
        XCTAssertEqual(
            text(ServerMessage(status: 400, text: "コードが正しくないか、期限が切れています"), registering: false),
            "コードが正しくないか、期限が切れています。使えている端末か運用者に、新しいコードを出してもらってください"
        )
        // 英語の理由は出さない
        XCTAssertFalse(text(ServerMessage(status: 422, text: "String should have at most 32 characters")).contains("String"))
        XCTAssertEqual(text(KadaiAPIError.http(500)), LoginRules.serverBusy)
        XCTAssertEqual(text(ServerMessage(status: 503, text: "x")), LoginRules.serverBusy)
        XCTAssertEqual(text(KadaiAPIError.network), "サーバーに接続できません。電波の状態を確認してください")
    }

    func testDisplayNameLimit() {
        XCTAssertFalse(LoginRules.isDisplayNameTooLong(String(repeating: "あ", count: 32)))
        XCTAssertFalse(LoginRules.isDisplayNameTooLong("  " + String(repeating: "あ", count: 32) + " "))
        XCTAssertTrue(LoginRules.isDisplayNameTooLong(String(repeating: "あ", count: 33)))
    }

    // MARK: - 失敗の扱い

    func testUnauthorizedIsTheSameForBothErrorTypes() {
        XCTAssertTrue(UserMessage.isUnauthorized(KadaiAPIError.unauthorized))
        XCTAssertTrue(UserMessage.isUnauthorized(SubmissionAPIError.unauthorized))
        XCTAssertFalse(UserMessage.isUnauthorized(KadaiAPIError.network))
        XCTAssertFalse(UserMessage.isUnauthorized(SubmissionAPIError.network))
        XCTAssertNil(UserMessage.syncFailure(.unauthorized))
        XCTAssertEqual(UserMessage.syncFailure(.http(502)), "同期に失敗しました（サーバー 502）")
    }

    // MARK: - 小テスト

    func testResumeMergesDraftWhenNoClash() {
        let resume = QuizFlow.resume(canvas: [0: .string("a")], draft: [0: .string("a"), 1: .string("b")])
        XCTAssertFalse(resume.hasConflict)
        XCTAssertEqual(resume.values, [0: .string("a"), 1: .string("b")])
    }

    func testResumeShowsCanvasAndCountsWhatWouldBeLost() {
        let canvas: [Int: JSONValue] = [0: .string("a"), 1: .string("b")]
        let draft: [Int: JSONValue] = [0: .string("x"), 1: .string("b"), 2: .string("c")]
        let resume = QuizFlow.resume(canvas: canvas, draft: draft)
        XCTAssertTrue(resume.hasConflict)
        XCTAssertEqual(resume.values, canvas)
        // 違う答え（問1）と、Canvas に無い答え（問3）が消える
        XCTAssertEqual(QuizFlow.discardedDraftCount(canvas: canvas, draft: draft), 2)
        XCTAssertEqual(QuizFlow.withDraft(canvas: canvas, draft: draft)[0], .string("x"))
    }

    func testSubmitCheckRejectsChangedOrMissingQuestions() throws {
        func question(_ position: Int, _ body: String) throws -> QuizQuestion {
            try XCTUnwrap(QuizQuestion(try JSONValue.parse("""
            {"position":\(position),"question_number":\(position + 1),"item":{"id":"q\(position)","item_body":"\(body)",
             "interaction_type":{"slug":"choice"},"interaction_data":{"choices":[{"id":"a","item_body":"A"}]}}}
            """)))
        }
        let screen = [try question(0, "一"), try question(1, "二")]
        XCTAssertTrue(QuizFlow.matchesForSubmit(screen: screen, current: screen, expected: 2, values: [0: .string("a")]))
        XCTAssertFalse(QuizFlow.matchesForSubmit(screen: screen, current: screen, expected: 3, values: [:]))
        let changed = [try question(0, "一"), try question(1, "別の問題")]
        XCTAssertFalse(QuizFlow.matchesForSubmit(screen: screen, current: changed, expected: 2, values: [:]))
    }

    // MARK: - 通知の枠とカウントダウン

    func testNotificationBudgetLeavesRoomForSnoozes() {
        let open = assignment("a", due: jst(2026, 12, 30, 9))
        let done = assignment("b", due: jst(2026, 12, 30, 9), status: .done)
        XCTAssertEqual(LocalNotificationAllocator.budget(pending: [], assignments: [open]), 60)
        // 要らなくなったスヌーズ（提出済み）は数えない
        let pending = (0..<6).map { _ in "snooze-a" } + ["snooze-b"]
        XCTAssertEqual(LocalNotificationAllocator.budget(pending: pending, assignments: [open, done]), 58)
    }

    func testStillOpenDropsDoneMutedAndOverdue() {
        let now = jst(2026, 12, 27, 9)
        let list = [
            assignment("open", due: jst(2026, 12, 27, 10)),
            assignment("done", due: jst(2026, 12, 27, 10), status: .done),
            assignment("muted", due: jst(2026, 12, 27, 10), status: .muted),
            assignment("past", due: jst(2026, 12, 27, 8)),
            assignment("undated"),
        ]
        XCTAssertEqual(DeadlineCountdown.stillOpen(list, now: now).map(\.id), ["open"])
    }
}
