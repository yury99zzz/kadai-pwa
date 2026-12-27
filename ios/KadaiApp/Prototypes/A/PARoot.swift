#if DEBUG
import SwiftUI

/// 案 A「締切の空」：締切が近づくほど色が変わるカードが、そのまま詳細の画面に広がる。
struct ProtoAView: View {
    let store: ProtoStore
    let start: ProtoScreen
    @State private var model: PAModel
    @Namespace private var accessorySpace

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        self.start = start
        _model = State(initialValue: PAModel(store: store, start: start))
    }

    var body: some View {
        @Bindable var model = model
        TabView(selection: $model.tab) {
            Tab("課題", systemImage: "checklist", value: PATab.tasks) {
                PAListScreen(model: model)
            }
            Tab("カレンダー", systemImage: "calendar", value: PATab.calendar) {
                PACalendarScreen(model: model)
            }
        }
        .tabBarMinimizeBehavior(.onScrollDown)
        .tabViewBottomAccessory {
            PANextAccessory(model: model, namespace: accessorySpace)
        }
        .sheet(item: $model.sheet) { item in
            NavigationStack {
                PADetailScreen(model: model, taskID: item.id, showsClose: true)
            }
            .modifier(PAZoom(id: "accessory", namespace: accessorySpace))
        }
        .sensoryFeedback(.success, trigger: model.successCount)
        .sensoryFeedback(.selection, trigger: model.filter)
        .sensoryFeedback(.selection, trigger: model.dayOffset)
        .onChange(of: store.command) { _, command in
            if let command { model.handle(command.action) }
        }
    }
}

/// タブバーの上に常にある「次の締切」。ミュージックのミニプレーヤーの位置づけ
struct PANextAccessory: View {
    let model: PAModel
    let namespace: Namespace.ID
    @Environment(\.tabViewBottomAccessoryPlacement) private var placement

    var body: some View {
        if let task = model.store.next {
            Button {
                model.sheet = PASheetItem(id: task.id)
            } label: {
                label(task)
            }
            .buttonStyle(PAPressStyle())
            .matchedTransitionSource(id: "accessory", in: namespace)
            .accessibilityLabel("次の締切、\(task.title)、\(model.store.remainingText(task))")
        } else {
            Label("締切の近い課題はありません", systemImage: "checkmark.circle")
                .font(.subheadline)
        }
    }

    private func label(_ task: ProtoTask) -> some View {
        HStack(spacing: 10) {
            Gauge(value: model.store.pressure(task)) {
                Image(systemName: "flame.fill")
            }
            .gaugeStyle(.accessoryCircularCapacity)
            .tint(.orange)
            .scaleEffect(0.45)
            .frame(width: 30, height: 30)
            Text(task.title)
                .font(.subheadline.weight(.semibold))
                .lineLimit(1)
            Spacer(minLength: 4)
            if placement != .inline {
                Text(model.store.remainingText(task))
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .fixedSize()
            }
        }
        .padding(.horizontal, 14)
        .frame(maxWidth: .infinity, minHeight: 44)
        .contentShape(Rectangle())
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }
}
#endif
