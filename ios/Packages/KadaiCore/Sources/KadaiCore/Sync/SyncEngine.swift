import Foundation

/// 同期の結果。
public enum SyncOutcome: Sendable, Equatable {
    /// 溜めた操作を送り終え、最新の状態を取り込んだ。
    case synced
    /// 通信できず、溜めた操作が残っている。表示が巻き戻らないよう、サーバーの状態は取り込まなかった。
    case pendingRemains(count: Int)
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

    // actor のメソッドは await の途中で別の呼び出しが割り込めるので、送信と同期は 1 本ずつ直列に行う。
    // （引っ張って更新の最中にスワイプ操作や通知アクションが来ても、HTTP の順序と表示が入れ替わらないように）
    private var locked = false
    private var waiters: [CheckedContinuation<Void, Never>] = []

    public init(api: KadaiAPI, db: LocalDatabase, hooks: SyncHooks = .none, now: @escaping @Sendable () -> Date = { Date() }) {
        self.api = api
        self.db = db
        self.hooks = hooks
        self.now = now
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
    /// 2. 全部消化できた時だけ GET /api/ios/sync を取り込む（残っているのに取り込むと表示が巻き戻る）
    /// 3. シラバスの版が変わっていれば一括バンドルを取り直す（失敗しても同期自体は成功）
    /// 4. Widget / 通知の更新を注入された処理で行う
    public func sync(calendarStart: String? = nil, calendarEnd: String? = nil) async throws -> SyncOutcome {
        await acquire()
        defer { release() }

        let remaining = try await flushLocked()
        if remaining > 0 { return .pendingRemains(count: remaining) }

        let response = try await api.fetchSync(calendarStart: calendarStart, calendarEnd: calendarEnd)
        // 取得中に溜まった操作は apply が作成順にかけ直すので、表示は巻き戻らない
        try db.apply(sync: response)

        if try db.syllabusEtag() != response.syllabusEtag {
            if let bundle = try? await api.fetchSyllabusBundle(ifNoneMatch: try db.syllabusEtag()) {
                try db.replaceSyllabus(bundle)
            }
        }

        await hooks.afterUpdate(try db.assignments())
        return .synced
    }

    /// 溜めた操作を送る。戻り値は送れずに残った件数。
    /// 圏外などの一時的な失敗はそこで止めて残す（順序を守るため後ろの操作も送らない）。
    /// 課題が消えた等のずっと失敗する拒否は捨てて先へ進む。認証切れは呼び出し側へ投げる。
    public func flushMutations() async throws -> Int {
        await acquire()
        defer { release() }
        return try await flushLocked()
    }

    private func flushLocked() async throws -> Int {
        let pending = try db.pendingMutations()
        for (index, m) in pending.enumerated() {
            do {
                try await api.send(m)
                try db.deleteMutation(id: m.id)
            } catch let e as KadaiAPIError {
                if e == .unauthorized { throw e }
                if e.isPermanentRejection {
                    try db.deleteMutation(id: m.id)
                    continue
                }
                return pending.count - index
            }
        }
        return 0
    }

    /// 画面・通知の操作（提出済み・ミュートなど）。まず端末内を即更新して溜め、可能なら送る。
    /// 更新の後処理（Widget・通知の再計画）は送信の成否にかかわらず行う。
    /// `onLocalChange` は端末内を書き換えた直後（通信の前）に呼ぶ。画面はここで反映する。
    public func perform(
        _ action: MutationAction,
        assignmentId: String,
        onLocalChange: (@Sendable () async -> Void)? = nil
    ) async throws -> SyncOutcome {
        try db.enqueue(action, assignmentId: assignmentId, at: now())
        await onLocalChange?()
        await hooks.afterUpdate(try db.assignments())
        do {
            let remaining = try await flushMutations()
            if remaining > 0 { return .pendingRemains(count: remaining) }
            return .synced
        } catch {
            throw error
        }
    }
}
