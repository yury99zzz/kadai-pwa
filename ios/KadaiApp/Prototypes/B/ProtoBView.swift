#if DEBUG
import SwiftUI

/// 案B「朱入れ」：紙と墨の高級ミニマル
struct ProtoBView: View {
    let store: ProtoStore
    let start: ProtoScreen
    @State private var model: PBModel
    @Namespace private var zoom
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(store: ProtoStore, start: ProtoScreen) {
        self.store = store
        self.start = start
        var path: [PBRoute] = []
        if start == .detail, let id = store.next?.id {
            path = [PBRoute(taskID: id, source: "list-\(id)")]
        }
        let tab: PBTab = start == .calendar ? .calendar : .list
        _model = State(initialValue: PBModel(tab: tab, path: path))
    }

    var body: some View {
        @Bindable var model = model
        NavigationStack(path: $model.path) {
            home
                .toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: PBRoute.self) { route in
                    destination(route)
                }
        }
        .tint(PBTheme.ai)
        .overlay(alignment: .bottom) { toast }
        .overlay { finder }
        .sensoryFeedback(.success, trigger: model.doneTick)
        .sensoryFeedback(.selection, trigger: model.softTick)
        .onAppear { model.reduceMotion = reduceMotion }
        .onChange(of: reduceMotion) { _, value in model.reduceMotion = value }
        .onChange(of: store.command) { _, command in
            if let command { run(command.action) }
        }
    }

    private var home: some View {
        ZStack {
            PBTheme.paper.ignoresSafeArea()
            page(.list) {
                PBListView(store: store, model: model, zoom: zoom)
            }
            page(.calendar) {
                PBCalendarView(store: store, model: model, zoom: zoom)
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            PBDock(model: model)
        }
    }

    /// 2 枚の紙を横に並べて入れ替える（中の位置は保つ）
    private func page<Content: View>(_ tab: PBTab, @ViewBuilder content: () -> Content) -> some View {
        let shown = model.tab == tab
        let side: CGFloat = tab == .list ? -36 : 36
        let shift: CGFloat = (shown || reduceMotion) ? 0 : side
        return content()
            .opacity(shown ? 1 : 0)
            .offset(x: shift)
            .allowsHitTesting(shown)
            .accessibilityHidden(!shown)
    }

    @ViewBuilder
    private func destination(_ route: PBRoute) -> some View {
        let detail = PBDetailView(store: store, model: model, taskID: route.taskID)
        if reduceMotion {
            detail
        } else {
            detail.navigationTransition(.zoom(sourceID: route.source, in: zoom))
        }
    }

    @ViewBuilder
    private var toast: some View {
        if let entry = model.undo {
            let lift: CGFloat = model.path.isEmpty ? 68 : 96
            PBToast(entry: entry, store: store, model: model)
                .id(entry.serial)
                .padding(.bottom, lift)
                .transition(slide(from: .bottom))
        }
    }

    @ViewBuilder
    private var finder: some View {
        if model.finding {
            PBFindView(store: store, model: model)
                .transition(slide(from: .top))
        }
    }

    private func slide(from edge: Edge) -> AnyTransition {
        if reduceMotion { return AnyTransition.opacity }
        return AnyTransition.move(edge: edge).combined(with: .opacity)
    }

    /// 自動再生：元のカードへ戻ったのを見せてから、行に畳む
    private func closeDetail() {
        model.path = []
        Task {
            try? await Task.sleep(for: .milliseconds(900))
            withAnimation(model.spring) { model.expandedID = nil }
        }
    }

    private func run(_ action: ProtoAction) {
        switch action {
        case .showList:
            model.select(tab: .list)
        case .showCalendar:
            model.select(tab: .calendar)
        case .openDetail(let id):
            model.openFromList(id)
        case .closeDetail:
            closeDetail()
        case .toggleDone(let id):
            model.toggleDone(id, store: store)
        case .setFilter(let filter):
            model.tab = .list
            model.select(filter: filter)
        case .selectDay(let offset):
            model.tab = .calendar
            model.select(day: offset)
        case .scroll:
            break // 各画面が受ける
        }
    }
}

/// 下の切り替え。箱を置かず、言葉と下線だけ
struct PBDock: View {
    let model: PBModel
    @Namespace private var line

    init(model: PBModel) { self.model = model }

    var body: some View {
        HStack(spacing: 28) {
            item("課題", tab: .list)
            item("暦", tab: .calendar)
            Spacer()
            searchButton
        }
        .padding(.horizontal, PBTheme.margin)
        .padding(.top, 6)
        .background {
            PBTheme.paper
                .opacity(0.96)
                .overlay(alignment: .top) { PBTheme.hair.frame(height: 0.5) }
                .ignoresSafeArea(edges: .bottom)
        }
    }

    private func item(_ label: String, tab: PBTab) -> some View {
        let on = model.tab == tab
        return Button {
            model.select(tab: tab)
        } label: {
            VStack(spacing: 4) {
                Text(label)
                    .font(.headline)
                    .foregroundStyle(on ? PBTheme.ink : PBTheme.ink3)
                ZStack {
                    Color.clear.frame(height: 2)
                    if on {
                        Capsule()
                            .fill(PBTheme.ai)
                            .frame(height: 2)
                            .matchedGeometryEffect(id: "dock", in: line)
                    }
                }
            }
            .fixedSize()
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private var searchButton: some View {
        Button {
            withAnimation(model.spring) { model.finding = true }
        } label: {
            Image(systemName: "magnifyingglass")
                .font(.headline)
                .foregroundStyle(PBTheme.ink)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(PBPressStyle(radius: 22))
        .accessibilityLabel("探す")
    }
}

/// 取り消しの帯。下の線が残り時間
struct PBToast: View {
    let entry: PBUndo
    let store: ProtoStore
    let model: PBModel
    @State private var remaining: CGFloat = 1

    var body: some View {
        HStack(spacing: 14) {
            Text(entry.message)
                .font(.subheadline)
            Spacer(minLength: 0)
            Button {
                model.revert(store: store)
            } label: {
                Text("元に戻す")
                    .font(.subheadline.weight(.bold))
                    .frame(minHeight: 44)
                    .padding(.horizontal, 6)
                    .contentShape(Rectangle())
            }
            .buttonStyle(PBPressStyle())
        }
        .foregroundStyle(PBTheme.paper)
        .padding(.horizontal, 16)
        .padding(.vertical, 4)
        .background(PBTheme.ink, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(alignment: .bottomLeading) { timer }
        .padding(.horizontal, 16)
        .onAppear {
            withAnimation(.linear(duration: 5)) { remaining = 0 }
        }
        .task {
            try? await Task.sleep(for: .seconds(5))
            if Task.isCancelled { return }
            withAnimation(model.spring) { model.undo = nil }
        }
    }

    private var timer: some View {
        Capsule()
            .fill(PBTheme.paper.opacity(0.5))
            .frame(height: 2)
            .scaleEffect(x: remaining, y: 1, anchor: .leading)
            .padding(.horizontal, 16)
            .padding(.bottom, 3)
            .accessibilityHidden(true)
    }
}
#endif
