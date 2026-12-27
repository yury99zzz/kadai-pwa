#if DEBUG
import SwiftUI

/// 案E「みちのり」：授業・予定・締切を 1 本の路線にする。
/// 日は下の帯を横になぞって選び、帯を上につまみ上げると月になる。
struct ProtoEView: View {
    let store: ProtoStore
    let start: ProtoScreen

    @State private var model: PEModel
    @State private var bandHeight: CGFloat = 130
    @GestureState(resetTransaction: Transaction(animation: .spring(duration: 0.4, bounce: 0.15)))
    private var pull: CGFloat = 0
    @Namespace private var space
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        self.start = start
        _model = State(initialValue: PEModel(store: store, start: start))
    }

    var body: some View {
        ZStack {
            PEColor.ground.ignoresSafeArea()
            PERouteView(model: model, space: space, bottomSpace: bandHeight)
                .accessibilityHidden(model.openID != nil || model.calendarOpen)
            panelLayer
                .accessibilityHidden(model.openID != nil)
            detailLayer
            toastLayer
        }
        .foregroundStyle(PEColor.ink)
        .onAppear { model.reduceMotion = reduceMotion }
        .onChange(of: reduceMotion) { _, value in model.reduceMotion = value }
        .onChange(of: store.command) { _, command in
            if let command { model.handle(command.action) }
        }
        .sensoryFeedback(.selection, trigger: model.selected)
        .sensoryFeedback(.success, trigger: model.doneCount)
        .sensoryFeedback(.impact(weight: .medium), trigger: model.calendarOpen)
        .sensoryFeedback(.impact(weight: .light), trigger: model.openID)
    }

    // MARK: - 帯と月

    private var panelLayer: some View {
        GeometryReader { geo in
            let full = geo.size.height
            let travel = max(full - bandHeight, 1)
            let base: CGFloat = model.calendarOpen ? 1 : 0
            let progress = min(max(base - pull / travel, 0), 1)
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                panel(progress: progress)
                    .frame(height: bandHeight + travel * progress)
            }
        }
    }

    private func panel(progress: CGFloat) -> some View {
        let shape = UnevenRoundedRectangle(topLeadingRadius: 28, topTrailingRadius: 28, style: .continuous)
        return ZStack(alignment: .top) {
            PEMonthView(model: model, space: space, pullGesture: AnyGesture(pullGesture.map { _ in () }))
                .opacity(progress)
                .allowsHitTesting(model.calendarOpen)
                .accessibilityHidden(!model.calendarOpen)
            PEBandView(model: model)
                .onGeometryChange(for: CGFloat.self) { proxy in
                    proxy.size.height
                } action: { height in
                    bandHeight = height
                }
                .simultaneousGesture(bandGesture)
                .opacity(1 - progress)
                .allowsHitTesting(!model.calendarOpen)
                .accessibilityHidden(model.calendarOpen)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .clipShape(shape)
        .background {
            ZStack {
                Color.clear.glassEffect(.regular, in: shape)
                shape.fill(PEColor.ground).opacity(progress)
            }
            .ignoresSafeArea(edges: .bottom)
        }
    }

    /// 月の見出しを下へ引いて閉じる
    private var pullGesture: some Gesture {
        DragGesture(minimumDistance: 8, coordinateSpace: .global)
            .updating($pull) { value, state, _ in state = value.translation.height }
            .onEnded { value in
                if value.predictedEndTranslation.height > 140 { model.setCalendar(false) }
            }
    }

    /// 帯：横になぞると日が動く。上に引くと月が開く
    private var bandGesture: some Gesture {
        DragGesture(minimumDistance: 12, coordinateSpace: .global)
            .updating($pull) { value, state, _ in
                let t = value.translation
                if abs(t.height) > abs(t.width) { state = t.height }
            }
            .onEnded { value in
                let t = value.translation
                if abs(t.height) > abs(t.width) && value.predictedEndTranslation.height < -100 {
                    model.setCalendar(true)
                }
            }
    }

    // MARK: - 詳細と知らせ

    @ViewBuilder
    private var detailLayer: some View {
        if let id = model.openID, let task = store.task(id) {
            PEDetailView(model: model, task: task, key: model.openKey ?? id, space: space)
                .transition(.opacity)
                .zIndex(2)
        }
    }

    private var toastLayer: some View {
        VStack {
            Spacer()
            if let toast = model.toast {
                toastView(toast)
                    .padding(.bottom, model.openID == nil ? bandHeight + 8 : 160)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
                    .task(id: toast.serial) {
                        try? await Task.sleep(for: .seconds(6))
                        if Task.isCancelled { return }
                        withAnimation(model.motion) { model.toast = nil }
                    }
            }
        }
        .zIndex(3)
    }

    private func toastView(_ toast: PEToast) -> some View {
        HStack(spacing: 12) {
            Text(toast.message).font(.subheadline.weight(.semibold))
            Button {
                model.undo()
            } label: {
                Label("取り消す", systemImage: "arrow.uturn.backward")
                    .font(.subheadline.weight(.bold))
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(PEPressStyle())
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 2)
        .glassEffect(.regular.interactive(), in: Capsule())
    }
}
#endif
