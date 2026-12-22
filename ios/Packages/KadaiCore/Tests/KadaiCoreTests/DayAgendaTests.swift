import XCTest
@testable import KadaiCore

final class DayAgendaTests: XCTestCase {
    // 2026-12-22 は火曜
    let now = jst(2026, 12, 22, 12)

    func testGroupsByJapaneseDay() {
        let list = [
            assignment("a", due: jst(2026, 12, 22, 23, 59)),
            assignment("b", due: jst(2026, 12, 23, 0, 0)),     // 日本時間の 0 時は次の日（UTC では前の日）
            assignment("c", due: jst(2026, 12, 23, 18, 0)),
            assignment("n1"),
            assignment("n2"),
        ]
        let groups = DayAgenda.groupByDay(list)
        XCTAssertEqual(groups.map(\.day), ["2026-12-22", "2026-12-23", nil])
        XCTAssertEqual(groups.map { $0.items.map(\.id) }, [["a"], ["b", "c"], ["n1", "n2"]])
        XCTAssertTrue(DayAgenda.groupByDay([]).isEmpty)
    }

    func testHeadings() {
        let today = DayAgenda.dayKey(now)
        XCTAssertEqual(today, "2026-12-22")
        func check(_ day: String?, _ label: String, _ after: String, line: UInt = #line) {
            let h = DayAgenda.heading(day, today: today)
            XCTAssertEqual(h.label, label, line: line)
            XCTAssertEqual(h.after, after, line: line)
        }
        check("2026-12-22", "今日 12/22（火）", "")
        check("2026-12-23", "明日 12/23（水）", "")
        check("2026-12-24", "12/24（木）", "2日後")
        check("2027-01-05", "1/5（火）", "14日後")   // 年をまたいでも数えられる
        check("2026-12-21", "12/21（月）", "")
        check(nil, "締切なし", "")
    }

    func testTodayRowsAreInTimeOrderAndDropFinished() {
        let day = AgendaDay(
            date: "2026-12-22",
            classes: [
                AgendaClass(courseId: 1, name: "構造力学(4Q)", periodNo: 1, start: "09:00", end: "10:40"),
                AgendaClass(courseId: 2, name: "測量学", periodNo: 3, start: "13:25", end: "15:05", rooms: "39202"),
                AgendaClass(courseId: 3, name: "英語", periodNo: 4, start: "15:15", end: "16:55", status: .cancelled),
            ],
            events: [
                AgendaEvent(id: 1, title: "終わった予定", startTime: "10:00", endTime: "11:00"),
                AgendaEvent(id: 2, title: "終日の予定"),
                AgendaEvent(id: 3, title: "打ち合わせ", startTime: "18:00"),
            ]
        )
        let tasks = [
            assignment("t1", due: jst(2026, 12, 22, 15, 0)),
            assignment("t2", due: jst(2026, 12, 22, 23, 59)),
        ]
        let rows = DayAgenda.todayRows(day: day, tasks: tasks, now: now)
        XCTAssertEqual(rows.map(\.id), [
            "event-2", "class-3-2-normal", "task-t1", "class-4-3-cancelled", "event-3", "task-t2",
        ])
    }

    func testClassStaysUntilItEnds() {
        let day = AgendaDay(date: "2026-12-22", classes: [
            AgendaClass(courseId: 1, name: "測量学", periodNo: 3, start: "13:25", end: "15:05"),
        ])
        XCTAssertEqual(DayAgenda.todayRows(day: day, tasks: [], now: jst(2026, 12, 22, 15, 4)).count, 1)
        XCTAssertEqual(DayAgenda.todayRows(day: day, tasks: [], now: jst(2026, 12, 22, 15, 5)).count, 0)
        XCTAssertTrue(DayAgenda.todayRows(day: nil, tasks: [], now: now).isEmpty)
    }

    func testShortNameDropsOnlyTrailingQuarter() {
        func short(_ name: String) -> String {
            AgendaClass(courseId: 1, name: name, periodNo: 1, start: "", end: "").shortName
        }
        XCTAssertEqual(short("構造力学及び演習Ⅱ(4Q)"), "構造力学及び演習Ⅱ")
        XCTAssertEqual(short("英語"), "英語")
    }

    /// サーバーの返事 → 端末内 DB → 画面用の形、まで通して読めること（キーの綴りの取り違えを防ぐ）
    func testReadsDayStoredFromSyncResponse() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "sync", withExtension: "json", subdirectory: "Fixtures"))
        let r = try KadaiJSON.decoder.decode(SyncResponse.self, from: Data(contentsOf: url))
        let stored = try r.calendarDays.map { try JSONValue.parse($0.jsonString()) }
        let day = try XCTUnwrap(stored.compactMap(AgendaDay.init(json:)).first)
        XCTAssertEqual(day.date, "2026-12-17")
        let c = try XCTUnwrap(day.classes.first)
        XCTAssertEqual(c.courseId, 200)
        XCTAssertEqual(c.periodNo, 3)
        XCTAssertEqual(c.start, "13:25")
        XCTAssertEqual(c.rooms, "39202")
        XCTAssertEqual(c.status, .normal)
        XCTAssertTrue(c.roomChanged)
    }

    func testSlotOrderStartsFromMonday() {
        func slot(_ s: String) -> CourseTimetableSlot { CourseTimetableSlot(slot: s, rooms: "", certain: true) }
        XCTAssertEqual(SyllabusHelper.slotOrder([slot("月1")]), 1)
        XCTAssertEqual(SyllabusHelper.slotOrder([slot("木3"), slot("火3")]), 23)   // いちばん早いコマで並べる
        XCTAssertEqual(SyllabusHelper.slotOrder([slot("集中")]), 999)
        XCTAssertEqual(SyllabusHelper.slotOrder([]), 999)
    }

    func testMePatchSendsOnlyChangedKeysInSnakeCase() throws {
        func json(_ p: MePatch) throws -> String { String(decoding: try JSONEncoder().encode(p), as: UTF8.self) }
        XCTAssertEqual(try json(MePatch(notify24h: false)), #"{"notify_24h":false}"#)
        XCTAssertEqual(try json(MePatch(quietStart: 0)), #"{"quiet_start":0}"#)
    }

    func testLatestMaterialOpensServerCopy() throws {
        let text = #"[{"course_id":10,"id":7,"name":"第8回.pdf","backed_up_at":"2026-12-20T01:02:03Z"}]"#
        let list = try KadaiJSON.decoder.decode([LatestMaterial].self, from: Data(text.utf8))
        XCTAssertEqual(list.first?.courseId, 10)
        let ref = try XCTUnwrap(list.first?.toDocumentRef())
        XCTAssertEqual(ref.cacheKey, "backup-7")
        XCTAssertTrue(ref.isPDF)
    }
}
