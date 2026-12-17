import WidgetKit
import SwiftUI
import KadaiCore

struct PrototypeWidgetEntry: TimelineEntry {
    let date: Date
    let snapshot: WidgetPreviewSnapshot
    let hasSharedData: Bool
}

struct PrototypeWidgetProvider: TimelineProvider {
    func placeholder(in context: Context) -> PrototypeWidgetEntry {
        PrototypeWidgetEntry(date: Date(), snapshot: .sample(), hasSharedData: true)
    }

    func getSnapshot(in context: Context, completion: @escaping (PrototypeWidgetEntry) -> Void) {
        completion(loadEntry())
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<PrototypeWidgetEntry>) -> Void) {
        let entry = loadEntry()
        let nextUpdate = Calendar.current.date(byAdding: .minute, value: 30, to: Date()) ?? Date().addingTimeInterval(1800)
        completion(Timeline(entries: [entry], policy: .after(nextUpdate)))
    }

    private func loadEntry() -> PrototypeWidgetEntry {
        let now = Date()
        if let saved = SharedStorage.shared.getCompressedCodable(
            WidgetPreviewSnapshot.self,
            forKey: SharedStorage.Keys.widgetSnapshot
        ) {
            return PrototypeWidgetEntry(date: now, snapshot: saved, hasSharedData: true)
        }
        let fallback = WidgetPreviewSnapshot(
            updatedAt: now,
            nextClassText: "アプリを開いて同期してください",
            items: [],
            note: "Keychain 未初期化"
        )
        return PrototypeWidgetEntry(date: now, snapshot: fallback, hasSharedData: false)
    }
}

struct KadaiPrototypeWidgetEntryView: View {
    var entry: PrototypeWidgetEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        switch family {
        case .accessoryRectangular:
            accessoryView
        default:
            homeWidgetView
        }
    }

    private var accessoryView: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(entry.snapshot.nextClassText)
                .font(.caption2.bold())
                .lineLimit(1)
            if let first = entry.snapshot.items.first(where: { !$0.isDone }) {
                Text(first.title)
                    .font(.caption2)
                    .lineLimit(1)
                countdownText(dueAt: first.dueAt)
                    .font(.caption2.monospacedDigit())
            } else {
                Text("未提出の課題なし")
                    .font(.caption2)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var homeWidgetView: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Image(systemName: "checklist")
                    .foregroundStyle(.blue)
                Text(entry.hasSharedData ? "課題リマインダー" : "未同期")
                    .font(.caption.bold())
                Spacer()
            }

            Text(entry.snapshot.note)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(1)

            if let first = entry.snapshot.items.first(where: { !$0.isDone }) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(first.courseName)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    Text(first.title)
                        .font(.subheadline.bold())
                        .lineLimit(1)
                    countdownText(dueAt: first.dueAt)
                        .font(.caption.monospacedDigit().bold())
                        .foregroundStyle(.red)
                }
            } else {
                Text("未提出の課題はありません")
                    .font(.subheadline.bold())
                    .foregroundStyle(.green)
            }

            Spacer(minLength: 0)

            if family != .systemSmall {
                Text("次: \(entry.snapshot.nextClassText)")
                    .font(.caption2)
                    .foregroundStyle(.blue)
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(URL(string: "kadai://home"))
    }

    @ViewBuilder
    private func countdownText(dueAt: Date) -> some View {
        let now = Date()
        if dueAt > now {
            Text(timerInterval: now...dueAt, countsDown: true)
        } else {
            Text("締切経過")
        }
    }
}

struct KadaiPrototypeWidget: Widget {
    let kind: String = "KadaiPrototypeWidget"

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: kind, provider: PrototypeWidgetProvider()) { entry in
            KadaiPrototypeWidgetEntryView(entry: entry)
                .containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("課題と次の教室")
        .description("未提出の直近課題と次の授業教室を表示します。")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryRectangular])
    }
}
