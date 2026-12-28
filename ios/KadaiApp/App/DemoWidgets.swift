import Foundation
#if DEBUG
import KadaiCore
import SwiftUI
import WidgetKit

/// ウィジェットの見た目の確認（`-kadai-widgets 1`）。本物と同じ View を、ウィジェットの大きさで並べる。
struct DemoWidgetsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var summary: WidgetSummary?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        let content = WidgetContent(summary: summary, loggedIn: true, now: Date())
        ScrollView {
            VStack(spacing: 14) {
                HStack {
                    Text("ウィジェットの確認").font(.headline)
                    Spacer()
                    Button("閉じる") { dismiss() }
                }
                HStack(spacing: 14) {
                    tile(158, 158) { UpcomingWidgetView(content: content, family: .systemSmall) }
                    tile(158, 158) { NextClassWidgetView(content: content, family: .systemSmall) }
                }
                tile(338, 158) { UpcomingWidgetView(content: content, family: .systemMedium) }
                tile(338, 158) { NextClassWidgetView(content: content, family: .systemMedium) }
                tile(338, 354) { UpcomingWidgetView(content: content, family: .systemLarge) }
                HStack(spacing: 14) {
                    tile(172, 76) { LockScreenWidgetView(content: content, family: .accessoryRectangular) }
                    tile(76, 76) { LockScreenWidgetView(content: content, family: .accessoryCircular) }
                }
                tile(338, 40) { LockScreenWidgetView(content: content, family: .accessoryInline) }
            }
            .padding(16)
        }
        .background(Color(uiColor: .systemGray5))
        .task { summary = try? await model.services.api()?.fetchWidgetSummary() }
    }

    private func tile<V: View>(_ width: CGFloat, _ height: CGFloat, @ViewBuilder _ view: () -> V) -> some View {
        view()
            .padding(height > 100 ? 16 : 6)
            .frame(width: width, height: height)
            .background(Color(uiColor: .systemBackground), in: RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}

#endif

extension DemoServer {
    static func widgetRespond(path: String) -> Any? {
        guard path.hasSuffix("/api/ios/widget-summary") else { return nil }
        let iso = ISO8601DateFormatter()
        func later(_ hours: Double) -> String { iso.string(from: Date().addingTimeInterval(hours * 3600)) }
        let dayFormat = DateFormatter()
        dayFormat.calendar = Calendar(identifier: .gregorian)
        dayFormat.locale = Locale(identifier: "en_US_POSIX")
        dayFormat.timeZone = TimeZone(identifier: "Asia/Tokyo")
        dayFormat.dateFormat = "yyyy-MM-dd"
        let tomorrow = dayFormat.string(from: Date().addingTimeInterval(86_400))
        func item(_ id: Int, _ title: String, _ course: String, _ hours: Double) -> [String: Any] {
            ["id": "assignment:\(id)", "title": title, "course_name": course, "due_at": later(hours), "urgency": "normal"]
        }
        func lesson(_ period: Int, _ start: String, _ end: String, _ name: String, _ rooms: String, _ status: String, _ changed: Bool) -> [String: Any] {
            ["day": tomorrow, "period_no": period, "start": start, "end": end, "course_id": 101, "name": name,
             "rooms": rooms, "status": status, "room_changed": changed]
        }
        return [
            "generated_at": later(0), "pending_total": 7, "urgent_count_24h": 2,
            "upcoming_assignments": [
                item(1, "第13回 授業内演習", "構造力学及び演習Ⅱ(4Q)", 2),
                item(2, "第6回 小テスト", "測量学(4Q)", 20),
                item(3, "トラバース計算レポート", "測量学(4Q)", 50),
                item(4, "Unit 8 Speaking", "英語コミュニケーション(4Q)", 120),
                item(5, "期末レポート", "構造力学及び演習Ⅱ(4Q)", 300),
            ],
            "today_status": "class", "today_label": "授業あり（4Q）",
            "upcoming_classes": [
                lesson(1, "09:00", "10:40", "測量学", "5号館201", "normal", false),
                lesson(3, "13:25", "15:05", "構造力学及び演習Ⅱ", "39号館202", "normal", true),
                lesson(5, "17:15", "18:55", "英語コミュニケーション", "7号館402", "cancelled", false),
            ],
        ] as [String: Any]
    }
}
