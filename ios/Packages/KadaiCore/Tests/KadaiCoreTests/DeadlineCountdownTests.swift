import XCTest
@testable import KadaiCore

final class DeadlineCountdownTests: XCTestCase {
    private let now = WidgetText.date(day: "2026-12-27", time: "12:00")!

    private func item(_ id: String, hours: Double?, status: AssignmentStatus = .pending) -> LocalAssignment {
        LocalAssignment(
            id: id, courseName: "科目", title: id,
            dueAt: hours.map { now.addingTimeInterval($0 * 3600) }, status: status
        )
    }

    func testUrgentPicksNearestTwo() {
        let list = [
            item("c", hours: 2.5), item("a", hours: 1), item("b", hours: 2),
            item("past", hours: -1), item("far", hours: 4), item("none", hours: nil),
            item("done", hours: 1, status: .done),
        ]
        XCTAssertEqual(DeadlineCountdown.urgent(list, now: now, excluding: []).map(\.id), ["a", "b"])
        XCTAssertEqual(DeadlineCountdown.urgent(list, now: now, excluding: ["a"]).map(\.id), ["b", "c"])
    }

    func testCanStartOnlyWithinEightHours() {
        XCTAssertTrue(DeadlineCountdown.canStart(due: now.addingTimeInterval(8 * 3600), now: now))
        XCTAssertFalse(DeadlineCountdown.canStart(due: now.addingTimeInterval(8 * 3600 + 1), now: now))
        XCTAssertFalse(DeadlineCountdown.canStart(due: now, now: now))
        XCTAssertFalse(DeadlineCountdown.canStart(due: nil, now: now))
    }

    func testMessages() {
        XCTAssertEqual(DeadlineCountdown.shownMessage([], now: now), "3時間以内に締切の課題はありません。")
        XCTAssertEqual(
            DeadlineCountdown.shownMessage([item("a", hours: 1), item("b", hours: 2)], now: now),
            "「a」の締切は今日 13:00です。ロック画面に出しました。ほか1件もあります。"
        )
    }

    func testSpotlightHasOnlyPending() {
        let list = [item("a", hours: 1), item("b", hours: 1, status: .done), item("c", hours: nil, status: .muted)]
        let entries = SpotlightPlan.entries(list)
        XCTAssertEqual(entries.map(\.id), ["a"])
        XCTAssertEqual(entries.first?.detail, "科目・12/27(日) 13:00 締切")
    }
}
