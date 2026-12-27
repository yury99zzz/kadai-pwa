import AppIntents
import KadaiCore
import SwiftUI
import UIKit
import WidgetKit

/// ウィジェットの中身。アプリの確認用の画面でも同じものを描く。
struct WidgetContent {
    var summary: WidgetSummary?
    var loggedIn: Bool
    var now: Date
    var undo: WidgetUndo? = nil

    var emptyMessage: String? {
        if !loggedIn { return "アプリを開いてログインしてください" }
        if summary == nil { return "アプリを開くと表示されます" }
        return nil
    }

    /// まだ「元に戻す」を出せる間だけ
    var activeUndo: WidgetUndo? {
        guard let undo, now < undo.expiresAt else { return nil }
        return undo
    }
}

/// ウィジェットで使う色。素の赤・橙・緑は明るい地の小さい字が読みにくいので、明暗で変える。
enum WidgetTint {
    static let red = dynamic(light: Palette.dangerLight, dark: Palette.dangerDark)
    static let amber = dynamic(light: Palette.warningLight, dark: Palette.warningDark)
    static let green = dynamic(light: 0x1E7B34, dark: 0x30D158)

    private static func dynamic(light: UInt32, dark: UInt32) -> Color {
        Color(uiColor: UIColor { trait in
            let hex = trait.userInterfaceStyle == .dark ? dark : light
            return UIColor(
                red: CGFloat((hex >> 16) & 0xFF) / 255,
                green: CGFloat((hex >> 8) & 0xFF) / 255,
                blue: CGFloat(hex & 0xFF) / 255,
                alpha: 1
            )
        })
    }
}

/// タップした時の行き先
private enum WidgetLink {
    static let home = URL(string: "kadai://home")!
    static let timetable = URL(string: "kadai://timetable")!

    static func assignment(_ id: String) -> URL {
        URL(string: "kadai://assignment/\(id)") ?? home
    }
}

private struct WidgetMessage: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.caption)
            .foregroundStyle(.secondary)
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private func urgencyColor(_ due: Date?, now: Date) -> Color {
    // 色の境目は、アプリの一覧と同じもの
    switch Urgency.of(dueAt: due, now: now) {
    case .overdue, .soon: return WidgetTint.red
    case .near: return WidgetTint.amber
    case .normal, .none: return .secondary
    }
}

// MARK: - 未提出の課題

struct UpcomingWidgetView: View {
    let content: WidgetContent
    let family: WidgetFamily
    @Environment(\.dynamicTypeSize) var typeSize

    /// 大きい文字と「元に戻す」の行がある時は、出す件数を減らす
    private var limit: Int {
        var count = family == .systemLarge ? 5 : family == .systemMedium ? 3 : 2
        if typeSize >= .xLarge { count -= 1 }
        if content.activeUndo != nil { count -= 1 }
        return max(1, count)
    }

    private var items: [WidgetAssignment] {
        guard let summary = content.summary, content.loggedIn else { return [] }
        return Array(summary.assignments(at: content.now).prefix(limit))
    }

    /// 小さい方は中のリンクが使えないので、1件だけならその課題を開く
    private var url: URL {
        if family == .systemSmall, items.count == 1, let only = items.first { return WidgetLink.assignment(only.id) }
        return WidgetLink.home
    }

    var body: some View {
        main
            .widgetURL(url)
            // 枠の大きさは変わらないので、拡大はここまで
            .dynamicTypeSize(...DynamicTypeSize.xLarge)
    }

    @ViewBuilder
    private var main: some View {
        if let message = content.emptyMessage {
            WidgetMessage(text: message)
        } else if let summary = content.summary {
            list(summary)
        }
    }

    private func list(_ summary: WidgetSummary) -> some View {
        VStack(alignment: .leading, spacing: family == .systemLarge ? 8 : 4) {
            headerRow(summary)
            if items.isEmpty { emptyRow(summary) }
            ForEach(items) { row($0) }
            Spacer(minLength: 0)
            if let undo = content.activeUndo { undoRow(undo) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func headerRow(_ summary: WidgetSummary) -> some View {
        let urgent = summary.urgentCount(at: content.now)
        return HStack(alignment: .firstTextBaseline, spacing: 4) {
            Text("未提出").font(.caption.weight(.bold)).foregroundStyle(.primary)
            Text("\(summary.pendingTotal)件").font(.caption.weight(.bold)).monospacedDigit()
            Spacer(minLength: 0)
            if let note = summary.staleNote(at: content.now) {
                Text(note).font(.caption2).foregroundStyle(.secondary).monospacedDigit()
            } else if family != .systemSmall && urgent > 0 {
                Text("24時間以内 \(urgent)件").font(.caption2.weight(.semibold)).foregroundStyle(WidgetTint.red)
            }
        }
        .lineLimit(1)
        .minimumScaleFactor(0.8)
    }

    @ViewBuilder
    private func emptyRow(_ summary: WidgetSummary) -> some View {
        Spacer(minLength: 0)
        if let text = summary.hiddenPendingText {
            Text(text).font(.caption).foregroundStyle(.secondary)
        } else {
            Label("未提出の課題はありません", systemImage: "checkmark.circle.fill")
                .font(.caption)
                .foregroundStyle(WidgetTint.green)
        }
    }

    private func row(_ a: WidgetAssignment) -> some View {
        HStack(spacing: 4) {
            Button(intent: MarkAssignmentDoneIntent(assignmentId: a.id)) {
                Image(systemName: "circle")
                    .font(.system(size: 18))
                    .foregroundStyle(.primary)
                    .frame(width: 30, height: 30)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(a.title)を提出済みにする")
            Link(destination: WidgetLink.assignment(a.id)) {
                rowText(a)
            }
        }
    }

    private func rowText(_ a: WidgetAssignment) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            // 小さい方は幅がないので、題名を2行まで出す
            Text(a.title)
                .font(.caption.weight(.semibold))
                .lineLimit(family == .systemSmall ? 2 : 1)
                .multilineTextAlignment(.leading)
            HStack(spacing: 4) {
                Text(WidgetText.due(a.dueAt, now: content.now))
                    .foregroundStyle(urgencyColor(a.dueAt, now: content.now))
                    .monospacedDigit()
                if family != .systemSmall {
                    Text(a.courseName).foregroundStyle(.secondary)
                }
            }
            .font(.caption2)
            .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func undoRow(_ undo: WidgetUndo) -> some View {
        HStack(spacing: 4) {
            Text(family == .systemSmall ? "提出済み" : "提出済み：\(undo.item.title)")
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Spacer(minLength: 4)
            Button(intent: UndoAssignmentDoneIntent(assignmentId: undo.item.id)) {
                Text("元に戻す")
                    .font(.caption2.weight(.bold))
                    .padding(.horizontal, 4)
                    .padding(.vertical, 4)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(undo.item.title)を未提出に戻す")
        }
    }
}

// MARK: - 次の授業

struct NextClassWidgetView: View {
    let content: WidgetContent
    let family: WidgetFamily
    @Environment(\.dynamicTypeSize) var typeSize

    var body: some View {
        main
            .widgetURL(content.loggedIn ? WidgetLink.timetable : WidgetLink.home)
            .dynamicTypeSize(...DynamicTypeSize.xLarge)
    }

    private var staleNote: String? { content.summary?.staleNote(at: content.now) }

    @ViewBuilder
    private var main: some View {
        if let message = content.emptyMessage {
            WidgetMessage(text: message)
        } else if let summary = content.summary {
            let classes = summary.classes(at: content.now)
            if classes.isEmpty {
                WidgetMessage(text: summary.emptyClassesText(at: content.now))
            } else if family == .systemSmall, let c = classes.first {
                single(c)
            } else {
                lines(classes)
            }
        }
    }

    private func lines(_ classes: [WidgetClass]) -> some View {
        let count = (staleNote != nil || typeSize >= .xLarge) ? 2 : 3
        let shown = Array(classes.prefix(count).enumerated())
        return VStack(alignment: .leading, spacing: 8) {
            ForEach(shown, id: \.offset) { _, c in line(c) }
            Spacer(minLength: 0)
            note
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var note: some View {
        if let staleNote {
            Text(staleNote).font(.caption2).foregroundStyle(.secondary).monospacedDigit()
        }
    }

    private func when(_ c: WidgetClass) -> String {
        let day = WidgetText.date(day: c.day).map { WidgetText.dayLabel($0, now: content.now) } ?? ""
        return "\(day) \(c.periodNo)限 \(c.start)"
    }

    @ViewBuilder
    private func badges(_ c: WidgetClass) -> some View {
        if c.status == "cancelled" { badge("休講", WidgetTint.red) }
        if c.status == "makeup" { badge("補講", .primary) }
        if c.roomChanged && c.status != "cancelled" { badge("教室変更", WidgetTint.amber) }
        if c.examHint != nil { badge("試験?", Color.secondary) }
    }

    private func badge(_ text: String, _ color: Color) -> some View {
        Text(text)
            .font(.caption2.weight(.bold))
            .foregroundStyle(color)
            .padding(.horizontal, 4)
            .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 4))
    }

    private func single(_ c: WidgetClass) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(when(c)).font(.caption2.weight(.semibold)).foregroundStyle(.secondary).monospacedDigit()
            Text(c.name).font(.caption.weight(.semibold)).lineLimit(2).multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            HStack(spacing: 4) { badges(c) }
            Text(c.rooms.isEmpty ? "教室未定" : c.rooms)
                .font(.title3.weight(.bold))
                .strikethrough(c.status == "cancelled")
                .minimumScaleFactor(0.6)
                .lineLimit(2)
            note
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func line(_ c: WidgetClass) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 4) {
                Text(when(c)).font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                badges(c)
            }
            HStack(alignment: .firstTextBaseline) {
                Text(c.name).font(.caption.weight(.semibold)).lineLimit(1)
                Spacer(minLength: 4)
                Text(c.rooms.isEmpty ? "教室未定" : c.rooms)
                    .font(.subheadline.weight(.bold))
                    .strikethrough(c.status == "cancelled")
                    .lineLimit(1)
                    .minimumScaleFactor(0.6)
            }
        }
    }
}

// MARK: - ロック画面

struct LockScreenWidgetView: View {
    let content: WidgetContent
    let family: WidgetFamily

    /// ログインしていて要約がある時だけ
    private var summary: WidgetSummary? { content.emptyMessage == nil ? content.summary : nil }

    private var first: WidgetAssignment? { summary?.nextDue(at: content.now) }

    private var next: WidgetClass? { summary?.nextClass(at: content.now) }

    private func classText(_ c: WidgetClass) -> String {
        let day = WidgetText.date(day: c.day).map { WidgetText.dayLabel($0, now: content.now) } ?? ""
        return "\(day == "今日" ? "次" : day) \(c.periodNo)限 \(c.rooms)\(c.roomChanged ? "（変更）" : "")"
    }

    private var noAssignmentText: String {
        let total = summary?.pendingTotal ?? 0
        return total > 0 ? "未提出 \(total)件" : "未提出の課題なし"
    }

    private var inlineText: String {
        guard let summary else { return "アプリを開いてください" }
        switch summary.inlineItem(at: content.now) {
        case .assignment(let a): return "\(WidgetText.due(a.dueAt, now: content.now)) \(a.title)"
        case .nextClass(let c): return classText(c)
        case .empty: return noAssignmentText
        }
    }

    /// 出しているものの画面へ
    private var url: URL {
        guard let summary else { return WidgetLink.home }
        if family == .accessoryCircular { return WidgetLink.home }
        if family == .accessoryInline {
            switch summary.inlineItem(at: content.now) {
            case .assignment(let a): return WidgetLink.assignment(a.id)
            case .nextClass: return WidgetLink.timetable
            case .empty: return WidgetLink.home
            }
        }
        if let first { return WidgetLink.assignment(first.id) }
        return next == nil ? WidgetLink.home : WidgetLink.timetable
    }

    var body: some View {
        main
            .widgetURL(url)
            .dynamicTypeSize(...DynamicTypeSize.xLarge)
    }

    @ViewBuilder
    private var main: some View {
        switch family {
        case .accessoryInline:
            Text(inlineText)
        case .accessoryCircular:
            circular
        default:
            rectangular
        }
    }

    private var circular: some View {
        VStack(spacing: 0) {
            Text(summary.map { "\($0.pendingTotal)" } ?? "--").font(.title2.weight(.bold)).monospacedDigit()
            Text("未提出").font(.caption2)
        }
    }

    private var rectangular: some View {
        VStack(alignment: .leading, spacing: 1) {
            if let message = content.emptyMessage {
                Text(message).font(.caption2)
            } else {
                if let a = first {
                    Text(a.title).font(.caption.weight(.bold)).lineLimit(1)
                    Text("\(WidgetText.due(a.dueAt, now: content.now)) 締切").font(.caption2).monospacedDigit()
                } else {
                    Text(noAssignmentText).font(.caption.weight(.bold))
                }
                if let next {
                    Text(classText(next)).font(.caption2).lineLimit(1)
                } else if let note = summary?.staleNote(at: content.now) {
                    Text(note).font(.caption2).lineLimit(1)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
