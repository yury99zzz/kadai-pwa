import KadaiCore
import SwiftUI
import WidgetKit

struct KadaiEntry: TimelineEntry {
    let date: Date
    let summary: WidgetSummary?
    let loggedIn: Bool
    var undo: WidgetUndo? = nil

    var content: WidgetContent { WidgetContent(summary: summary, loggedIn: loggedIn, now: date, undo: undo) }
}

/// 要約はアプリが保存したものを使い、30分より古ければここでも取りに行く。
struct KadaiProvider: TimelineProvider {
    func placeholder(in context: Context) -> KadaiEntry {
        KadaiEntry(date: Date(), summary: nil, loggedIn: true)
    }

    func getSnapshot(in context: Context, completion: @escaping (KadaiEntry) -> Void) {
        completion(KadaiEntry(date: Date(), summary: WidgetStore.load(), loggedIn: SessionStore().isLoggedIn))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<KadaiEntry>) -> Void) {
        Task {
            let session = SessionStore()
            let now = Date()
            var summary = WidgetStore.load()
            if let url = session.serverURL, session.token != nil,
               summary.map({ now.timeIntervalSince($0.generatedAt) > 1800 }) ?? true {
                let api = URLSessionKadaiAPI(baseURL: url, tokenProvider: { session.token })
                if let fresh = try? await api.fetchWidgetSummary() {
                    // 圏外で付けた提出済み・ミュートが、取り直しで戻らないように
                    summary = WidgetStore.save(fresh)
                }
            }
            if !session.isLoggedIn { summary = nil }
            // 授業の終わり・締切・日付の変わり目などで表示が切り替わるようにする
            let undo = session.isLoggedIn ? WidgetStore.recentDone(now: now) : nil
            var times = Set(summary?.boundaries(after: now).prefix(16).map { $0 } ?? [])
            if let undo { times.insert(undo.expiresAt) }
            let dates = [now] + times.sorted()
            let entries = dates.map { KadaiEntry(date: $0, summary: summary, loggedIn: session.isLoggedIn, undo: undo) }
            completion(Timeline(entries: entries, policy: .after(now.addingTimeInterval(1800))))
        }
    }
}

private struct FamilyReader<Content: View>: View {
    @Environment(\.widgetFamily) private var family
    @ViewBuilder let content: (WidgetFamily) -> Content

    var body: some View { content(family) }
}

struct UpcomingAssignmentsWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "UpcomingAssignments", provider: KadaiProvider()) { entry in
            FamilyReader { UpcomingWidgetView(content: entry.content, family: $0) }
                .containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("未提出の課題")
        .description("締切が近い順に出します。丸を押すと提出済みになります。")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge])
    }
}

struct NextClassWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "NextClass", provider: KadaiProvider()) { entry in
            FamilyReader { NextClassWidgetView(content: entry.content, family: $0) }
                .containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("次の授業と教室")
        .description("次の授業の教室を出します。教室変更と休講も分かります。")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

struct KadaiLockScreenWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "KadaiLockScreen", provider: KadaiProvider()) { entry in
            FamilyReader { LockScreenWidgetView(content: entry.content, family: $0) }
                .containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName("締切と教室")
        .description("ロック画面に、次の締切と教室を出します。")
        .supportedFamilies([.accessoryRectangular, .accessoryInline, .accessoryCircular])
    }
}
