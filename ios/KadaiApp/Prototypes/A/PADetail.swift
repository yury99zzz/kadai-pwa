#if DEBUG
import SwiftUI

/// カードの空の色がそのまま画面全体になる詳細
struct PADetailScreen: View {
    let model: PAModel
    let taskID: String
    let showsClose: Bool
    @Environment(\.colorScheme) var scheme
    @Environment(\.dismiss) var dismiss
    @State var position = ScrollPosition(edge: .top)
    @State var collapsed = false

    private var store: ProtoStore { model.store }

    var body: some View {
        if let task = store.task(taskID) {
            screen(task)
        } else {
            ContentUnavailableView("課題が見つかりません", systemImage: "questionmark.circle")
        }
    }

    private func screen(_ task: ProtoTask) -> some View {
        let sky = PASky(task: task, urgency: store.urgency(task))
        return ScrollView {
            VStack(spacing: 16) {
                PADetailHeader(store: store, task: task, sky: sky)
                PADetailTiles(store: store, task: task)
                PADetailBody(task: task)
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 24)
        }
        .scrollPosition($position)
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top > 150
        } action: { _, value in
            withAnimation(.smooth(duration: 0.25)) { collapsed = value }
        }
        .safeAreaBar(edge: .bottom) {
            PADetailBar(model: model, task: task)
        }
        .background {
            sky.gradient(scheme)
                .ignoresSafeArea()
                .animation(.smooth(duration: 0.6), value: task.status)
        }
        .foregroundStyle(.white)
        .environment(\.colorScheme, .dark)
        .navigationBarTitleDisplayMode(.inline)
        .toolbarColorScheme(.dark, for: .navigationBar)
        .toolbarVisibility(.hidden, for: .tabBar)
        .toolbar { paToolbar(task) }
        .modifier(PAAutoScroll(store: store, isActive: true, position: $position))
    }

    @ToolbarContentBuilder
    private func paToolbar(_ task: ProtoTask) -> some ToolbarContent {
        if showsClose {
            ToolbarItem(placement: .cancellationAction) {
                Button("閉じる", systemImage: "xmark") { dismiss() }
            }
        }
        ToolbarItem(placement: .principal) {
            VStack(spacing: 0) {
                Text(task.title)
                    .font(.subheadline.bold())
                    .lineLimit(1)
                Text(store.remainingText(task))
                    .font(.caption2)
            }
            .opacity(collapsed ? 1 : 0)
            .accessibilityHidden(!collapsed)
        }
        ToolbarItem(placement: .topBarTrailing) {
            Menu("その他", systemImage: "ellipsis") {
                Button(task.status == .muted ? "ミュートを解除" : "ミュート", systemImage: "bell.slash") {
                    model.toggleMute(task.id)
                }
                Button(task.status == .done ? "未提出に戻す" : "提出済みにする", systemImage: "checkmark.circle") {
                    model.toggleDone(task.id)
                }
            }
        }
    }
}

private struct PADetailHeader: View {
    let store: ProtoStore
    let task: ProtoTask
    let sky: PASky
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var appeared = false
    @ScaledMetric(relativeTo: .largeTitle) private var numberSize: CGFloat = 68
    @ScaledMetric(relativeTo: .largeTitle) private var ringSize: CGFloat = 220

    private var fraction: Double {
        task.status == .done ? 1 : store.pressure(task)
    }

    var body: some View {
        VStack(spacing: 14) {
            Text(store.course(task.courseID).name)
                .font(.subheadline.weight(.semibold))
            Text(task.title)
                .font(.title.bold())
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            ring
                .padding(.vertical, 8)
                .modifier(PARecede())
            Label(sky.word, systemImage: sky.symbol)
                .font(.headline)
                .contentTransition(.symbolEffect(.replace))
        }
        .padding(.top, 8)
        .onAppear { appeared = true }
    }

    private var ring: some View {
        let shown = appeared || reduceMotion ? fraction : 0
        let size = min(ringSize, 300)
        return ZStack {
            Circle()
                .stroke(.white.opacity(0.18), lineWidth: 16)
            Circle()
                .trim(from: 0, to: shown)
                .stroke(.white, style: StrokeStyle(lineWidth: 16, lineCap: .round))
                .rotationEffect(.degrees(-90))
                .animation(.spring(duration: 1.0, bounce: 0.2), value: shown)
            center
        }
        .frame(width: size, height: size)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(task.status == .done ? "提出済み" : store.remainingText(task))
    }

    @ViewBuilder
    private var center: some View {
        if task.status == .done {
            Image(systemName: "checkmark")
                .font(.system(size: numberSize, weight: .semibold))
                .symbolEffect(.bounce, value: appeared)
                .transition(.scale.combined(with: .opacity))
        } else {
            let remaining = store.remaining(task)
            VStack(spacing: 0) {
                Text(remaining.value)
                    .font(.system(size: numberSize, weight: .thin, design: .rounded))
                    .monospacedDigit()
                    .contentTransition(.numericText())
                Text(remaining.unit)
                    .font(.headline)
            }
            .minimumScaleFactor(0.5)
            .padding(24)
        }
    }
}

private struct PADetailTiles: View {
    let store: ProtoStore
    let task: ProtoTask
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let count = typeSize.isAccessibilitySize ? 1 : 2
        let columns = Array(repeating: GridItem(.flexible(), spacing: 12), count: count)
        let course = store.course(task.courseID)
        LazyVGrid(columns: columns, spacing: 12) {
            tile("締切", "calendar.badge.clock", store.date(task.due), store.time(task.due))
            tile("教室", "mappin.and.ellipse", course.room, "")
            tile("曜日・時限", "clock", course.slot, "")
            tile("形式", "doc.text", task.isQuiz ? "小テスト" : "課題", task.hasForm ? "フォームから提出" : "")
        }
    }

    private func tile(_ title: String, _ symbol: String, _ value: String, _ sub: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(title, systemImage: symbol)
                .font(.caption.weight(.semibold))
                .opacity(0.8)
            Text(value)
                .font(.title3.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
            if !sub.isEmpty {
                Text(sub).font(.subheadline)
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .frame(maxWidth: .infinity, minHeight: 110, alignment: .topLeading)
        .background(.white.opacity(0.13), in: RoundedRectangle(cornerRadius: 22, style: .continuous))
        .accessibilityElement(children: .combine)
    }
}

private struct PADetailBody: View {
    let task: ProtoTask

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("説明", systemImage: "text.alignleft")
                .font(.caption.weight(.semibold))
                .opacity(0.8)
            ForEach(task.paragraphs, id: \.self) { text in
                Text(text).font(.body)
            }
            Divider()
            ForEach(task.bullets, id: \.self) { text in
                Label(text, systemImage: "smallcircle.filled.circle")
                    .font(.body)
            }
            if task.hasForm {
                Divider()
                Label("提出はフォームから行います", systemImage: "list.bullet.rectangle")
                    .font(.body.weight(.semibold))
            }
        }
        .lineSpacing(4)
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.white.opacity(0.13), in: RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}

/// 下の操作。提出すると大きなガラスのボタンが「提出済み」と「戻す」に分かれる
private struct PADetailBar: View {
    let model: PAModel
    let task: ProtoTask
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var glass

    private var done: Bool { task.status == .done || model.completing.contains(task.id) }

    var body: some View {
        GlassEffectContainer(spacing: 16) {
            HStack(spacing: 12) {
                if done {
                    doneLabel
                    undoButton
                } else {
                    submitButton
                    muteButton
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 8)
        .animation(reduceMotion ? nil : .spring(duration: 0.5, bounce: 0.3), value: done)
    }

    private var submitButton: some View {
        Button {
            model.toggleDone(task.id)
        } label: {
            Label("提出済みにする", systemImage: "checkmark")
                .font(.headline)
                .foregroundStyle(.black)
                .frame(maxWidth: .infinity, minHeight: 56)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.tint(.white.opacity(0.9)).interactive(), in: Capsule())
        .glassEffectID("primary", in: glass)
    }

    private var muteButton: some View {
        let muted = task.status == .muted
        return Button {
            model.toggleMute(task.id)
        } label: {
            Image(systemName: muted ? "bell.slash.fill" : "bell")
                .font(.title3)
                .contentTransition(.symbolEffect(.replace))
                .frame(width: 56, height: 56)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Circle())
        .glassEffectID("secondary", in: glass)
        .accessibilityLabel(muted ? "ミュートを解除" : "ミュート")
    }

    private var doneLabel: some View {
        Label("提出済み", systemImage: "checkmark.seal.fill")
            .font(.headline)
            .frame(maxWidth: .infinity, minHeight: 56)
            .glassEffect(.regular, in: Capsule())
            .glassEffectID("primary", in: glass)
    }

    private var undoButton: some View {
        Button {
            model.toggleDone(task.id)
        } label: {
            Label("戻す", systemImage: "arrow.uturn.backward")
                .font(.headline)
                .padding(.horizontal, 20)
                .frame(minHeight: 56)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectID("secondary", in: glass)
        .accessibilityLabel("未提出に戻す")
    }
}
#endif
