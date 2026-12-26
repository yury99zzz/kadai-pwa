import XCTest
@testable import KadaiCore

final class CalendarTests: XCTestCase {
    func testDateMath() {
        XCTAssertEqual(CalendarDates.weekday(of: "2026-12-21"), 0)
        XCTAssertEqual(CalendarDates.weekday(of: "2026-12-27"), 6)
        XCTAssertEqual(CalendarDates.monday(of: "2026-12-27"), "2026-12-21")
        XCTAssertEqual(CalendarDates.add("2026-12-31", days: 1), "2027-01-01")
        XCTAssertEqual(CalendarDates.add("2026-12-27", months: 1), "2027-01-01")
        XCTAssertEqual(CalendarDates.title("2026-12-11"), "12月11日（金）")
        let grid = CalendarDates.monthGrid("2026-12-27")
        XCTAssertEqual(grid.start, "2026-11-30")
        XCTAssertEqual(grid.end, "2027-01-03")
        XCTAssertEqual(CalendarDates.days(from: grid.start, to: grid.end).count, 35)
    }

    func testWeekRowsAndColumns() {
        XCTAssertEqual(CalendarDates.weekColumns([1, 0, 0, 0, 0, 0, 1]), [0, 1, 2, 3, 4, 6])
        XCTAssertEqual(CalendarDates.weekPeriods([]).map(\.no), [1, 2, 3, 4])
        XCTAssertEqual(CalendarDates.weekPeriods([6, 0]).map(\.no), [1, 2, 3, 4, 5, 6, 0])
    }

    func testDecodeDayAndGroupExamHints() throws {
        let json = """
        {"date":"2026-12-21","weekday":0,"holiday":null,"status":"class","label":null,"quarter":4,"events":[],
         "classes":[
          {"course_id":1,"name":"測量学(4Q)","period_no":1,"start":"9:00","end":"10:40","rooms":"5号館201","certain":true,
           "status":"normal","room_changed":false,"exam_hint":"第7回 中間試験","exam_lesson":7,"exam_tag":"midterm","exam_dismissed":false},
          {"course_id":1,"name":"測量学(4Q)","period_no":2,"start":"10:55","end":"12:35","rooms":"5号館201","certain":true,
           "status":"normal","room_changed":false,"exam_hint":"第7回 中間試験","exam_lesson":7,"exam_tag":"midterm","exam_dismissed":false}],
         "deadlines":[{"id":"assignment:1","title":"a","course_name":"c","type":"assignment","due_at":"2026-12-21T14:59:00Z","done":false}],
         "items":[]}
        """
        let day = try KadaiJSON.decoder.decode(CalendarDay.self, from: Data(json.utf8))
        XCTAssertEqual(day.statusText, "授業あり（4Q）")
        let groups = ExamHintGroup.groups(day)
        XCTAssertEqual(groups.count, 1)
        XCTAssertEqual(groups[0].periods, [1, 2])
        XCTAssertEqual(groups[0].end, "12:35")
        XCTAssertEqual(ExamHintGroup.pad(groups[0].start), "09:00")

        // 同期で端末に残した形（キーは snake_case のまま）からも読める
        let stored = try JSONDecoder().decode(JSONValue.self, from: Data(json.utf8))
        XCTAssertEqual(CalendarDay.fromStored(stored)?.classes.count, 2)
    }

    func testServerMessage() {
        XCTAssertEqual(ServerMessage.parse(Data(#"{"detail":"自分以外のメンバーを選んでください"}"#.utf8)), "自分以外のメンバーを選んでください")
        XCTAssertEqual(
            ServerMessage.parse(Data(#"{"detail":[{"msg":"Value error, タイトルを入れてください"}]}"#.utf8)),
            "タイトルを入れてください"
        )
        XCTAssertNil(ServerMessage.parse(Data("oops".utf8)))
    }
}
