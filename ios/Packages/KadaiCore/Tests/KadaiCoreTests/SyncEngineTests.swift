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
    /// fetchSync の途中（サーバーの応答を待っている間）に起きる出来事を再現する
    var duringFetch: (() throws -> Void)?
    /// send を止めておくための門
    var sendGate: AsyncGate?

    init(syncResponse: SyncResponse) { self.syncResponse = syncResponse }

    func fetchSync(calendarStart: String?, calendarEnd: String?) async throws -> SyncResponse {
        calls.append("sync")
        if let e = syncError { throw e }
        try duringFetch?()
        return syncResponse
    }

    func send(_ mutation: PendingMutation) async throws {
        calls.append("send:\(mutation.action.rawValue):\(mutation.assignmentId)")
        if let g = sendGate { await g.wait() }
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

    func testPerformReportsLocalChangeBeforeSending() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        let api = FakeAPI(syncResponse: makeSync([sample("a")]))
        let engine = SyncEngine(api: api, db: db)
        _ = try await engine.perform(.done, assignmentId: "a") { api.calls.append("local") }
        XCTAssertEqual(api.calls, ["local", "send:done:a"])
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

    func testServerFailureDoesNotBlockOtherAssignments() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a"), sample("b")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        try db.enqueue(.done, assignmentId: "b", at: jst(2026, 12, 17, 9, 1))
        let api = FakeAPI(syncResponse: makeSync([sample("a"), sample("b", status: .done)]))
        api.sendErrors["a"] = .http(500)
        let engine = SyncEngine(api: api, db: db)
        let outcome = try await engine.sync()
        XCTAssertEqual(outcome, .serverPending(count: 1))
        XCTAssertEqual(Array(api.calls.prefix(3)), ["send:done:a", "send:done:b", "sync"])
        // 送れていない操作は、取り込んだ後もかけ直される
        XCTAssertEqual(try db.assignments().filter { $0.status == .done }.count, 2)
    }

    func testRejectedOperationIsReported() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        let api = FakeAPI(syncResponse: makeSync([sample("a")]))
        api.sendErrors["a"] = .http(404)
        let engine = SyncEngine(api: api, db: db)
        let outcome = try await engine.perform(.done, assignmentId: "a")
        XCTAssertEqual(outcome, .rejected)
        let left = await engine.takeRejectedCount()
        XCTAssertEqual(left, 0)
    }

    func testResultIsNotWrittenAfterLogout() async throws {
        let db = try LocalDatabase.inMemory()
        let api = FakeAPI(syncResponse: makeSync([sample("a")]))
        let engine = SyncEngine(api: api, db: db, stillValid: { false })
        do {
            _ = try await engine.sync()
            XCTFail("取り込まずにやめる")
        } catch is CancellationError {}
        XCTAssertTrue(try db.assignments().isEmpty)
    }

    func testOnAppliedRunsBeforeSyllabusFetch() async throws {
        let db = try LocalDatabase.inMemory()
        let api = FakeAPI(syncResponse: makeSync([sample("a")], etag: "v1"))
        let engine = SyncEngine(api: api, db: db)
        let box = Box()
        _ = try await engine.sync(onApplied: { box.count = api.bundleFetches + 1 })
        XCTAssertEqual(box.count, 1)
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
        let engine = SyncEngine(api: api, db: db, hooks: SyncHooks { list in box.count = list.count })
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

final class AsyncGate: @unchecked Sendable {
    private var cont: CheckedContinuation<Void, Never>?
    private var opened = false
    private let lock = NSLock()

    func wait() async {
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            lock.lock()
            if opened {
                lock.unlock()
                c.resume()
            } else {
                cont = c
                lock.unlock()
            }
        }
    }

    func open() {
        lock.lock()
        opened = true
        let c = cont
        cont = nil
        lock.unlock()
        c?.resume()
    }
}

extension SyncEngineTests {
    /// 取得の応答を待っている間に画面の操作が入っても、古い応答で表示が巻き戻らない
    func testOperationDuringFetchIsNotRolledBack() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        let api = FakeAPI(syncResponse: makeSync([sample("a")]))  // サーバーの応答は古い（pending のまま）
        api.duringFetch = { try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9)) }
        let engine = SyncEngine(api: api, db: db)
        let outcome = try await engine.sync()
        XCTAssertEqual(outcome, .synced)
        XCTAssertEqual(try db.assignments()[0].status, .done)   // 巻き戻らない
        XCTAssertEqual(try db.pendingMutations().count, 1)      // 操作は次の送信まで残る
    }

    /// 送信中に次の操作が来ても、HTTP は作成順に 1 本ずつ（done の後に undone）
    func testConcurrentFlushesAreSerialized() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        try db.enqueue(.done, assignmentId: "a", at: jst(2026, 12, 17, 9))
        let api = FakeAPI(syncResponse: makeSync([]))
        let gate = AsyncGate()
        api.sendGate = gate
        let engine = SyncEngine(api: api, db: db, now: { jst(2026, 12, 17, 9, 1) })

        let first = Task { try await engine.flushMutations() }
        for _ in 0..<2000 where api.calls.isEmpty { await Task.yield() }
        XCTAssertEqual(api.calls, ["send:done:a"])

        let second = Task { try await engine.perform(.undone, assignmentId: "a") }
        for _ in 0..<200 { await Task.yield() }
        XCTAssertEqual(api.calls, ["send:done:a"])  // 2 本目は 1 本目が終わるまで始まらない

        gate.open()
        _ = try await first.value
        _ = try await second.value
        XCTAssertEqual(api.calls, ["send:done:a", "send:undone:a"])
        XCTAssertTrue(try db.pendingMutations().isEmpty)
    }

    func testPerformRunsHookEvenWhenOffline() async throws {
        let db = try LocalDatabase.inMemory()
        try db.apply(sync: makeSync([sample("a")]))
        let api = FakeAPI(syncResponse: makeSync([]))
        api.sendErrors["a"] = .network
        let box = Box()
        let engine = SyncEngine(api: api, db: db, hooks: SyncHooks { list in box.count = list.filter { $0.status == .done }.count })
        let outcome = try await engine.perform(.done, assignmentId: "a")
        XCTAssertEqual(outcome, .pendingRemains(count: 1))
        XCTAssertEqual(box.count, 1)
    }
}
