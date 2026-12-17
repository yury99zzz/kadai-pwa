import Foundation

/// 同期の結果。
public enum SyncOutcome: Sendable, Equatable {
    /// 溜めた操作を送り終え、最新の状態を取り込んだ。
    case synced
    /// 通信できず、溜めた操作が残っている。表示が巻き戻らないよう、サーバーの状態は取り込まなかった。
    case pendingRemains(count: Int)
}

/// 同期の後に行う端末側の仕事（Widget 用スナップショット更新・Widget の再読み込み・ローカル通知の再スケジュール）。
/// UIKit / WidgetKit に依存するのでアプリ側が注入する。
public struct SyncHooks: Sendable {
    public var afterSync: @Sendable (_ assignments: [LocalAssignment], _ me: MeInfo, _ syncedAt: Date) async -> Void

    public init(afterSync: @escaping @Sendable ([LocalAssignment], MeInfo, Date) async -> Void) {
        self.afterSync = afterSync
    }

    public static let none = SyncHooks { _, _, _ in }
}

public actor SyncEngine {
    private let api: KadaiAPI
    private let db: LocalDatabase
    private let hooks: SyncHooks
    private let now: @Sendable () -> Date

    public init(api: KadaiAPI, db: LocalDatabase, hooks: SyncHooks = .none, now: @escaping @Sendable () -> Date = { Date() }) {
        self.api = api
        self.db = db
        self.hooks = hooks
        self.now = now
    }

    /// 同期の鉄則（設計書 4.2）：
    /// 1. 先に溜めた操作を作成順に送って消化する
    /// 2. 全部消化できた時だけ GET /api/ios/sync を取り込む（残っているのに取り込むと表示が巻き戻る）
    /// 3. シラバスの版が変わっていれば一括バンドルを取り直す（失敗しても同期自体は成功）
    /// 4. Widget / 通知の更新を注入された処理で行う
    public func sync(calendarStart: String? = nil, calendarEnd: String? = nil) async throws -> SyncOutcome {
        let remaining = try await flushMutations()
        if remaining > 0 { return .pendingRemains(count: remaining) }

        let response = try await api.fetchSync(calendarStart: calendarStart, calendarEnd: calendarEnd)
        try db.apply(sync: response)

        if try db.syllabusEtag() != response.syllabusEtag {
            if let bundle = try? await api.fetchSyllabusBundle(ifNoneMatch: try db.syllabusEtag()) {
                try db.replaceSyllabus(bundle)
            }
        }

        await hooks.afterSync(try db.assignments(), response.me, response.serverNow)
        return .synced
    }

    /// 溜めた操作を送る。戻り値は送れずに残った件数。
    /// 圏外などの一時的な失敗はそこで止めて残す（順序を守るため後ろの操作も送らない）。
    /// 課題が消えた等のずっと失敗する拒否は捨てて先へ進む。認証切れは呼び出し側へ投げる。
    public func flushMutations() async throws -> Int {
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

    /// 画面の操作（提出済み・ミュートなど）。まず端末内を即更新して溜め、可能なら送る。
    public func perform(_ action: MutationAction, assignmentId: String) async throws -> SyncOutcome {
        try db.enqueue(action, assignmentId: assignmentId, at: now())
        let remaining = try await flushMutations()
        if remaining > 0 { return .pendingRemains(count: remaining) }
        return .synced
    }
}
