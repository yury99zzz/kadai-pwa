import Foundation

/// ウィジェットに何を出すかの判断。時刻は引数でもらう（テストのため）。
extension WidgetSummary {
    /// これより前に取った内容は、いつの情報かを添える（30分ごとに取り直すので、超えるのは失敗が続いた時）
    public static let staleAfter: TimeInterval = 3 * 3600

    /// 「10:00時点」「12/26 10:00時点」。新しければ nil
    public func staleNote(at now: Date) -> String? {
        guard now.timeIntervalSince(generatedAt) >= Self.staleAfter else { return nil }
        let p = JSTFormat.dueParts(generatedAt)
        return KadaiDate.jst.isDate(generatedAt, inSameDayAs: now) ? "\(p.time)時点" : "\(p.date) \(p.time)時点"
    }

    /// その時刻の「24時間以内」の件数
    public func urgentCount(at now: Date) -> Int {
        func within(_ time: Date) -> Int {
            upcomingAssignments.filter { WidgetText.isWithinDay($0.dueAt, now: time) }.count
        }
        // 全部が一覧にあれば数え直せる。そうでなければ、サーバーの件数に一覧の中の増減を足す
        if pendingTotal <= upcomingAssignments.count { return within(now) }
        return max(within(now), urgentCount24h + within(now) - within(generatedAt))
    }

    /// 一覧に出すものがないのに未提出が残っている時の文。本当に無ければ nil
    public var hiddenPendingText: String? {
        pendingTotal > 0 ? "未提出 \(pendingTotal)件\nアプリで確認してください" : nil
    }

    /// 出す授業がない時の文。授業は生成した日とその翌日の分だけなので、それより後は断定しない
    public func emptyClassesText(at now: Date) -> String {
        let cal = KadaiDate.jst
        let days = cal.dateComponents(
            [.day], from: cal.startOfDay(for: generatedAt), to: cal.startOfDay(for: now)
        ).day ?? 0
        if days <= 0 {
            return todayLabel.map { "\($0)\nこの先の授業はありません" } ?? "今日と明日の授業はありません"
        }
        if days == 1 { return "今日はこの先の授業はありません" }
        return "授業の情報が古くなっています\nアプリを開いてください"
    }

    /// ロック画面に出す締切：これから来るものを先に。無ければ過ぎたばかりのもの
    public func nextDue(at now: Date) -> WidgetAssignment? {
        let dated = assignments(at: now).filter { $0.dueAt != nil }
        return dated.first { ($0.dueAt ?? now) > now } ?? dated.first
    }

    /// 1行しかないロック画面の表示：24時間以内の締切 → 次の授業 → その先の締切
    public func inlineItem(at now: Date) -> WidgetInlineItem {
        let due = nextDue(at: now)
        if let due, WidgetText.isWithinDay(due.dueAt, now: now) { return .assignment(due) }
        if let next = nextClass(at: now) { return .nextClass(next) }
        if let due { return .assignment(due) }
        return .empty
    }
}

public enum WidgetInlineItem: Equatable {
    case assignment(WidgetAssignment)
    case nextClass(WidgetClass)
    case empty
}
