import XCTest
@testable import KadaiCore

final class UnconfirmedSubmissionTests: XCTestCase {
    /// 直前の別の提出（大きさが違う）は「届いた」にしない
    func testEarlierSubmissionWithDifferentFilesIsNotArrived() {
        let sentAt = Date(timeIntervalSince1970: 1_000_000)
        let mine = MySubmission(
            available: true, submittedAt: sentAt.addingTimeInterval(-60), attempt: 1,
            files: [SubmittedFile(name: "a.pdf", size: 100)], grade: nil, score: nil, comments: [])
        XCTAssertEqual(mine.check(sentAt: sentAt, sizes: [100]), .arrived)
        XCTAssertEqual(mine.check(sentAt: sentAt, sizes: [200]), .notArrived)
        XCTAssertEqual(mine.check(sentAt: sentAt, sizes: [100, 100]), .notArrived)
    }
}
