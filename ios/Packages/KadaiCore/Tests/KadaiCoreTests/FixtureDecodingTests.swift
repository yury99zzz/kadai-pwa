import XCTest
@testable import KadaiCore

/// backend の実レスポンス（test_ios_api.py が DUMP_IOS_FIXTURES=1 で書き出す）を Codable で読めること。
/// backend のスキーマを変えて Swift のモデルがずれたら、ここで検出する。
final class FixtureDecodingTests: XCTestCase {
    func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: name, withExtension: "json", subdirectory: "Fixtures"))
        return try Data(contentsOf: url)
    }

    func testDateParserIsLenient() {
        let a = KadaiDate.parse("2026-12-17T05:35:45.662365Z")
        let b = KadaiDate.parse("2026-12-17T05:35:45")
        let c = KadaiDate.parse("2026-12-17T14:35:45+09:00")
        XCTAssertNotNil(a)
        XCTAssertEqual(b, c)
        XCTAssertEqual(KadaiDate.parse("2026-12-17T00:00:00Z")?.timeIntervalSince1970, 1_797_465_600)
        XCTAssertEqual(KadaiDate.format(try! XCTUnwrap(b)), "2026-12-17T05:35:45Z")
        XCTAssertNotNil(KadaiDate.parse("2026-12-17"))
        XCTAssertNil(KadaiDate.parse("あした"))
    }

    func testSyncResponseDecodes() throws {
        let r = try KadaiJSON.decoder.decode(SyncResponse.self, from: try fixture("sync"))
        XCTAssertEqual(r.assignments.count, 1)
        XCTAssertEqual(r.assignments[0].status, .pending)
        XCTAssertEqual(r.assignments[0].id, "assignment:801")
        XCTAssertNotNil(r.assignments[0].dueAt)
        XCTAssertEqual(r.me.quietEnd, 7)
        XCTAssertEqual(r.courses.first?.syllabusCode, "1234567")
        XCTAssertEqual(r.calendarDays.count, 4)
        XCTAssertEqual(r.calendarDays[0]["date"]?.stringValue, "2026-12-17")
        XCTAssertEqual(r.classNotices.count, 1)
        XCTAssertEqual(r.syllabusEtag.count, 16)
    }

    func testCourseWithNullTermLabelDecodes() throws {
        let json = #"""
        {"id": 1, "name": "A", "selected": true, "term_label": null, "is_current": false,
         "is_past": false, "timetable": [], "syllabus_year": null, "syllabus_code": null}
        """#
        let c = try KadaiJSON.decoder.decode(CourseInfo.self, from: Data(json.utf8))
        XCTAssertEqual(c.termLabel, "")
        XCTAssertNil(c.syllabusYear)
    }

    func testWidgetSummaryDecodes() throws {
        let w = try KadaiJSON.decoder.decode(WidgetSummary.self, from: try fixture("widget_summary"))
        XCTAssertEqual(w.pendingTotal, 1)
        XCTAssertEqual(w.urgentCount24h, 1)
        XCTAssertEqual(w.upcomingAssignments.first?.urgency, "red")
        XCTAssertEqual(w.upcomingClasses.first?.roomChanged, true)
    }

    func testSyllabusBundleDecodes() throws {
        let b = try KadaiJSON.decoder.decode(SyllabusBundle.self, from: try fixture("syllabus_bundle"))
        XCTAssertEqual(b.count, 1)
        XCTAssertEqual(b.items[0].code, "1234567")
    }

    func testApplySyncToLocalDatabase() throws {
        let r = try KadaiJSON.decoder.decode(SyncResponse.self, from: try fixture("sync"))
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: r)
        let list = try db.assignments()
        XCTAssertEqual(list.count, 1)
        XCTAssertEqual(list[0].title, "第０８回授業内演習")
        XCTAssertEqual(try db.calendarDays().count, 4)
        XCTAssertEqual(try db.courses().count, 1)
        XCTAssertNotNil(try db.lastSyncedAt())
    }
}
