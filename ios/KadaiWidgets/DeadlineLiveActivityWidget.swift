import ActivityKit
import WidgetKit
import SwiftUI
import KadaiCore

struct DeadlineLiveActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: DeadlineActivityAttributes.self) { context in
            // ロック画面 / 通知センター上の Live Activity バナー
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Label(context.attributes.courseName, systemImage: "clock.badge.exclamationmark")
                        .font(.caption.bold())
                        .foregroundStyle(.red)
                        .lineLimit(1)
                    Spacer()
                    Text(context.state.statusText)
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }

                HStack(alignment: .firstTextBaseline) {
                    Text(context.attributes.title)
                        .font(.headline)
                        .lineLimit(1)
                    Spacer()
                    safeCountdown(dueAt: context.attributes.dueAt)
                        .font(.title3.monospacedDigit().bold())
                        .foregroundStyle(.red)
                }
            }
            .padding(14)
            .widgetURL(URL(string: "kadai://assignment/\(context.attributes.assignmentId)"))

        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Text(context.attributes.courseName)
                        .font(.caption.bold())
                        .lineLimit(1)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    safeCountdown(dueAt: context.attributes.dueAt)
                        .font(.subheadline.monospacedDigit().bold())
                        .foregroundStyle(.red)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(context.attributes.title)
                            .font(.subheadline.bold())
                            .lineLimit(1)
                        Text(context.state.statusText)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            } compactLeading: {
                Image(systemName: "checklist")
                    .foregroundStyle(.red)
            } compactTrailing: {
                safeCountdown(dueAt: context.attributes.dueAt)
                    .font(.caption2.monospacedDigit().bold())
                    .foregroundStyle(.red)
                    .frame(maxWidth: 54)
            } minimal: {
                Image(systemName: "exclamationmark.circle.fill")
                    .foregroundStyle(.red)
            }
            .widgetURL(URL(string: "kadai://assignment/\(context.attributes.assignmentId)"))
        }
    }

    @ViewBuilder
    private func safeCountdown(dueAt: Date) -> some View {
        let now = Date()
        if dueAt > now {
            // SpringBoard 側が時刻範囲から直接レンダリングするため、通信ゼロで秒単位に減り続ける
            Text(timerInterval: now...dueAt, countsDown: true)
        } else {
            Text("0:00")
        }
    }
}
