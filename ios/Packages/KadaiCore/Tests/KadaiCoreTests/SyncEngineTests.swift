import XCTest
@testable import KadaiCore

/// 偽のサーバー。呼ばれた順序を記録する。
final class FakeAPI: KadaiAPI, @unchecked Sendable {
    var calls: [String] = []
    var sendErrors: [String: KadaiAPIError] = [:]   // assignmentId -> エラー
    var syncResponse: SyncResponse
    var syncError: KadaiAPIError?
    var bundle: SyllabusBundle?
    var bundleFetches = 0

    init(syncResponse: SyncResponse) { self.syncResponse = syncResponse }

    func fetchSync(calendarStart: String?, calendarEnd: String?) async throws -> SyncResponse {
        calls.append("sync")
        if let e = syncError { throw e }
        return syncResponse
    }

    func send(_ mutation: PendingMutation) async throws {
        calls.append("send:\(mutation.action.rawValue):\(mutation.assignmentId)")
        if let e = sendErrors[mutation.assignmentId] { throw e }
    }

    func fetchWidgetSummary() async throws -> WidgetSummary { throw KadaiAPIError.network }

    func fetchSyllabusBundle(ifNoneMatch etag: String?) async throws -> SyllabusBundle? {
        bundleFetches += 1
        return bundle
    }
}

final class SyncEngineTests: XCTestCase {
    func testMutationsAreSentBeforeSyncAndInOrder() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a"), sample("b")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        try db.enqueue(.mute, assignmentId: "b", at: jst(2026, 12, 17, 9, 1))
        // サーバー側はまだ両方 pending を返す（送信前の古い状態）
        let api = FakeAPI(syncResponse: makeSync([sample("a"), sample("b")]))
        let engine = SyncEngine(api: api, db: db)
        let outcome = try await engine.sync()
        XCTAssertEqual(outcome, .synced)
        XCTAssertEqual(Array(api.calls.prefix(3)), ["send:done:a", "send:mute:b", "sync"])
        XCTAssertTrue(try db.pendingMutations().isEmpty)
    }

    func testOfflineKeepsPendingAndDoesNotRollBackDisplay() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        let api = FakeAPI(syncResponse: makeSync([sample("a")]))  // サーバーはまだ pending
        api.sendErrors["a"] = .network
        let engine = SyncEngine(api: api, db: db)
        let outcome = try await engine.sync()
        XCTAssertEqual(outcome, .pendingRemains(count: 1))
        XCTAssertFalse(api.calls.contains("sync"))                       // 取り込まない
        XCTAssertEqual(try db.assignments()[0].status, .done)            // 表示は提出済みのまま
        XCTAssertEqual(try db.pendingMutations().count, 1)               // 操作は捨てない
    }

    func testOfflineReplayThenSucceeds() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        let api = FakeAPI(syncResponse: makeSync([sample("a", status: .done)]))
        api.sendErrors["a"] = .network
        let engine = SyncEngine(api: api, db: db)
        _ = try await engine.sync()
        api.sendErrors = [:]
        let outcome = try await engine.sync()
        XCTAssertEqual(outcome, .synced)
        XCTAssertTrue(try db.pendingMutations().isEmpty)
        XCTAssertEqual(try db.assignments()[0].status, .done)
    }

    func testNetworkFailureStopsLaterMutationsToKeepOrder() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a"), sample("b")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        try db.enqueue(.done, assignmentId: "b", at: jst(2026, 12, 17, 9, 1))
        let api = FakeAPI(syncResponse: makeSync([]))
        api.sendErrors["a"] = .network
        let engine = SyncEngine(api: api, db: db)
        let remaining = try await engine.flushMutations()
        XCTAssertEqual(remaining, 2)
        XCTAssertEqual(api.calls, ["send:done:a"])  // b は送らない
    }

    func testPermanentRejectionIsDroppedAndUnauthorizedPropagates() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a"), sample("b")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        try db.enqueue(.done, assignmentId: "b", at: jst(2026, 12, 17, 9, 1))
        let api = FakeAPI(syncResponse: makeSync([]))
        api.sendErrors["a"] = .http(404)
        let engine = SyncEngine(api: api, db: db)
        let remaining = try await engine.flushMutations()
        XCTAssertEqual(remaining, 0)
        XCTAssertEqual(api.calls, ["send:done:a", "send:done:b"])

        try db.enqueue(.mute, assignmentId: "a", at: jst(2026, 12, 17, 10))
        api.sendErrors["a"] = .unauthorized
        do {
            _ = try await engine.flushMutations()
            XCTFail("認証切れは呼び出し側へ投げる")
        } catch let e as KadaiAPIError {
            XCTAssertEqual(e, .unauthorized)
        }
        XCTAssertEqual(try db.pendingMutations().count, 1)  // 認証切れでも操作は消さない
    }

    func testSyllabusBundleIsFetchedOnlyWhenEtagChanges() async throws {
        let db = try LocalDatabase.inMemory()
        let api = FakeAPI(syncResponse: makeSync([], etag: "v1"))
        api.bundle = SyllabusBundle(etag: "v1", count: 0, items: [])
        let engine = SyncEngine(api: api, db: db)
        _ = try await engine.sync()
        XCTAssertEqual(api.bundleFetches, 1)
        _ = try await engine.sync()
        XCTAssertEqual(api.bundleFetches, 1)          // 同じ版なら取り直さない
        api.syncResponse = makeSync([], etag: "v2")
        api.bundle = SyllabusBundle(etag: "v2", count: 0, items: [])
        _ = try await engine.sync()
        XCTAssertEqual(api.bundleFetches, 2)
    }

    func testAfterSyncHookRunsAfterImport() async throws {
        let db = try LocalDatabase.inMemory()
        let api = FakeAPI(syncResponse: makeSync([sample("a")]))
        let box = Box()
        let engine = SyncEngine(api: api, db: db, hooks: SyncHooks { list, _, _ in box.count = list.count })
        _ = try await engine.sync()
        XCTAssertEqual(box.count, 1)
    }

    func testPerformSendsImmediatelyWhenOnline() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        let api = FakeAPI(syncResponse: makeSync([]))
        let engine = SyncEngine(api: api, db: db, now: { jst(2026, 12, 17, 9) })
        let outcome = try await engine.perform(.done, assignmentId: "a")
        XCTAssertEqual(outcome, .synced)
        XCTAssertEqual(api.calls, ["send:done:a"])
        XCTAssertEqual(try db.assignments()[0].status, .done)
    }
}

final class Box: @unchecked Sendable { var count = 0 }
