import XCTest
@testable import KadaiCore

final class AssignmentListBuilderTests: XCTestCase {
    let now = jst(2026, 12, 17, 12)

    func item(_ id: String, due: Date?, status: AssignmentStatus = .pending, past: Bool = false) -> LocalAssignment {
        var a = assignment(id, due: due, status: status)
        a.isPast = past
        return a
    }

    func ids(_ l: [LocalAssignment]) -> [String] { l.map(\.id) }

    func testPendingSplitsUpcomingOverdueAndPast() {
        let list = [
            item("later", due: jst(2026, 12, 25)),
            item("soon", due: jst(2026, 12, 18)),
            item("nodue", due: nil),
            item("over-old", due: jst(2026, 12, 1)),
            item("over-new", due: jst(2026, 12, 16)),
            item("past-over", due: jst(2026, 6, 1), past: true),
            item("past-future", due: jst(2026, 12, 30), past: true),   // これからの締切は過去Qのコースでも普通に出す
            item("done", due: jst(2026, 12, 18), status: .done),
        ]
        let s = AssignmentListBuilder.build(list, tab: .pending, now: now)
        XCTAssertEqual(ids(s.upcoming), ["soon", "later", "past-future", "nodue"])   // 締切が近い順・締切なしは末尾
        XCTAssertEqual(ids(s.overdue), ["over-new", "over-old"])                      // 新しく過ぎたものが上
        XCTAssertEqual(ids(s.past), ["past-over"])
        XCTAssertEqual(s.pastLabel, "過去のQの未提出")
    }

    func testDoneTabIsNewestFirstAndFoldsPastQuarters() {
        let list = [
            item("a", due: jst(2026, 12, 1), status: .done),
            item("b", due: jst(2026, 12, 10), status: .done),
            item("n", due: nil, status: .done),
            item("p", due: jst(2026, 5, 1), status: .done, past: true),
        ]
        let s = AssignmentListBuilder.build(list, tab: .done, now: now)
        XCTAssertEqual(ids(s.upcoming), ["b", "a", "n"])   // 新しい順・締切なしは末尾
        XCTAssertTrue(s.overdue.isEmpty)                   // 提出済みタブに「締切を過ぎた」折りたたみはない
        XCTAssertEqual(ids(s.past), ["p"])
        XCTAssertEqual(s.pastLabel, "過去のQの提出済み")
    }

    func testMutedTabIsDueAscending() {
        let list = [
            item("b", due: jst(2026, 12, 20), status: .muted),
            item("a", due: jst(2026, 12, 10), status: .muted),   // 過ぎていても未提出の折りたたみには入らない
            item("p", due: jst(2026, 5, 1), status: .muted, past: true),
        ]
        let s = AssignmentListBuilder.build(list, tab: .muted, now: now)
        XCTAssertEqual(ids(s.upcoming), ["a", "b"])
        XCTAssertEqual(ids(s.past), ["p"])
        XCTAssertEqual(s.pastLabel, "過去のQのミュート")
    }

    func testUrgencyBoundariesMatchFrontend() {
        XCTAssertEqual(Urgency.of(dueAt: nil, now: now), .none)
        XCTAssertEqual(Urgency.of(dueAt: now, now: now), .overdue)
        XCTAssertEqual(Urgency.of(dueAt: now.addingTimeInterval(24 * 3600), now: now), .soon)
        XCTAssertEqual(Urgency.of(dueAt: now.addingTimeInterval(24 * 3600 + 1), now: now), .near)
        XCTAssertEqual(Urgency.of(dueAt: now.addingTimeInterval(72 * 3600), now: now), .near)
        XCTAssertEqual(Urgency.of(dueAt: now.addingTimeInterval(72 * 3600 + 1), now: now), .normal)
    }

    func testJSTFormats() {
        let p = JSTFormat.dueParts(jst(2026, 12, 17, 13, 25))
        XCTAssertEqual(p.date, "12/17")
        XCTAssertEqual(p.weekday, "木")
        XCTAssertEqual(p.time, "13:25")
        XCTAssertEqual(JSTFormat.remainingText(now.addingTimeInterval(3 * 3600 + 20 * 60), now: now), "あと3時間20分")
        XCTAssertEqual(JSTFormat.remainingText(now.addingTimeInterval(26 * 3600), now: now), "あと1日2時間")
        XCTAssertEqual(JSTFormat.remainingText(now.addingTimeInterval(-1), now: now), "締切を過ぎています")
        XCTAssertEqual(JSTFormat.daysLeftText(now.addingTimeInterval(12 * 86_400 + 5), now: now), "あと12日")
        XCTAssertEqual(JSTFormat.daysLeftText(now.addingTimeInterval(5 * 3600 + 1), now: now), "あと5時間")
    }
}
