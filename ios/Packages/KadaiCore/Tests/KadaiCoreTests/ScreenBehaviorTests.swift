import XCTest
@testable import KadaiCore

final class ScreenBehaviorTests: XCTestCase {
    private let levels: [Double] = [64, 340, 600]

    func testDrawerFollowsFingerWithinLevels() {
        XCTAssertEqual(DrawerSnap.height(base: 340, translation: -100, in: levels), 440)
        XCTAssertEqual(DrawerSnap.height(base: 340, translation: 100, in: levels), 240)
        XCTAssertEqual(DrawerSnap.height(base: 600, translation: -100, in: levels), 600)
        XCTAssertEqual(DrawerSnap.height(base: 64, translation: 100, in: levels), 64)
    }

    func testDrawerSnapsToNearestLevel() {
        XCTAssertEqual(DrawerSnap.nearestIndex(to: 100, in: levels), 0)
        XCTAssertEqual(DrawerSnap.nearestIndex(to: 300, in: levels), 1)
        XCTAssertEqual(DrawerSnap.nearestIndex(to: 900, in: levels), 2)
        XCTAssertEqual(DrawerSnap.nearestIndex(to: -50, in: levels), 0)
    }

    func testNoticeUnread() {
        XCTAssertEqual(NoticeUnread.unread(ids: [1, 2], seen: nil), [])
        XCTAssertEqual(NoticeUnread.unread(ids: [1, 2, 3], seen: [1, 2]), [3])
        XCTAssertEqual(NoticeUnread.unread(ids: [], seen: [1]), [])
        XCTAssertEqual(NoticeUnread.merged(seen: [2, 1], adding: [3, 2]), [1, 2, 3])
        let many = NoticeUnread.merged(seen: nil, adding: Array(1...(NoticeUnread.keepLimit + 10)))
        XCTAssertEqual(many.count, NoticeUnread.keepLimit)
        XCTAssertEqual(many.first, 11)
    }

    func testNextClassSkipsFinishedAndCancelled() {
        let day = AgendaDay(date: "2026-12-22", classes: [
            AgendaClass(courseId: 1, name: "構造力学", periodNo: 1, start: "09:00", end: "10:40"),
            AgendaClass(courseId: 2, name: "英語", periodNo: 3, start: "13:25", end: "15:05", status: .cancelled),
            AgendaClass(courseId: 3, name: "測量学", periodNo: 4, start: "15:20", end: "17:00"),
        ])
        let morning = DayAgenda.nextClass(day: day, now: jst(2026, 12, 22, 8, 0))
        XCTAssertEqual(morning?.lesson.courseId, 1)
        XCTAssertEqual(morning?.isOngoing, false)
        let during = DayAgenda.nextClass(day: day, now: jst(2026, 12, 22, 9, 30))
        XCTAssertEqual(during?.isOngoing, true)
        XCTAssertEqual(DayAgenda.nextClass(day: day, now: jst(2026, 12, 22, 11, 0))?.lesson.courseId, 3)
        XCTAssertNil(DayAgenda.nextClass(day: day, now: jst(2026, 12, 22, 17, 0)))
        XCTAssertNil(DayAgenda.nextClass(day: nil, now: jst(2026, 12, 22, 8, 0)))
    }
}
