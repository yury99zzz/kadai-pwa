import Foundation

/// 同期の結果。
public enum SyncOutcome: Sendable, Equatable {
    /// 溜めた操作を送り終え、最新の状態を取り込んだ。
    case synced
    /// 通信できず、溜めた操作が残っている。表示が巻き戻らないよう、サーバーの状態は取り込まなかった。
    case pendingRemains(count: Int)
    /// サーバーの失敗（5xx）で送れない操作が残っている。ほかの課題の操作は送り、取り込みもした。
    case serverPending(count: Int)
    /// この操作はサーバーに断られた（`perform` だけが返す）。次の同期で表示が元に戻る。
    case rejected
}

/// 端末の状態が変わった後に行う仕事（Widget 用スナップショット更新・Widget の再読み込み・ローカル通知の再スケジュール）。
/// UIKit / WidgetKit に依存するのでアプリ側が注入する。同期の後と、画面・通知からの操作の後に呼ばれる。
public struct SyncHooks: Sendable {
    public var afterUpdate: @Sendable (_ assignments: [LocalAssignment]) async -> Void

    public init(afterUpdate: @escaping @Sendable ([LocalAssignment]) async -> Void) {
        self.afterUpdate = afterUpdate
    }

    public static let none = SyncHooks { _ in }
}

public actor SyncEngine {
    private let api: KadaiAPI
    private let db: LocalDatabase
    private let hooks: SyncHooks
    private let now: @Sendable () -> Date
    /// このエンジンを作ったログインがまだ有効か。ログアウトをはさんだ同期は、何も書き戻さない
    private let stillValid: @Sendable () -> Bool

    // actor のメソッドは await の途中で別の呼び出しが割り込めるので、送信と同期は 1 本ずつ直列に行う。
    // （引っ張って更新の最中にスワイプ操作や通知アクションが来ても、HTTP の順序と表示が入れ替わらないように）
    private var locked = false
    private var waiters: [CheckedContinuation<Void, Never>] = []
    /// サーバーに断られて捨てた操作のうち、まだ画面に知らせていないもの
    private var rejectedIDs: Set<Int64> = []

    public init(
        api: KadaiAPI, db: LocalDatabase, hooks: SyncHooks = .none,
        now: @escaping @Sendable () -> Date = { Date() },
        stillValid: @escaping @Sendable () -> Bool = { true }
    ) {
        self.api = api
        self.db = db
        self.hooks = hooks
        self.now = now
        self.stillValid = stillValid
    }

    private func acquire() async {
        if !locked {
            locked = true
            return
        }
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            waiters.append(c)
        }
    }

    private func release() {
        if waiters.isEmpty {
            locked = false
        } else {
            waiters.removeFirst().resume()
        }
    }

    /// 同期の鉄則（設計書 4.2）：
    /// 1. 先に溜めた操作を作成順に送って消化する
    /// 2. 通信できずに残った時は GET /api/ios/sync を取り込まない（表示が巻き戻る）。
    ///    サーバーの失敗（5xx）で残った操作は、取り込みの時にかけ直すので、取り込んでよい
    /// 3. 取り込んだらすぐ `onApplied` を呼ぶ（画面は後の通信を待たずに出す）
    /// 4. シラバスの版が変わっていれば一括バンドルを取り直す（失敗しても同期自体は成功）
    /// 5. Widget / 通知の更新を注入された処理で行う
    public func sync(
        calendarStart: String? = nil, calendarEnd: String? = nil,
        onApplied: (@Sendable () async -> Void)? = nil
    ) async throws -> SyncOutcome {
        await acquire()
        defer { release() }

        let flush = try await flushLocked()
        if flush.offline { return .pendingRemains(count: flush.remaining) }

        let response = try await api.fetchSync(calendarStart: calendarStart, calendarEnd: calendarEnd)
        // 取得中に溜まった操作は apply が作成順にかけ直すので、表示は巻き戻らない
        guard try db.apply(sync: response, onlyIf: stillValid) else { throw CancellationError() }
        await onApplied?()

        if try db.syllabusEtag() != response.syllabusEtag {
            if let bundle = try? await api.fetchSyllabusBundle(ifNoneMatch: try db.syllabusEtag()) {
                try db.replaceSyllabus(bundle)
            }
        }

        guard stillValid() else { throw CancellationError() }
        await hooks.afterUpdate(try db.assignments())
        return flush.remaining > 0 ? .serverPending(count: flush.remaining) : .synced
    }

    /// 溜めた操作を送る。戻り値は送れずに残った件数。
    /// 圏外などの一時的な失敗はそこで止めて残す（順序を守るため後ろの操作も送らない）。
    /// サーバーの失敗（5xx）は、その課題の後ろの操作だけを止めて、ほかの課題の操作は送る。
    /// 課題が消えた等のずっと失敗する拒否は捨てて先へ進む。認証切れは呼び出し側へ投げる。
    public func flushMutations() async throws -> Int {
        await acquire()
        defer { release() }
        return try await flushLocked().remaining
    }

    /// サーバーに断られて捨てた操作の件数を受け取る（受け取ると 0 に戻る）
    public func takeRejectedCount() -> Int {
        let count = rejectedIDs.count
        rejectedIDs = []
        return count
    }

    private struct FlushResult {
        var remaining = 0
        var offline = false
    }

    private func flushLocked() async throws -> FlushResult {
        let pending = try db.pendingMutations()
        var result = FlushResult()
        var blocked: Set<String> = []
        for (index, m) in pending.enumerated() {
            // 同じ課題の操作は順番を入れ替えない
            if blocked.contains(m.assignmentId) {
                result.remaining += 1
                continue
            }
            do {
                try await api.send(m)
                try db.deleteMutation(id: m.id)
            } catch let e as KadaiAPIError {
                if e == .unauthorized { throw e }
                if e.isPermanentRejection {
                    try db.deleteMutation(id: m.id)
                    rejectedIDs.insert(m.id)
                    continue
                }
                if e.isServerFailure {
                    blocked.insert(m.assignmentId)
                    result.remaining += 1
                    continue
                }
                result.remaining += pending.count - index
                result.offline = true
                break
            }
        }
        return result
    }

    /// 画面・通知の操作（提出済み・ミュートなど）。まず端末内を即更新して溜め、可能なら送る。
    /// 更新の後処理（Widget・通知の再計画）は送信の成否にかかわらず行う。
    /// `onLocalChange` は端末内を書き換えた直後（通信の前）に呼ぶ。画面はここで反映する。
    public func perform(
        _ action: MutationAction,
        assignmentId: String,
        onLocalChange: (@Sendable () async -> Void)? = nil
    ) async throws -> SyncOutcome {
        let id = try db.enqueue(action, assignmentId: assignmentId, at: now())
        await onLocalChange?()
        if stillValid() { await hooks.afterUpdate(try db.assignments()) }
        await acquire()
        defer { release() }
        let flush = try await flushLocked()
        // 並行して走った同期が先に送って断られた場合も、ここで拾う
        if rejectedIDs.remove(id) != nil { return .rejected }
        if flush.offline { return .pendingRemains(count: flush.remaining) }
        if flush.remaining > 0 { return .serverPending(count: flush.remaining) }
        return .synced
    }
}
