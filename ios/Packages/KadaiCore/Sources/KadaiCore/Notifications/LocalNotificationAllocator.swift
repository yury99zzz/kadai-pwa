import Foundation

public enum NotifMode: String, Codable, Sendable, Equatable {
    case barkAll = "bark_all"
    case hybrid
    case localOnly = "local_only"
}

public struct NotificationSettings: Sendable, Equatable {
    public var notify24h: Bool
    public var notify3h: Bool
    public var notify1h: Bool
    public var quietStart: Int
    public var quietEnd: Int

    public init(notify24h: Bool = true, notify3h: Bool = true, notify1h: Bool = true, quietStart: Int = 0, quietEnd: Int = 7) {
        self.notify24h = notify24h
        self.notify3h = notify3h
        self.notify1h = notify1h
        self.quietStart = quietStart
        self.quietEnd = quietEnd
    }

    public init(me: MeInfo) {
        self.init(notify24h: me.notify24h, notify3h: me.notify3h, notify1h: me.notify1h, quietStart: me.quietStart, quietEnd: me.quietEnd)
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
}

/// 64 枠のローカル通知の割り当て（設計書 3.7）。`now` は引数で渡すので時刻を固定してテストできる。
public enum LocalNotificationAllocator {
    /// iOS の上限 64 件のうち、手動スヌーズ用に 4 枠を残す。
    public static let limit = 60
    /// bark_all の時のセーフティネットは、Bark が即時に鳴らす分と二重にならないよう、少なくともこれだけ先にする。
    public static let barkSafetyDelay: TimeInterval = 2 * 3600

    /// この計算が作った通知の ID か。再計画ではこれだけを消す（ユーザーのスヌーズ通知 "snooze-…" は消さない）。
    public static func isManagedID(_ id: String) -> Bool {
        id.hasPrefix("due-") || id.hasPrefix("unlock-") || id.hasPrefix("digest-")
    }

    /// 「30分後に再通知」。手動スヌーズ用に残した 4 枠を使う。
    public static func snooze(_ a: LocalAssignment, now: Date, after: TimeInterval = 30 * 60) -> PlannedNotification {
        PlannedNotification(
            id: "snooze-\(a.id)",
            fireAt: now.addingTimeInterval(after),
            title: "【再通知】\(a.title)",
            body: a.courseName,
            kind: .due1h,
            assignmentId: a.id,
            assignmentIds: [a.id]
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
                    if mode == .barkAll {
                        // Bark が即時に鳴らすので、ローカルは圏外で同期が途絶えた時だけ鳴る安全網にする
                        fire = max(fire, now.addingTimeInterval(barkSafetyDelay))
                        if fire >= d { continue }
                    }
                    // 時刻を過ぎた段階は作らない。ただし深夜に保留して朝に回す分は、朝がまだ先なら残す
                    // （残さないと、深夜や早朝にアプリを開いた時の組み直しで、予約済みの朝の通知が消える）
                    if fire <= now {
                        let heldForLater = QuietHours.isQuiet(fire, start: settings.quietStart, end: settings.quietEnd)
                            && !QuietHours.mustSendDuringQuiet(fire, dueAt: d, end: settings.quietEnd)
                            && QuietHours.endAt(fire, end: settings.quietEnd) > now
                        if !heldForLater { continue }
                    }
                    raw.append(PlannedNotification(
                        id: "due-\(a.id)-\(kind.rawValue)",
                        fireAt: fire,
                        title: "【\(label)】\(a.title)",
                        body: a.courseName,
                        kind: kind,
                        assignmentId: a.id,
                        assignmentIds: [a.id]
                    ))
                }
            }
            if let u = a.unlockAt, u > now {
                raw.append(PlannedNotification(
                    id: "unlock-\(a.id)",
                    fireAt: u,
                    title: "公開されました：\(a.title)",
                    body: a.courseName,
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
                body: "\(a.courseName)：提出できているか確認してください",
                kind: .mismatch,
                assignmentId: a.id,
                assignmentIds: [a.id]
            ))
        }

        // bark_all で同じ時刻に折り畳まれた同一課題の重複を除く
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
        for (at, items) in held {
            let ids = Array(Set(items.flatMap { $0.assignmentIds })).sorted()
            if ids.count == 1, let only = items.min(by: { $0.fireAt < $1.fireAt }) {
                var moved = only
                moved.fireAt = at
                moved.id = "\(only.id)-held"
                kept.append(moved)
            } else {
                kept.append(PlannedNotification(
                    id: "digest-\(Int(at.timeIntervalSince1970))",
                    fireAt: at,
                    title: "締切が近い課題が\(ids.count)件あります",
                    body: "アプリで確認してください",
                    kind: .digest,
                    assignmentId: nil,
                    assignmentIds: ids
                ))
            }
        }

        kept.sort { ($0.fireAt, $0.id) < ($1.fireAt, $1.id) }
        return Array(kept.prefix(limit))
    }
}
