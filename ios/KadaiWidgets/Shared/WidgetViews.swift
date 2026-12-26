import AppIntents
import KadaiCore
import SwiftUI
import WidgetKit

/// ウィジェットの中身。アプリの確認用の画面でも同じものを描く。
struct WidgetContent {
    var summary: WidgetSummary?
    var loggedIn: Bool
    var now: Date

    var emptyMessage: String? {
        if !loggedIn { return "アプリを開いてログインしてください" }
        if summary == nil { return "アプリを開くと表示されます" }
        return nil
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
    guard let due else { return .secondary }
    let rem = due.timeIntervalSince(now)
    if rem <= 24 * 3600 { return .red }
    if rem <= 72 * 3600 { return .orange }
    return .secondary
}

private func assignmentURL(_ id: String) -> URL {
    URL(string: "kadai://assignment/\(id)") ?? URL(string: "kadai://home")!
}

// MARK: - 未提出の課題

struct UpcomingWidgetView: View {
    let content: WidgetContent
    let family: WidgetFamily

    private var limit: Int { family == .systemLarge ? 5 : family == .systemMedium ? 3 : 2 }

    var body: some View {
        if let message = content.emptyMessage {
            WidgetMessage(text: message)
        } else if let summary = content.summary {
            VStack(alignment: .leading, spacing: family == .systemLarge ? 10 : 6) {
                HStack(alignment: .firstTextBaseline, spacing: 4) {
                    Text("未提出").font(.caption.weight(.bold)).foregroundStyle(.primary)
                    Text("\(summary.pendingTotal)件").font(.caption.weight(.bold)).monospacedDigit()
                    Spacer(minLength: 0)
                    if family != .systemSmall && summary.urgentCount24h > 0 {
                        Text("24時間以内 \(summary.urgentCount24h)件").font(.caption2.weight(.semibold)).foregroundStyle(.red)
                    }
                }
                let items = Array(summary.assignments(at: content.now).prefix(limit))
                if items.isEmpty {
                    Spacer(minLength: 0)
                    Label("未提出の課題はありません", systemImage: "checkmark.circle.fill")
                        .font(.caption)
                        .foregroundStyle(.green)
                }
                ForEach(items) { row($0) }
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    private func row(_ a: WidgetAssignment) -> some View {
        HStack(spacing: 8) {
            Button(intent: MarkAssignmentDoneIntent(assignmentId: a.id)) {
                Image(systemName: "circle")
                    .font(.system(size: 18))
                    .foregroundStyle(.primary)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("\(a.title)を提出済みにする")
            Link(destination: assignmentURL(a.id)) {
                VStack(alignment: .leading, spacing: 0) {
                    // 小さい方は幅がないので、題名を2行まで出す
                    Text(a.title).font(.caption.weight(.semibold)).lineLimit(family == .systemSmall ? 2 : 1)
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
        }
    }
}

// MARK: - 次の授業

struct NextClassWidgetView: View {
    let content: WidgetContent
    let family: WidgetFamily

    var body: some View {
        if let message = content.emptyMessage {
            WidgetMessage(text: message)
        } else if let summary = content.summary {
            let classes = summary.classes(at: content.now)
            if classes.isEmpty {
                WidgetMessage(text: summary.todayLabel.map { "\($0)\nこの先の授業はありません" } ?? "今日と明日の授業はありません")
            } else if family == .systemSmall, let c = classes.first {
                single(c)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(Array(classes.prefix(3).enumerated()), id: \.offset) { _, c in line(c) }
                    Spacer(minLength: 0)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private func when(_ c: WidgetClass) -> String {
        let day = WidgetText.date(day: c.day).map { WidgetText.dayLabel($0, now: content.now) } ?? ""
        return "\(day) \(c.periodNo)限 \(c.start)"
    }

    @ViewBuilder
    private func badges(_ c: WidgetClass) -> some View {
        if c.status == "cancelled" { badge("休講", .red) }
        if c.status == "makeup" { badge("補講", .primary) }
        if c.roomChanged && c.status != "cancelled" { badge("教室変更", .orange) }
        if c.examHint != nil { badge("試験?", .orange) }
    }

    private func badge(_ text: String, _ color: Color) -> some View {
        Text(text)
            .font(.caption2.weight(.bold))
            .foregroundStyle(color)
            .padding(.horizontal, 4)
            .background(color.opacity(0.18), in: RoundedRectangle(cornerRadius: 4))
    }

    private func single(_ c: WidgetClass) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(when(c)).font(.caption2.weight(.semibold)).foregroundStyle(.secondary).monospacedDigit()
            Text(c.name).font(.caption.weight(.semibold)).lineLimit(2)
            Spacer(minLength: 0)
            HStack(spacing: 4) { badges(c) }
            Text(c.rooms.isEmpty ? "教室未定" : c.rooms)
                .font(.title3.weight(.bold))
                .strikethrough(c.status == "cancelled")
                .minimumScaleFactor(0.6)
                .lineLimit(2)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(URL(string: "kadai://timetable"))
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

    private var first: WidgetAssignment? { content.summary?.assignments(at: content.now).first { $0.dueAt != nil } }

    private var nextClassText: String? {
        guard let c = content.summary?.nextClass(at: content.now) else { return nil }
        let day = WidgetText.date(day: c.day).map { WidgetText.dayLabel($0, now: content.now) } ?? ""
        return "\(day == "今日" ? "次" : day) \(c.periodNo)限 \(c.rooms)\(c.roomChanged ? "（変更）" : "")"
    }

    var body: some View {
        switch family {
        case .accessoryInline:
            Text(nextClassText ?? first.map { "\(WidgetText.due($0.dueAt, now: content.now)) \($0.title)" } ?? "未提出の課題なし")
        case .accessoryCircular:
            VStack(spacing: 0) {
                Text("\(content.summary?.pendingTotal ?? 0)").font(.title2.weight(.bold)).monospacedDigit()
                Text("未提出").font(.system(size: 9))
            }
        default:
            VStack(alignment: .leading, spacing: 1) {
                if let message = content.emptyMessage {
                    Text(message).font(.caption2)
                } else {
                    if let a = first {
                        Text(a.title).font(.caption.weight(.bold)).lineLimit(1)
                        Text("\(WidgetText.due(a.dueAt, now: content.now)) 締切").font(.caption2).monospacedDigit()
                    } else {
                        Text("未提出の課題なし").font(.caption.weight(.bold))
                    }
                    if let next = nextClassText {
                        Text(next).font(.caption2).lineLimit(1)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
