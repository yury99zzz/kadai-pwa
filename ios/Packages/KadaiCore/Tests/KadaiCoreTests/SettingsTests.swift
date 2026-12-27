import XCTest
@testable import KadaiCore

final class SettingsTests: XCTestCase {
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
