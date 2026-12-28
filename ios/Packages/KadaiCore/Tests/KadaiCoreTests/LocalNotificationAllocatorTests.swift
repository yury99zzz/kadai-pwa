import XCTest
@testable import KadaiCore

final class LocalNotificationAllocatorTests: XCTestCase {
    let settings = NotificationSettings()  // 24h/3h/1h すべて有効、深夜 0〜7 時

    func testHybridListsThreeStagesAndSortsByTime() {
        let now = jst(2026, 12, 17, 9)
        let due = jst(2026, 12, 18, 18)  // 翌日 18:00。24h 前=17日 18:00、3h 前=15:00、1h 前=17:00
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: due)], settings: settings, mode: .hybrid)
        XCTAssertEqual(plan.map(\.kind), [.due24h, .due3h, .due1h])
        XCTAssertEqual(plan.map(\.fireAt), [jst(2026, 12, 17, 18), jst(2026, 12, 18, 15), jst(2026, 12, 18, 17)])
        XCTAssertEqual(plan[0].assignmentId, "a")
    }

    func testPastStagesAndNonPendingAreSkipped() {
        let now = jst(2026, 12, 17, 12)
        let due = jst(2026, 12, 17, 14)  // 24h・3h 前はもう過ぎた。1h 前=13:00 だけ
        let list = [
            assignment("a", due: due),
            assignment("done", due: due, status: .done),
            assignment("muted", due: due, status: .muted),
            assignment("past", due: jst(2026, 12, 16, 9)),
        ]
        let plan = LocalNotificationAllocator.plan(now: now, assignments: list, settings: settings, mode: .localOnly)
        XCTAssertEqual(plan.count, 1)
        XCTAssertEqual(plan[0].kind, .due1h)
        XCTAssertEqual(plan[0].fireAt, jst(2026, 12, 17, 13))
    }

    func testSettingsTurnStagesOff() {
        let now = jst(2026, 12, 15, 9)
        let s = NotificationSettings(notify24h: false, notify3h: true, notify1h: false)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: jst(2026, 12, 17, 18))], settings: s, mode: .hybrid)
        XCTAssertEqual(plan.map(\.kind), [.due3h])
    }

    func testUnlockIsListed() {
        let now = jst(2026, 12, 17, 9)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", unlock: jst(2026, 12, 17, 10))], settings: settings, mode: .hybrid)
        XCTAssertEqual(plan.map(\.kind), [.unlock])
    }

    func testQuietHoursMergeIntoMorningDigest() {
        // 締切 12/18 10:00。24h 前=12/17 10:00（通常）、3h 前=7:00（深夜明けちょうど＝通常）。
        // 別の締切 12/18 03:30 → 24h 前=17日 03:30（深夜・締切は明け前ではない…が 3:30 は 7 時より前）
        let now = jst(2026, 12, 16, 12)
        let a = assignment("a", due: jst(2026, 12, 17, 12))   // 24h 前=16日 12:00、3h 前=9:00、1h 前=11:00（すべて通常）
        let b = assignment("b", due: jst(2026, 12, 17, 9))    // 24h 前=16日 9:00(過去)、3h 前=6:00(深夜・締切9時は7時より後→保留)、1h 前=8:00
        let c = assignment("c", due: jst(2026, 12, 17, 9, 30)) // 3h 前=6:30(深夜→保留)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [a, b, c], settings: NotificationSettings(notify24h: false), mode: .hybrid)
        let digest = plan.filter { $0.kind == .digest }
        XCTAssertEqual(digest.count, 1)
        XCTAssertEqual(digest[0].fireAt, jst(2026, 12, 17, 7))
        XCTAssertEqual(digest[0].assignmentIds, ["b", "c"])
        XCTAssertEqual(digest[0].title, "締切が近い課題が2件あります")
        // 深夜帯の個別通知は 1 つも残らない
        for n in plan { XCTAssertFalse(QuietHours.isQuiet(n.fireAt, start: 0, end: 7) && n.kind != .digest) }
    }

    func testDueBeforeQuietEndIsNotHeld() {
        let now = jst(2026, 12, 16, 20)
        // 締切 12/17 05:00。1h 前=4:00 は深夜だが、締切が 7 時より前なので保留せずそのまま鳴らす
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: jst(2026, 12, 17, 5))], settings: NotificationSettings(notify24h: false, notify3h: false), mode: .hybrid)
        XCTAssertEqual(plan.map(\.fireAt), [jst(2026, 12, 17, 4)])
        XCTAssertEqual(plan[0].kind, .due1h)
    }

    func testSingleHeldItemKeepsItsOwnNotificationMovedToMorning() {
        let now = jst(2026, 12, 16, 20)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: jst(2026, 12, 17, 9))], settings: NotificationSettings(notify24h: false, notify1h: false), mode: .hybrid)
        XCTAssertEqual(plan.count, 1)  // 3h 前=6:00 は深夜 → 7:00 に移動
        XCTAssertEqual(plan[0].fireAt, jst(2026, 12, 17, 7))
        XCTAssertEqual(plan[0].assignmentId, "a")
    }

    func testReplanDuringQuietHoursKeepsHeldNotification() {
        // 締切 9:00。3h 前=6:00 は 7:00 に保留。6:30 に組み直しても残る
        let now = jst(2026, 12, 17, 6, 30)
        let s = NotificationSettings(notify24h: false)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: jst(2026, 12, 17, 9))], settings: s, mode: .hybrid)
        XCTAssertEqual(plan.map(\.fireAt), [jst(2026, 12, 17, 7), jst(2026, 12, 17, 8)])

        // 締切 7:30 は、2 段階とも過ぎていても 7:00 の 1 件が残る
        let early = LocalNotificationAllocator.plan(now: now, assignments: [assignment("b", due: jst(2026, 12, 17, 7, 30))], settings: s, mode: .hybrid)
        XCTAssertEqual(early.map(\.fireAt), [jst(2026, 12, 17, 7)])

        // 深夜が明けた後は、保留分を作り直さない（二度鳴らさない）
        let after = LocalNotificationAllocator.plan(now: jst(2026, 12, 17, 7), assignments: [assignment("a", due: jst(2026, 12, 17, 9))], settings: s, mode: .hybrid)
        XCTAssertEqual(after.map(\.fireAt), [jst(2026, 12, 17, 8)])
    }

    func testMismatchIsRemindedThreeHoursBeforeDue() {
        let now = jst(2026, 12, 17, 9)
        var a = assignment("a", due: jst(2026, 12, 17, 18), status: .done)
        XCTAssertTrue(LocalNotificationAllocator.plan(now: now, assignments: [a], settings: settings, mode: .hybrid).isEmpty)
        a.mismatch = true
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [a], settings: settings, mode: .hybrid)
        XCTAssertEqual(plan.map(\.kind), [.mismatch])
        XCTAssertEqual(plan.map(\.fireAt), [jst(2026, 12, 17, 15)])
        XCTAssertTrue(LocalNotificationAllocator.plan(now: now, assignments: [a], settings: settings, mode: .hybrid, serverPush: true).isEmpty)
    }

    func testServerAllSafetyNetIsAtLeastTwoHoursAhead() {
        let now = jst(2026, 12, 17, 9)
        let due = jst(2026, 12, 17, 20)  // 24h 前・3h 前(17:00)・1h 前(19:00)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: due)], settings: settings, mode: .serverAll)
        // 24h 前（過去）はサーバーが送った後なので作らない。3h・1h 前はそのまま
        XCTAssertEqual(plan.map(\.fireAt), [jst(2026, 12, 17, 17), jst(2026, 12, 17, 19)])
        // これから来る段階が 2 時間以内なら繰り下げ、「あと24時間」とは書かない
        let soon = LocalNotificationAllocator.plan(now: now, assignments: [assignment("s", due: jst(2026, 12, 18, 10))], settings: settings, mode: .serverAll)
        XCTAssertEqual(soon.first?.fireAt, jst(2026, 12, 17, 11))
        XCTAssertEqual(soon.first?.title, "【締切が近い】課題s")
        // 締切まで 2 時間を切っている課題には安全網を作らない
        let near = LocalNotificationAllocator.plan(now: now, assignments: [assignment("n", due: jst(2026, 12, 17, 10, 30))], settings: settings, mode: .serverAll)
        XCTAssertTrue(near.isEmpty)
    }

    func testBodyHasDueAndOnlyUrgentOnesAreTimeSensitive() {
        let now = jst(2026, 12, 17, 9)
        let plan = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: jst(2026, 12, 18, 18))], settings: settings, mode: .hybrid)
        XCTAssertEqual(plan.map(\.body), Array(repeating: "構造力学・12/18 18:00 まで", count: 3))
        XCTAssertEqual(plan.map(\.timeSensitive), [false, false, true])
    }

    func testHeldAndDigestSayWhatIsDue() {
        let now = jst(2026, 12, 16, 20)
        let s = NotificationSettings(notify24h: false, notify1h: false)
        let one = LocalNotificationAllocator.plan(now: now, assignments: [assignment("a", due: jst(2026, 12, 17, 9))], settings: s, mode: .hybrid)
        XCTAssertEqual(one.map(\.title), ["【締切が近い】課題a"])

        let two = LocalNotificationAllocator.plan(
            now: now,
            assignments: [assignment("a", due: jst(2026, 12, 17, 9)), assignment("b", due: jst(2026, 12, 17, 9, 30))],
            settings: s, mode: .hybrid
        )
        XCTAssertEqual(two.map(\.body), ["・課題a（12/17 09:00）\n・課題b（12/17 09:30）"])
    }

    func testUnlockFollowsNewSettingAndServerPush() {
        let now = jst(2026, 12, 17, 9)
        let list = [assignment("a", unlock: jst(2026, 12, 17, 10))]
        XCTAssertTrue(LocalNotificationAllocator.plan(now: now, assignments: list, settings: NotificationSettings(notifyNew: false), mode: .hybrid).isEmpty)
        XCTAssertTrue(LocalNotificationAllocator.plan(now: now, assignments: list, settings: settings, mode: .hybrid, serverPush: true).isEmpty)
    }

    func testSnoozeStaysBeforeDue() {
        let now = jst(2026, 12, 17, 9)
        let n = LocalNotificationAllocator.snooze(assignment("a", due: jst(2026, 12, 17, 9, 20)), now: now)
        XCTAssertEqual(n.fireAt, jst(2026, 12, 17, 9, 15))
        XCTAssertTrue(n.timeSensitive)
    }

    func testStaleIDsRemoveSnoozeOfFinishedAssignments() {
        let pending = ["snooze-a", "snooze-done", "due-gone-due1h", "other"]
        let list = [assignment("a"), assignment("done", status: .done)]
        XCTAssertEqual(
            LocalNotificationAllocator.staleIDs(pending: pending, plan: [], assignments: list),
            ["snooze-done", "due-gone-due1h"]
        )
    }

    func testLimitIs60() {
        let now = jst(2026, 12, 17, 9)
        let list = (0..<40).map { assignment("a\($0)", due: jst(2026, 12, 20, 12)) }
        let plan = LocalNotificationAllocator.plan(now: now, assignments: list, settings: settings, mode: .hybrid)
        XCTAssertEqual(plan.count, 60)
        XCTAssertEqual(plan.map(\.fireAt), plan.map(\.fireAt).sorted())
    }
}
