import XCTest
@testable import KadaiCore

final class NoticesTests: XCTestCase {
    func testSafeFileName() {
        func name(_ filename: String?) -> String {
            PortalAttachment(index: 0, name: "添付", filename: filename, size: nil, available: true).safeFileName
        }
        XCTAssertEqual(name("案内.pdf"), "案内.pdf")
        XCTAssertEqual(name("../../secret.pdf"), "secret.pdf")
        XCTAssertEqual(name(".."), "file")
        XCTAssertEqual(name(nil), "添付")
    }

    func testDecodeMessageAndPatchNote() throws {
        let json = """
        {"id":1,"title":"t","sender":"教務課","received_at":"2026-12-20T01:00:00Z","has_attachments":true,
         "recipients_students":500,"detail_ok":true}
        """
        let m = try KadaiJSON.decoder.decode(PortalMessage.self, from: Data(json.utf8))
        XCTAssertEqual(m.recipientsStudents, 500)
        XCTAssertEqual(m.detailOk, true)
        XCTAssertNil(m.visible)
        XCTAssertEqual(PatchNote(id: "a", date: "2026-12-03", title: "", summary: "", items: []).dateText, "2026年12月3日")
    }
}
