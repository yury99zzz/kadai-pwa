import XCTest
@testable import KadaiCore

/// backend/tests/test_notify.py の深夜判定テストと同じ境界値。
final class QuietHoursTests: XCTestCase {
    func testQuietOrNot() {
        let cases: [(Int, Bool)] = [(23, false), (0, true), (3, true), (6, true), (7, false), (12, false)]
        for (hour, expected) in cases {
            XCTAssertEqual(QuietHours.isQuiet(jst(2026, 9, 28, hour), start: 0, end: 7), expected, "hour \(hour)")
        }
    }

    func testQuietSpanningMidnight() {
        XCTAssertTrue(QuietHours.isQuiet(jst(2026, 9, 28, 23), start: 22, end: 6))
        XCTAssertTrue(QuietHours.isQuiet(jst(2026, 9, 28, 2), start: 22, end: 6))
        XCTAssertFalse(QuietHours.isQuiet(jst(2026, 9, 28, 7), start: 22, end: 6))
    }

    func testSameStartEndMeansNoQuiet() {
        XCTAssertFalse(QuietHours.isQuiet(jst(2026, 9, 28, 3), start: 0, end: 0))
    }

    func testEndAt() {
        XCTAssertEqual(QuietHours.endAt(jst(2026, 9, 28, 2), end: 7), jst(2026, 9, 28, 7))
        XCTAssertEqual(QuietHours.endAt(jst(2026, 9, 28, 8), end: 7), jst(2026, 9, 29, 7))
        XCTAssertEqual(QuietHours.endAt(jst(2026, 9, 28, 7), end: 7), jst(2026, 9, 29, 7))
    }

    func testMustSendDuringQuiet() {
        let now = jst(2026, 9, 28, 1)
        XCTAssertTrue(QuietHours.mustSendDuringQuiet(now, dueAt: jst(2026, 9, 28, 3), end: 7))
        XCTAssertFalse(QuietHours.mustSendDuringQuiet(now, dueAt: jst(2026, 9, 28, 12), end: 7))
        XCTAssertFalse(QuietHours.mustSendDuringQuiet(now, dueAt: nil, end: 7))
    }
}
