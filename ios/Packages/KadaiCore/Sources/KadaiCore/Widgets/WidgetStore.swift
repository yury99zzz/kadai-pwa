import Foundation

/// ウィジェットに出す要約の保存。アプリとウィジェットの両方から読めるよう、共有の Keychain に置く。
public enum WidgetStore {
    static let key = "widget_summary_zlib"

    public static func load(_ storage: SharedStorage = .shared) -> WidgetSummary? {
        storage.getCompressedCodable(WidgetSummary.self, forKey: key)
    }

    static let hiddenKey = "widget_hidden_ids"

    /// まだサーバーに送れていない提出済み・ミュートの課題は、外して保存する。戻り値は保存した内容
    @discardableResult
    public static func save(_ summary: WidgetSummary, _ storage: SharedStorage = .shared, now: Date = Date()) -> WidgetSummary {
        let visible = summary.removing(hidden(storage), now: now)
        try? storage.setCompressedCodable(visible, forKey: key)
        return visible
    }

    public static func clear(_ storage: SharedStorage = .shared) {
        storage.removeValue(forKey: key)
        storage.removeValue(forKey: hiddenKey)
        storage.removeValue(forKey: undoKey)
    }

    static let undoKey = "widget_recent_done"

    /// ウィジェットの丸を押した課題を控える（しばらく「元に戻す」を出すため）
    public static func rememberDone(_ item: WidgetAssignment, _ storage: SharedStorage = .shared, now: Date = Date()) {
        try? storage.setCompressedCodable(WidgetUndo(item: item, at: now), forKey: undoKey)
    }

    public static func forgetDone(_ storage: SharedStorage = .shared) {
        storage.removeValue(forKey: undoKey)
    }

    /// 「元に戻す」を出せる課題。時間がたった・一覧に戻っている（アプリで戻した）時は nil
    public static func recentDone(_ storage: SharedStorage = .shared, now: Date = Date()) -> WidgetUndo? {
        guard let undo = storage.getCompressedCodable(WidgetUndo.self, forKey: undoKey), now < undo.expiresAt else { return nil }
        if load(storage)?.upcomingAssignments.contains(where: { $0.id == undo.item.id }) == true { return nil }
        return undo
    }

    /// 「元に戻す」を押した。控えておいた課題を要約に戻す（取り直しで既に戻っていれば何もしない）
    public static func restoreDone(id: String, _ storage: SharedStorage = .shared, now: Date = Date()) {
        guard let undo = storage.getCompressedCodable(WidgetUndo.self, forKey: undoKey), undo.item.id == id else { return }
        forgetDone(storage)
        guard let summary = load(storage) else { return }
        try? storage.setCompressedCodable(summary.restoring(undo.item, now: now), forKey: key)
    }

    /// 端末で提出済み・ミュートにした課題を、保存してある要約から外す。外した時は true
    @discardableResult
    public static func remove(ids: Set<String>, _ storage: SharedStorage = .shared, now: Date = Date()) -> Bool {
        guard let summary = load(storage), summary.upcomingAssignments.contains(where: { ids.contains($0.id) }) else { return false }
        save(summary.removing(ids, now: now), storage, now: now)
        return true
    }

    /// 未送信の操作のうち、最後の操作が提出済み・ミュートの課題
    public static func hiddenIDs(from mutations: [PendingMutation]) -> Set<String> {
        var out: Set<String> = []
        for m in mutations {
            switch m.action {
            case .done, .mute: out.insert(m.assignmentId)
            case .undone, .unmute: out.remove(m.assignmentId)
            }
        }
        return out
    }

    /// ウィジェットが自分で取り直した要約にも効くように、共有の置き場に控える
    public static func setHidden(_ ids: Set<String>, _ storage: SharedStorage = .shared) {
        if ids.isEmpty {
            storage.removeValue(forKey: hiddenKey)
        } else {
            try? storage.setCompressedCodable(ids.sorted(), forKey: hiddenKey)
        }
    }

    static func hidden(_ storage: SharedStorage) -> Set<String> {
        Set(storage.getCompressedCodable([String].self, forKey: hiddenKey) ?? [])
    }
}

extension WidgetAssignment: Identifiable {}

extension WidgetSummary {
    public func removing(_ ids: Set<String>, now: Date) -> WidgetSummary {
        var out = self
        let gone = upcomingAssignments.filter { ids.contains($0.id) }
        out.upcomingAssignments.removeAll { ids.contains($0.id) }
        out.pendingTotal = max(0, pendingTotal - gone.count)
        out.urgentCount24h = max(0, urgentCount24h - gone.filter { WidgetText.isWithinDay($0.dueAt, now: now) }.count)
        return out
    }

    /// その時刻に出す課題（締切を6時間より前に過ぎたものは出さない）
    public func assignments(at now: Date) -> [WidgetAssignment] {
        upcomingAssignments.filter { a in a.dueAt.map { $0 > now.addingTimeInterval(-6 * 3600) } ?? true }
    }

    /// その時刻より後に終わる授業（今の授業と、これからの授業）
    public func classes(at now: Date) -> [WidgetClass] {
        upcomingClasses.filter { c in WidgetText.date(day: c.day, time: c.end).map { $0 > now } ?? false }
    }

    /// 次に行く教室（休講は飛ばす）
    public func nextClass(at now: Date) -> WidgetClass? {
        classes(at: now).first { $0.status != "cancelled" }
    }

    /// 表示が変わる時刻。授業の終わり、締切とその24時間前・72時間前（色と件数）・6時間後（一覧から外す）、
    /// 日付の変わり目（「明日」→「今日」）、情報が古くなる時刻。この先 `within` 秒の分
    public func boundaries(after now: Date, within: TimeInterval = 24 * 3600) -> [Date] {
        var times = upcomingClasses.compactMap { WidgetText.date(day: $0.day, time: $0.end) }
        for due in upcomingAssignments.compactMap(\.dueAt) {
            times += [-72, -24, 0, 6].map { due.addingTimeInterval(Double($0) * 3600) }
        }
        if let midnight = KadaiDate.jst.date(byAdding: .day, value: 1, to: KadaiDate.jst.startOfDay(for: now)) {
            times.append(midnight)
        }
        times.append(generatedAt.addingTimeInterval(Self.staleAfter))
        return Set(times).filter { $0 > now && $0 < now.addingTimeInterval(within) }.sorted()
    }

    /// 外した課題を、締切の順の位置に戻す
    public func restoring(_ item: WidgetAssignment, now: Date) -> WidgetSummary {
        guard !upcomingAssignments.contains(where: { $0.id == item.id }) else { return self }
        var out = self
        let due = item.dueAt ?? .distantFuture
        let index = out.upcomingAssignments.firstIndex { ($0.dueAt ?? .distantFuture) > due } ?? out.upcomingAssignments.count
        out.upcomingAssignments.insert(item, at: index)
        out.pendingTotal += 1
        if WidgetText.isWithinDay(item.dueAt, now: now) { out.urgentCount24h += 1 }
        return out
    }
}

/// ウィジェットで提出済みにした直後の控え
public struct WidgetUndo: Codable, Sendable, Equatable {
    public static let lifetime: TimeInterval = 5 * 60

    public var item: WidgetAssignment
    public var at: Date

    public init(item: WidgetAssignment, at: Date) {
        self.item = item
        self.at = at
    }

    public var expiresAt: Date { at.addingTimeInterval(Self.lifetime) }
}

public enum WidgetText {
    public static func isWithinDay(_ due: Date?, now: Date) -> Bool {
        guard let due else { return false }
        let rem = due.timeIntervalSince(now)
        return rem > 0 && rem <= 24 * 3600
    }

    /// 「2026-12-27」と「17:00」を日本時間の時刻にする
    public static func date(day: String, time: String = "00:00") -> Date? {
        let d = day.split(separator: "-").compactMap { Int($0) }
        let t = time.split(separator: ":").compactMap { Int($0) }
        guard d.count == 3, t.count >= 2 else { return nil }
        return KadaiDate.jst.date(from: DateComponents(year: d[0], month: d[1], day: d[2], hour: t[0], minute: t[1]))
    }

    /// 「今日」「明日」「12/30(水)」
    public static func dayLabel(_ date: Date, now: Date) -> String {
        let cal = KadaiDate.jst
        let days = cal.dateComponents([.day], from: cal.startOfDay(for: now), to: cal.startOfDay(for: date)).day ?? 0
        if days == 0 { return "今日" }
        if days == 1 { return "明日" }
        let p = JSTFormat.dueParts(date)
        return "\(p.date)(\(p.weekday))"
    }

    /// 締切。時間がたっても古くならないように、残り時間ではなく日時で出す
    public static func due(_ due: Date?, now: Date) -> String {
        guard let due else { return "締切なし" }
        if due <= now { return "締切を過ぎています" }
        return "\(dayLabel(due, now: now)) \(JSTFormat.dueParts(due).time)"
    }
}
