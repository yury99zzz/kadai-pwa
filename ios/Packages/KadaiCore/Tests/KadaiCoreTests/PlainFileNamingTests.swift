import XCTest
@testable import KadaiCore

final class PlainFileNamingTests: XCTestCase {
    func testKeepsNameAndNumbersDuplicates() {
        XCTAssertEqual(
            PlainFileNaming.names(["report.pdf", "写真.jpg", "写真.png", "a/b.pdf", "  .  ", "REPORT.PDF"]),
            ["report.pdf", "写真.pdf", "写真（2）.pdf", "a_b.pdf", "提出.pdf", "REPORT（2）.pdf"]
        )
    }

    func testDoesNotCollideWithAlreadyNumberedName() {
        XCTAssertEqual(
            PlainFileNaming.names(["a（2）.pdf", "a.pdf", "a.pdf"]),
            ["a（2）.pdf", "a.pdf", "a（3）.pdf"]
        )
    }

    func testNetworkAndServerErrorsMayHaveBeenSubmitted() {
        XCTAssertTrue(SubmissionAPIError.network.mayHaveBeenSubmitted)
        XCTAssertTrue(SubmissionAPIError.serverMessage(status: 502, detail: "x").mayHaveBeenSubmitted)
        XCTAssertFalse(SubmissionAPIError.serverMessage(status: 400, detail: "x").mayHaveBeenSubmitted)
        XCTAssertFalse(SubmissionAPIError.unauthorized.mayHaveBeenSubmitted)
    }
}
