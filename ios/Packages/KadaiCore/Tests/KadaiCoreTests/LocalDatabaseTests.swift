import XCTest
@testable import KadaiCore

final class LocalDatabaseTests: XCTestCase {
    func syllabusItem(_ code: String, name: String, teachers: String) -> SyllabusItem {
        SyllabusItem(
            year: 2026, code: code, name: name, nameEn: "", teachers: teachers, dept: "土木工学科", grade: "2",
            credits: "2", termText: "後学期(4Q)", slotsText: "木3", quarters: "4", purpose: "", goals: "",
            grading: "試験70% 演習30%", notes: "", planJson: "[]", textbooksJson: "[]"
        )
    }

    func testFTS5TrigramIsAvailableAndSearchesJapanese() throws {
        let db = try LocalDatabase.inMemory()
        let bundle = SyllabusBundle(etag: "e1", count: 3, items: [
            syllabusItem("1001", name: "構造力学及び演習Ⅱ", teachers: "山田 太郎"),
            syllabusItem("1002", name: "水理学", teachers: "鈴木 花子"),
            syllabusItem("1003", name: "基礎英語Ⅰ", teachers: "Smith John"),
        ])
        try db.replaceSyllabus(bundle)
        XCTAssertEqual(try db.syllabusCount(), 3)
        XCTAssertEqual(try db.syllabusEtag(), "e1")
        // 3 文字以上は FTS（trigram）
        XCTAssertEqual(try db.searchSyllabus("構造力").map(\.code), ["1001"])
        XCTAssertEqual(try db.searchSyllabus("構造力学").map(\.code), ["1001"])
        XCTAssertEqual(try db.searchSyllabus("山田 太郎").map(\.code), ["1001"])
        XCTAssertEqual(try db.searchSyllabus("smith").map(\.code), ["1003"])  // 大文字小文字を区別しない
        // 3 文字未満は LIKE にフォールバック
        XCTAssertEqual(try db.searchSyllabus("構造").map(\.code), ["1001"])
        XCTAssertEqual(try db.searchSyllabus("水").map(\.code), ["1002"])
        XCTAssertEqual(try db.searchSyllabus("土木 構造").map(\.code), ["1001"])
        XCTAssertTrue(try db.searchSyllabus("存在しない科目").isEmpty)
        XCTAssertTrue(try db.searchSyllabus("   ").isEmpty)
        // 特殊文字でも落ちない
        XCTAssertNoThrow(try db.searchSyllabus("\"構造\" OR *"))
        XCTAssertNoThrow(try db.searchSyllabus("100%_"))
    }

    func testReplaceSyllabusRebuildsIndex() throws {
        let db = try LocalDatabase.inMemory()
        try db.replaceSyllabus(SyllabusBundle(etag: "e1", count: 1, items: [syllabusItem("1001", name: "構造力学", teachers: "山田")]))
        try db.replaceSyllabus(SyllabusBundle(etag: "e2", count: 1, items: [syllabusItem("2002", name: "水理学演習", teachers: "鈴木")]))
        XCTAssertEqual(try db.syllabusCount(), 1)
        XCTAssertTrue(try db.searchSyllabus("構造力学").isEmpty)
        XCTAssertEqual(try db.searchSyllabus("水理学").map(\.code), ["2002"])
    }

    func testEnqueueUpdatesOptimisticallyAndKeepsOrder() throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a"), sample("b")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        try db.enqueue(.mute, assignmentId: "b", at: jst(2026, 12, 17, 9, 1))
        try db.enqueue(.undone, assignmentId: "a", at: jst(2026, 12, 17, 9, 2))
        let status = Dictionary(uniqueKeysWithValues: try db.assignments().map { ($0.id, $0.status) })
        XCTAssertEqual(status["a"], .pending)
        XCTAssertEqual(status["b"], .muted)
        XCTAssertEqual(try db.pendingMutations().map(\.action), [.done, .mute, .undone])
    }
}

// MARK: - 共通のサンプル

func sample(_ id: String, status: AssignmentStatus = .pending) -> AssignmentItem {
    AssignmentItem(
        id: id, courseId: 1, courseName: "構造力学", type: "assignment", title: "課題\(id)",
        dueAt: jst(2026, 12, 20, 12), unlockAt: nil, htmlUrl: nil, formUrls: [], done: status == .done,
        doneByCanvas: false, canvasUnsubmitted: false, muted: status == .muted, isPast: false, quizKind: nil,
        status: status, description: nil, scheduledStatus: nil
    )
}

func makeSync(_ items: [AssignmentItem], etag: String = "etag-1", now: Date = jst(2026, 12, 17, 9)) -> SyncResponse {
    let me = MeInfo(
        id: 1, displayName: "次郎", isAdmin: false, notify24h: true, notify3h: true, notify1h: true, notifyNew: true,
        notifyFeedback: true, notifyPatch: true, notifyCalendar: true, quietStart: 0, quietEnd: 7, courseCount: 1, pushCount: 0
    )
    return SyncResponse(
        serverNow: now, me: me, canvasLinked: false, canvasStatus: nil, pendingStateHash: "h", courses: [],
        assignments: items, timetable: .null, calendarDays: [], classNotices: [], portalMessages: [], patchNotes: [],
        syllabusEtag: etag
    )
}
