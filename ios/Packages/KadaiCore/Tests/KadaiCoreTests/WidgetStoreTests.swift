import XCTest
@testable import KadaiCore

final class WidgetStoreTests: XCTestCase {
    /// 2026-12-27 12:00 JST
    private let now = WidgetText.date(day: "2026-12-27", time: "12:00")!

    private func summary() -> WidgetSummary {
        let json = """
        {"generated_at":"2026-12-27T03:00:00Z","pending_total":3,"urgent_count_24h":1,
         "upcoming_assignments":[
           {"id":"assignment:1","title":"A","course_name":"c","due_at":"2026-12-27T14:59:00Z","unlock_at":null,"quiz_kind":null,"urgency":"red"},
           {"id":"assignment:2","title":"B","course_name":"c","due_at":"2026-12-30T14:59:00Z","unlock_at":null,"quiz_kind":null,"urgency":"normal"},
           {"id":"assignment:3","title":"C","course_name":"c","due_at":"2026-12-26T03:00:00Z","unlock_at":null,"quiz_kind":null,"urgency":"red"}],
         "today_status":"class","today_label":null,
         "upcoming_classes":[
           {"day":"2026-12-27","period_no":1,"start":"09:00","end":"10:40","course_id":1,"name":"終わった授業","rooms":"101","status":"normal","room_changed":false,"exam_hint":null},
           {"day":"2026-12-27","period_no":3,"start":"13:25","end":"15:05","course_id":1,"name":"休講","rooms":"102","status":"cancelled","room_changed":false,"exam_hint":null},
           {"day":"2026-12-27","period_no":4,"start":"15:20","end":"17:00","course_id":1,"name":"次","rooms":"103","status":"normal","room_changed":true,"exam_hint":null}]}
        """
        return try! KadaiJSON.decoder.decode(WidgetSummary.self, from: Data(json.utf8))
    }

    func testFiltersByTime() {
        let s = summary()
        XCTAssertEqual(s.assignments(at: now).map(\.id), ["assignment:1", "assignment:2"])
        XCTAssertEqual(s.classes(at: now).map(\.name), ["休講", "次"])
        XCTAssertEqual(s.nextClass(at: now)?.name, "次")
        XCTAssertEqual(s.boundaries(after: now).count, 2)
    }

    func testRemoveAdjustsCounts() {
        let out = summary().removing(["assignment:1"], now: now)
        XCTAssertEqual(out.pendingTotal, 2)
        XCTAssertEqual(out.urgentCount24h, 0)
        XCTAssertEqual(out.upcomingAssignments.map(\.id), ["assignment:2", "assignment:3"])
    }

    func testSaveLoadRemove() {
        let storage = SharedStorage(service: "widget-test-\(UUID().uuidString)", useKeychain: false)
        XCTAssertNil(WidgetStore.load(storage))
        WidgetStore.save(summary(), storage)
        WidgetStore.remove(ids: ["assignment:2"], storage, now: now)
        XCTAssertEqual(WidgetStore.load(storage)?.pendingTotal, 2)
        WidgetStore.clear(storage)
        XCTAssertNil(WidgetStore.load(storage))
    }

    /// 送れていない提出済みは、取り直した要約を保存しても戻らない
    func testHiddenIDsStayHiddenAfterRefetch() {
        let pending = [
            PendingMutation(id: 1, assignmentId: "assignment:1", action: .done, createdAt: now),
            PendingMutation(id: 2, assignmentId: "assignment:2", action: .mute, createdAt: now),
            PendingMutation(id: 3, assignmentId: "assignment:2", action: .unmute, createdAt: now),
        ]
        XCTAssertEqual(WidgetStore.hiddenIDs(from: pending), ["assignment:1"])

        let storage = SharedStorage(service: "widget-test-\(UUID().uuidString)", useKeychain: false)
        WidgetStore.setHidden(["assignment:1"], storage)
        let saved = WidgetStore.save(summary(), storage, now: now)
        XCTAssertEqual(saved.pendingTotal, 2)
        XCTAssertEqual(WidgetStore.load(storage)?.upcomingAssignments.map(\.id), ["assignment:2", "assignment:3"])
        WidgetStore.clear(storage)
    }

    func testTexts() {
        XCTAssertEqual(WidgetText.due(WidgetText.date(day: "2026-12-27", time: "23:59"), now: now), "今日 23:59")
        XCTAssertEqual(WidgetText.due(WidgetText.date(day: "2026-12-28", time: "09:00"), now: now), "明日 09:00")
        XCTAssertEqual(WidgetText.due(WidgetText.date(day: "2026-12-30", time: "09:00"), now: now), "12/30(水) 09:00")
        XCTAssertEqual(WidgetText.due(now, now: now), "締切を過ぎています")
        XCTAssertEqual(WidgetText.due(nil, now: now), "締切なし")
    }
}
