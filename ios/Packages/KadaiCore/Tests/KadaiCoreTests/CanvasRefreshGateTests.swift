import XCTest
@testable import KadaiCore

final class CanvasRefreshGateTests: XCTestCase {
    func testActionsDuringRefreshCoalesce() {
        var gate = CanvasRefreshGate()
        XCTAssertEqual(gate.reserve(at: 100), 0)
        gate.requestFollowUp()
        gate.requestFollowUp()
        XCTAssertEqual(gate.takeFollowUp(at: 110), 50)
        XCTAssertNil(gate.takeFollowUp(at: 120))
        XCTAssertEqual(gate.reserve(at: 160), 0)
        gate.requestFollowUp()
        XCTAssertEqual(gate.takeFollowUp(at: 230), 0)
    }

    func testRepeatedRequestsDoNotPostponeRefresh() {
        var gate = CanvasRefreshGate()
        XCTAssertEqual(gate.reserve(at: 100), 0)
        XCTAssertEqual(gate.reserve(at: 100), 60)
        XCTAssertEqual(gate.reserve(at: 159.5), 0.5)
        XCTAssertEqual(gate.reserve(at: 160), 0)
        XCTAssertEqual(gate.reserve(at: 161), 59)
    }
}
