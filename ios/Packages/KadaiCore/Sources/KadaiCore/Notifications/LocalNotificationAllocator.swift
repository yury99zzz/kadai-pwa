import Foundation

public enum NotifMode: String, Codable, Sendable, Equatable {
    case serverAll = "bark_all"
    case hybrid
    case localOnly = "local_only"
}

public struct NotificationSettings: Sendable, Equatable {
    public var notify24h: Bool
    public var notify3h: Bool
    public var notify1h: Bool
    public var notifyNew: Bool
    public var quietStart: Int
    public var quietEnd: Int

    public init(
        notify24h: Bool = true, notify3h: Bool = true, notify1h: Bool = true,
        notifyNew: Bool = true, quietStart: Int = 0, quietEnd: Int = 7
    ) {
        self.notify24h = notify24h
        self.notify3h = notify3h
        self.notify1h = notify1h
        self.notifyNew = notifyNew
        self.quietStart = quietStart
        self.quietEnd = quietEnd
    }

    public init(me: MeInfo) {
        self.init(
            notify24h: me.notify24h, notify3h: me.notify3h, notify1h: me.notify1h,
            notifyNew: me.notifyNew, quietStart: me.quietStart, quietEnd: me.quietEnd
        )
    }
}

/// 端末に予約するローカル通知 1 件。UNNotificationRequest への変換はアプリ側で行う（ここは純粋な計算だけ）。
public struct PlannedNotification: Sendable, Equatable {
    public enum Kind: String, Sendable, Equatable {
        case due24h, due3h, due1h, unlock, digest, mismatch
    }

    public var id: String
    public var fireAt: Date
    public var title: String
    public var body: String
    public var kind: Kind
    /// 単一課題の通知なら課題の id（通知カテゴリ ASSIGNMENT_REMINDER の userInfo に入れる）。まとめ通知は nil。
    public var assignmentId: String?
    public var assignmentIds: [String]
    /// 集中モード中も出すか（締切まで 1 時間以内と「Canvasでは未提出」だけ）
    public var timeSensitive: Bool = false
}

/// 64 枠のローカル通知の割り当て（設計書 3.7）。`now` は引数で渡すので時刻を固定してテストできる。
public enum LocalNotificationAllocator {
    /// iOS の上限 64 件のうち、手動スヌーズ用に 4 枠を残す。
    public static let limit = 60
    /// サーバー中心の時のセーフティネットは、サーバーが即時に鳴らす分と二重にならないよう、少なくともこれだけ先にする。
    public static let serverSafetyDelay: TimeInterval = 2 * 3600

    private static let snoozePrefix = "snooze-"

    /// この計算が作った通知の ID か。再計画ではこれと、終わった課題のスヌーズだけを消す。
    public static func isManagedID(_ id: String) -> Bool {
        id.hasPrefix("due-") || id.hasPrefix("unlock-") || id.hasPrefix("digest-")
    }

    /// 予約済みの通知のうち、組み直しで消すもの。
    /// この計算が作って今の計画にないものと、提出済み・ミュートなどで要らなくなった課題のスヌーズ。
    public static func staleIDs(pending: [String], plan: [PlannedNotification], assignments: [LocalAssignment]) -> [String] {
        let keep = Set(plan.map(\.id))
        // 「Canvasでは未提出」の通知からも「30分後に再通知」できるので、その課題は残す
        let open = Set(assignments.filter { $0.status == .pending || ($0.status == .done && $0.mismatch) }.map(\.id))
        return pending.filter { id in
            if id.hasPrefix(snoozePrefix) { return !open.contains(String(id.dropFirst(snoozePrefix.count))) }
            return isManagedID(id) && !keep.contains(id)
        }
    }

    /// 締切の通知に使える枠の数
    public static func budget(pending: [String], assignments: [LocalAssignment]) -> Int {
        // iOS の上限は 64 件。残す手動スヌーズ（snooze-…）が使っている分だけ、計算の枠を減らす
        let dropped = Set(staleIDs(pending: pending, plan: [], assignments: assignments))
        let snoozes = pending.filter { $0.hasPrefix(snoozePrefix) && !dropped.contains($0) }.count
        return max(0, min(limit, 64 - snoozes))
    }

    /// 端末が通知を受け持つ範囲の終わり（サーバーへ報告する）。枠が足りて全部予約できたなら最後の締切まで（無ければ 1 週間先）、
    /// 枠が足りず打ち切ったなら最後に予約した通知の時刻まで（それより前に締切が来る課題の通知は全段階そろっている）。
    public static func horizon(plan: [PlannedNotification], assignments: [LocalAssignment], limit: Int, now: Date) -> Date {
        if plan.count >= limit, let last = plan.last { return last.fireAt }
        let dues = assignments.filter { $0.status == .pending }.compactMap(\.dueAt).filter { $0 > now }
        return dues.max() ?? now.addingTimeInterval(7 * 86_400)
    }

    /// 通知に書く締切（日本時間の「12/17 09:00」）。残り時間と違い、いつ読んでも正しい
    public static func dueText(_ date: Date) -> String {
        let c = KadaiDate.jst.dateComponents([.month, .day, .hour, .minute], from: date)
        return String(format: "%d/%d %02d:%02d", c.month ?? 0, c.day ?? 0, c.hour ?? 0, c.minute ?? 0)
    }

    private static func body(courseName: String, dueAt: Date?) -> String {
        guard let dueAt else { return courseName }
        return "\(courseName)・\(dueText(dueAt)) まで"
    }

    private static func isUrgent(at fire: Date, dueAt: Date?) -> Bool {
        guard let dueAt else { return false }
        return dueAt.timeIntervalSince(fire) <= 3600
    }

    /// 「30分後に再通知」。手動スヌーズ用に残した 4 枠を使う。締切をまたぐ時は締切の前に寄せる。
    public static func snooze(_ a: LocalAssignment, now: Date, after: TimeInterval = 30 * 60) -> PlannedNotification {
        var fire = now.addingTimeInterval(after)
        if let due = a.dueAt, due > now, fire >= due {
            fire = max(due.addingTimeInterval(-5 * 60), now.addingTimeInterval(min(60, due.timeIntervalSince(now) / 2)))
        }
        return PlannedNotification(
            id: "\(snoozePrefix)\(a.id)",
            fireAt: fire,
            title: "【再通知】\(a.title)",
            body: body(courseName: a.courseName, dueAt: a.dueAt),
            kind: .due1h,
            assignmentId: a.id,
            assignmentIds: [a.id],
            timeSensitive: isUrgent(at: fire, dueAt: a.dueAt)
        )
    }

    public static func plan(
        now: Date,
        assignments: [LocalAssignment],
        settings: NotificationSettings,
        mode: NotifMode,
        limit: Int = LocalNotificationAllocator.limit,
        serverPush: Bool = false
    ) -> [PlannedNotification] {
        var raw: [PlannedNotification] = []
        var due: [String: Date] = [:]

        for a in assignments where a.status == .pending {
            if let d = a.dueAt, d > now {
                due[a.id] = d
                let stages: [(Bool, TimeInterval, PlannedNotification.Kind, String)] = [
                    (settings.notify24h, 24 * 3600, .due24h, "あと24時間"),
                    (settings.notify3h, 3 * 3600, .due3h, "あと3時間"),
                    (settings.notify1h, 1 * 3600, .due1h, "あと1時間"),
                ]
                for (enabled, before, kind, label) in stages where enabled {
                    var fire = d.addingTimeInterval(-before)
                    var shifted = false
                    if mode == .serverAll {
                        // サーバーが即時に鳴らすので、ローカルは圏外で同期が途絶えた時だけ鳴る安全網にする。
                        // 時刻を過ぎた段階はサーバーが送った後なので、作り直さない
                        if fire <= now { continue }
                        let earliest = now.addingTimeInterval(serverSafetyDelay)
                        if fire < earliest {
                            fire = earliest
                            shifted = true
                            if fire >= d { continue }
                        }
                    }
                    // 時刻を過ぎた段階は作らない。ただし深夜に保留して朝に回す分は、朝がまだ先なら残す
                    // （残さないと、深夜や早朝にアプリを開いた時の組み直しで、予約済みの朝の通知が消える）
                    if fire <= now {
                        let heldForLater = QuietHours.isQuiet(fire, start: settings.quietStart, end: settings.quietEnd)
                            && !QuietHours.mustSendDuringQuiet(fire, dueAt: d, end: settings.quietEnd)
                            && QuietHours.endAt(fire, end: settings.quietEnd) > now
                        if !heldForLater { continue }
                    }
                    // 本来の時刻からずらした通知の題名に「あと○時間」と書くと、実際の残り時間と合わない
                    let head = shifted ? "締切が近い" : label
                    raw.append(PlannedNotification(
                        id: "due-\(a.id)-\(kind.rawValue)",
                        fireAt: fire,
                        title: "【\(head)】\(a.title)",
                        body: body(courseName: a.courseName, dueAt: d),
                        kind: kind,
                        assignmentId: a.id,
                        assignmentIds: [a.id],
                        timeSensitive: isUrgent(at: fire, dueAt: d)
                    ))
                }
            }
            // サーバーから通知が届く端末では、公開の知らせもサーバーから来るので予約しない（二重になる）
            if let u = a.unlockAt, u > now, settings.notifyNew, !serverPush {
                raw.append(PlannedNotification(
                    id: "unlock-\(a.id)",
                    fireAt: u,
                    title: "公開されました：\(a.title)",
                    body: body(courseName: a.courseName, dueAt: a.dueAt),
                    kind: .unlock,
                    assignmentId: a.id,
                    assignmentIds: [a.id]
                ))
            }
        }

        // 出したつもり：提出済みにしたのに Canvas では未提出の課題を、締切の 3 時間前に知らせる
        // サーバーから通知が届く端末では、同じ知らせがサーバーから来るので予約しない
        for a in assignments where a.status == .done && a.mismatch && !serverPush {
            guard let d = a.dueAt, d > now else { continue }
            let fire = d.addingTimeInterval(-3 * 3600)
            if fire <= now {
                // 締切の通知と同じく、朝に回した分だけは残す
                let heldForLater = QuietHours.isQuiet(fire, start: settings.quietStart, end: settings.quietEnd)
                    && !QuietHours.mustSendDuringQuiet(fire, dueAt: d, end: settings.quietEnd)
                    && QuietHours.endAt(fire, end: settings.quietEnd) > now
                if !heldForLater { continue }
            }
            due[a.id] = d
            raw.append(PlannedNotification(
                id: "due-\(a.id)-mismatch",
                fireAt: fire,
                title: "【Canvasでは未提出】\(a.title)",
                body: "\(body(courseName: a.courseName, dueAt: d))：提出できているか確認してください",
                kind: .mismatch,
                assignmentId: a.id,
                assignmentIds: [a.id],
                timeSensitive: true
            ))
        }

        // サーバー中心で同じ時刻に折り畳まれた同一課題の重複を除く
        var seen = Set<String>()
        raw = raw.filter { seen.insert("\($0.assignmentId ?? "")|\($0.fireAt.timeIntervalSince1970)").inserted }

        // 深夜保留：深夜帯に入る通知は翌朝（深夜の終わり）にまとめる。ただし締切がそれまでに来るものはそのまま
        var kept: [PlannedNotification] = []
        var held: [Date: [PlannedNotification]] = [:]
        for n in raw {
            if QuietHours.isQuiet(n.fireAt, start: settings.quietStart, end: settings.quietEnd),
               !QuietHours.mustSendDuringQuiet(n.fireAt, dueAt: n.assignmentId.flatMap { due[$0] }, end: settings.quietEnd) {
                held[QuietHours.endAt(n.fireAt, end: settings.quietEnd), default: []].append(n)
            } else {
                kept.append(n)
            }
        }
        let byId = Dictionary(assignments.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        for (at, items) in held {
            let ids = Array(Set(items.flatMap { $0.assignmentIds })).sorted()
            let mismatch = items.first { $0.kind == .mismatch }
            if ids.count == 1, let only = mismatch ?? items.min(by: { $0.fireAt < $1.fireAt }) {
                var moved = only
                moved.fireAt = at
                moved.id = "\(only.id)-held"
                let dueAt = byId[ids[0]]?.dueAt
                if let a = byId[ids[0]], only.kind == .due24h || only.kind == .due3h || only.kind == .due1h {
                    moved.title = "【締切が近い】\(a.title)"
                }
                moved.timeSensitive = only.kind == .mismatch || isUrgent(at: at, dueAt: dueAt)
                kept.append(moved)
            } else {
                kept.append(digest(at: at, ids: ids, items: items, byId: byId))
            }
        }

        kept.sort { ($0.fireAt, $0.id) < ($1.fireAt, $1.id) }
        return Array(kept.prefix(limit))
    }

    /// 深夜に保留した分のまとめ。課題名と締切を 3 件まで書く（サーバーのまとめと同じ形）
    private static func digest(
        at: Date, ids: [String], items: [PlannedNotification], byId: [String: LocalAssignment]
    ) -> PlannedNotification {
        let dueIds = Set(items.filter { $0.kind != .unlock }.flatMap { $0.assignmentIds })
        var parts: [String] = []
        if !dueIds.isEmpty { parts.append("締切が近い課題が\(dueIds.count)件") }
        if ids.count > dueIds.count { parts.append("公開された課題が\(ids.count - dueIds.count)件") }

        let ordered = ids.compactMap { byId[$0] }.sorted {
            ($0.dueAt ?? .distantFuture, $0.id) < ($1.dueAt ?? .distantFuture, $1.id)
        }
        var lines: [String] = ordered.prefix(3).map { a in
            let when = a.dueAt.map { dueText($0) } ?? "締切なし"
            return "・\(a.title)（\(when)）"
        }
        if ordered.count > 3 { lines.append("ほか\(ordered.count - 3)件") }

        return PlannedNotification(
            id: "digest-\(Int(at.timeIntervalSince1970))",
            fireAt: at,
            title: parts.joined(separator: "、") + "あります",
            body: lines.joined(separator: "\n"),
            kind: .digest,
            assignmentId: nil,
            assignmentIds: ids,
            timeSensitive: ordered.contains { dueIds.contains($0.id) && isUrgent(at: at, dueAt: $0.dueAt) }
        )
    }
}
