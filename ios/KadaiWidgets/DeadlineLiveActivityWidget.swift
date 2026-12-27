import ActivityKit
import WidgetKit
import SwiftUI
import KadaiCore

struct DeadlineLiveActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: DeadlineActivityAttributes.self) { context in
            // ロック画面 / 通知センター上の Live Activity バナー
            lockScreen(context)

        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Text(context.attributes.courseName)
                        .font(.caption.bold())
                        .lineLimit(1)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    countdown(context)
                        .font(.subheadline.monospacedDigit().bold())
                        .foregroundStyle(accent(context))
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
                    .foregroundStyle(accent(context))
            } compactTrailing: {
                countdown(context)
                    .font(.caption2.monospacedDigit().bold())
                    .foregroundStyle(accent(context))
                    .frame(maxWidth: 54)
            } minimal: {
                minimal(context)
            }
            .widgetURL(URL(string: "kadai://assignment/\(context.attributes.assignmentId)"))
        }
    }

    /// 締切を過ぎた（`staleDate` を締切にしているので、アプリが動かなくても切り替わる）
    private func isOver(_ context: ActivityViewContext<DeadlineActivityAttributes>) -> Bool {
        context.isStale || context.attributes.dueAt <= Date()
    }

    private func accent(_ context: ActivityViewContext<DeadlineActivityAttributes>) -> Color {
        isOver(context) ? Color.secondary : WidgetTint.red
    }

    private func lockScreen(_ context: ActivityViewContext<DeadlineActivityAttributes>) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Label(context.attributes.courseName, systemImage: "clock.badge.exclamationmark")
                    .font(.caption.bold())
                    .foregroundStyle(accent(context))
                    .lineLimit(1)
                Spacer()
                Text(isOver(context) ? "締切を過ぎました" : context.state.statusText)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }

            HStack(alignment: .firstTextBaseline) {
                Text(context.attributes.title)
                    .font(.headline)
                    .lineLimit(1)
                Spacer()
                countdown(context)
                    .font(.title3.monospacedDigit().bold())
                    .foregroundStyle(accent(context))
            }
        }
        .padding(14)
        .widgetURL(URL(string: "kadai://assignment/\(context.attributes.assignmentId)"))
    }

    @ViewBuilder
    private func countdown(_ context: ActivityViewContext<DeadlineActivityAttributes>) -> some View {
        let now = Date()
        if !isOver(context) {
            // SpringBoard 側が時刻範囲から直接レンダリングするため、通信ゼロで秒単位に減り続ける
            Text(timerInterval: now...max(now, context.attributes.dueAt), countsDown: true)
        } else {
            Text("締切")
        }
    }

    /// 2件出ている時などの小さい丸。残り時間が輪で減っていく
    @ViewBuilder
    private func minimal(_ context: ActivityViewContext<DeadlineActivityAttributes>) -> some View {
        if isOver(context) {
            Image(systemName: "exclamationmark.circle")
                .foregroundStyle(.secondary)
                .accessibilityLabel("締切を過ぎました")
        } else {
            let due = context.attributes.dueAt
            ProgressView(timerInterval: due.addingTimeInterval(-DeadlineCountdown.autoWindow)...due, countsDown: true) {
                EmptyView()
            } currentValueLabel: {
                Image(systemName: "timer")
                    .font(.caption2)
            }
            .progressViewStyle(.circular)
            .tint(WidgetTint.red)
            .accessibilityLabel("締切まで")
        }
    }
}
