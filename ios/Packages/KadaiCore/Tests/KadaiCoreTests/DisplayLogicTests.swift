import XCTest
@testable import KadaiCore

final class DisplayLogicTests: XCTestCase {
    func testUndoOfferOnlyFromPending() {
        let done = UndoOffer(action: .done, assignmentId: "a", title: "課題a", previous: .pending)
        XCTAssertEqual(done?.undoAction, .undone)
        let mute = UndoOffer(action: .mute, assignmentId: "a", title: "課題a", previous: .pending)
        XCTAssertEqual(mute?.undoAction, .unmute)
        XCTAssertNotEqual(done?.key, mute?.key)
        XCTAssertNil(UndoOffer(action: .mute, assignmentId: "a", title: "課題a", previous: .done))
        XCTAssertNil(UndoOffer(action: .done, assignmentId: "a", title: "課題a", previous: .muted))
        XCTAssertNil(UndoOffer(action: .undone, assignmentId: "a", title: "課題a", previous: .pending))
    }

    func testFreshnessNote() {
        let now = jst(2026, 12, 27, 12)
        XCTAssertNil(Freshness.note(lastSyncedAt: nil, now: now, hasProblem: true))
        XCTAssertNil(Freshness.note(lastSyncedAt: jst(2026, 12, 27, 11), now: now, hasProblem: false))
        XCTAssertEqual(
            Freshness.note(lastSyncedAt: jst(2026, 12, 27, 9, 30), now: now, hasProblem: true),
            "今日 09:30 の内容を表示しています"
        )
        XCTAssertEqual(
            Freshness.note(lastSyncedAt: jst(2026, 12, 26, 17), now: now, hasProblem: false),
            "12/26 17:00 の内容を表示しています"
        )
    }

    func testUserMessageHidesEnglishAndDetails() {
        XCTAssertEqual(UserMessage.text(for: URLError(.cannotFindHost)), UserMessage.network)
        XCTAssertEqual(UserMessage.text(for: ServerMessage(status: 409, text: "予約があります")), "予約があります")
        XCTAssertEqual(UserMessage.text(for: SubmissionAPIError.network), SubmissionAPIError.network.errorDescription)
        struct Unknown: Error {}
        XCTAssertEqual(UserMessage.text(for: Unknown()), "できませんでした。もう一度試してください")
    }

    func testLessonLabelSaysWeekdayAndPeriod() {
        XCTAssertEqual(
            CalendarPresentation.lessonLabel(
                weekday: "月", period: 3, name: "構造力学(4Q)", rooms: "39号館301", roomChanged: true
            ),
            "月曜 3限、構造力学、教室変更、教室 39号館301"
        )
        XCTAssertEqual(
            CalendarPresentation.lessonLabel(
                weekday: "火", period: 1, name: "水理学", rooms: "A または B", certain: false
            ),
            "火曜 1限、水理学、教室の候補 A または B"
        )
        XCTAssertEqual(
            CalendarPresentation.lessonLabel(weekday: "", period: 0, name: "水理学", rooms: "101", cancelled: true),
            "時限なし、水理学、休講"
        )
    }

    func testMonthCellNoteAndLabel() throws {
        let json = """
        {"date":"2026-12-29","status":"no_class","label":"冬季休業","events":[],
         "deadlines":[{"id":"a","title":"x","course_name":"c","type":"assignment",
                       "due_at":"2026-12-29T03:00:00Z","done":false}]}
        """
        let day = try KadaiJSON.decoder.decode(CalendarDay.self, from: Data(json.utf8))
        XCTAssertEqual(CalendarPresentation.monthNote(day), "冬季休業")
        XCTAssertNil(CalendarPresentation.monthNote(nil))
        XCTAssertEqual(
            CalendarPresentation.monthCellLabel(date: "2026-12-29", day: day, isToday: true),
            "12月29日（火）、今日、授業なし（冬季休業）、未提出の締切1件"
        )
    }

    func testWeekTitleAndSwipe() {
        XCTAssertEqual(CalendarPresentation.weekTitle(start: "2026-12-21", end: "2026-12-27"), "12/21〜12/27")
        XCTAssertEqual(CalendarPresentation.swipeStep(dx: -80, dy: 10), 1)
        XCTAssertEqual(CalendarPresentation.swipeStep(dx: 80, dy: 10), -1)
        XCTAssertNil(CalendarPresentation.swipeStep(dx: 40, dy: 0))
        XCTAssertNil(CalendarPresentation.swipeStep(dx: 80, dy: 70))
    }

    func testStoredSnapshotsCanBeReadOffline() throws {
        let db = try LocalDatabase.inMemory()
        XCTAssertTrue(try db.classNotices().isEmpty)
        XCTAssertNil(try db.weekTimetable())

        var sync = makeSync([])
        sync.classNotices = [.object([
            "id": .number(1), "kind": .string("cancel"), "kind_label": .string("休講"), "course_id": .number(2),
            "course_name": .string("水理学"), "when": .string("12/29 3限"), "date_from": .string("2026-12-29"),
            "new_rooms": .string(""), "reason": .string(""), "remark": .string(""),
        ])]
        sync.portalMessages = [.object([
            "id": .number(5), "title": .string("お知らせ"), "sender": .string("教務課"),
            "received_at": .string("2026-12-17T00:00:00Z"), "has_attachments": .bool(true),
        ])]
        sync.patchNotes = [.object([
            "id": .string("p1"), "date": .string("2026-12-17"), "title": .string("更新"),
            "summary": .string("概要"), "items": .array([.string("項目")]),
        ])]
        try db.apply(sync: sync)

        XCTAssertEqual(try db.classNotices().first?.courseName, "水理学")
        XCTAssertEqual(try db.portalMessages().first?.hasAttachments, true)
        XCTAssertEqual(try db.patchNotes().first?.items, ["項目"])
        // 時間割が空（null）の同期では、時間割は無いものとして扱う
        XCTAssertNil(try db.weekTimetable())
    }
}
