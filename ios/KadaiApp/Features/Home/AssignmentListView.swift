import SwiftUI
import UIKit
import KadaiCore

struct AssignmentListView: View {
    @EnvironmentObject private var model: AppModel
    let entrance: HomeEntrance
    @State private var titles = HomeTitleFrames()
    @State private var source: (id: String, origin: CGPoint)?
    @State private var completing: [String: CompletingRow] = [:]
    /// 切り替えの状態。この画面の body では読まない（読むと、3 つの一覧の全行を組み直してしまう）
    @State private var switcher = ListSwitch()
    /// 流れて入る動きは一覧ごとに持つ（未提出は、起動の演出と同じ `entrance`）
    @State private var doneFlow = HomeEntrance(forFilter: true)
    @State private var mutedFlow = HomeEntrance(forFilter: true)
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var animate: Bool {
        !reduceMotion && !UIAccessibility.isReduceMotionEnabled && !voiceOver && !switchControl
    }
    @State private var path: [String] = []
    /// 提出済み・ミュートにした直後の「元に戻す」（押し間違いをその場で戻せるようにする）
    @State private var undo: UndoOffer?
    @State private var showsCanvas = false
    @State private var firstSyncTimedOut = false
    /// 開いた行の目印。詳細から戻ると、少し残してから消える
    @State private var openedId: String?
    @AppStorage("home.overdueOpen") private var overdueOpen = false
    @AppStorage("home.notifyCardHiddenAt") private var notifyCardHiddenAt = 0.0
    @AppStorage("home.pastOpen") private var pastOpen = false
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.accessibilitySwitchControlEnabled) private var switchControl

    var body: some View {
        NavigationStack(path: $path) {
            // 開いたままでも、残り時間と「今日」のこれからの授業が古くならないように 1 分ごとに描き直す
            // 3 つの一覧は作ったままにして、切り替えは見せる一覧を替えるだけにする。
            // 切り替えのたびに行を作り直すと、そこで引っかかる
            TimelineView(.everyMinute) { _ in
                let now = Date()
                ZStack {
                    ForEach(AssignmentTab.allCases, id: \.self) { shown in
                        list(shown, now: now)
                            .modifier(ListPage(switcher: switcher, shown: shown))
                    }
                }
            }
            .safeAreaBar(edge: .top, spacing: 0) {
                ListFilterPicker(switcher: switcher) { await switchFilter(to: $0) }
            }
            .background(Theme.bg)
            .navigationTitle("課題")
            .toolbarTitleDisplayMode(.inlineLarge)
            .navigationDestination(for: String.self) { id in
                AssignmentDetailView(assignmentId: id, titleOrigin: source?.id == id ? source?.origin : nil)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    if model.isSyncing {
                        ProgressView()
                    } else {
                        Button {
                            Task { await model.refreshAfterAction(manual: true) }
                        } label: {
                            Image(systemName: "arrow.clockwise")
                        }
                        .accessibilityLabel("更新")
                    }
                }
            }
            .safeAreaInset(edge: .bottom) {
                PerfPanel {
                    await PerfProbe.shared.runAll { switcher.selected = $0 ? .done : .pending }
                }
            }
            .safeAreaBar(edge: .bottom) { undoBar }
            .onChange(of: path) { _, new in markOpened(new.last) }
            .sensoryFeedback(.success, trigger: model.feedbackTick)
            .sensoryFeedback(.impact(weight: .light), trigger: model.impactTick)
            .sensoryFeedback(.error, trigger: model.errorTick)
        }
        .sheet(isPresented: $showsCanvas, onDismiss: { Task { await model.sync() } }) {
            canvasSheet
                .holdsNavigation()
        }
        .task(id: undo?.key) {
            // 読み上げ・スイッチで操作している時は、時間で消さない（たどり着く前に消えるため）
            guard undo != nil, !voiceOver, !switchControl else { return }
            try? await Task.sleep(for: .seconds(6))
            if !Task.isCancelled { closeUndo() }
        }
        .onChange(of: animate) { _, enabled in
            if !enabled {
                completing.removeAll()
                entrance.finish()
                resetSlide()
                switcher.tab = switcher.selected
            }
        }
        .onChange(of: model.pendingTarget) { _, target in openIfNeeded(target) }
        .onAppear { openIfNeeded(model.pendingTarget) }
        .task(id: model.awaitingFirstSync) { await waitForFirstSync() }
    }

    /// 連携の直後は、初回の取得が終わるまで数秒ごとに同期する（2 分で打ち切り、下に引いての更新に任せる）
    private func waitForFirstSync() async {
        firstSyncTimedOut = false
        guard model.awaitingFirstSync else { return }
        for _ in 0..<20 {
            await model.sync()
            guard model.awaitingFirstSync else { return }
            try? await Task.sleep(for: .seconds(6))
            if Task.isCancelled { return }
        }
        firstSyncTimedOut = true
    }

    // MARK: - 一覧

    private func flow(_ shown: AssignmentTab) -> HomeEntrance {
        switch shown {
        case .pending: return entrance
        case .done: return doneFlow
        case .muted: return mutedFlow
        }
    }

    private func resetSlide() {
        if switcher.exit != 0 { switcher.exit = 0 }
        for shown in AssignmentTab.allCases where flow(shown).filterOffset != 0 { flow(shown).filterOffset = 0 }
    }

    /// 古い一覧が横へ抜けてから、次の一覧の行を上から順に流し込む
    private func switchFilter(to next: AssignmentTab) async {
        guard !Task.isCancelled, switcher.selected == next else { return }
        resetSlide()
        let current = switcher.tab
        guard next != current else { return }
        entrance.finish()
        let variant = PerfProbe.shared.variant
        PerfProbe.shared.begin()
        guard animate, variant != .noMotion else {
            switcher.tab = next
            return
        }
        let order = AssignmentTab.allCases
        let direction: CGFloat = (order.firstIndex(of: next) ?? 0) > (order.firstIndex(of: current) ?? 0) ? 1 : -1
        // 次の一覧の行は、見せる前に横で待たせる
        // 箱ごと動かす形（行は動かさない）
        let box = variant == .block || variant == .fadeOnly || variant == .moveOnly
        if !box { flow(next).filterOffset = 90 * direction }
        if variant == .rowsOnly {
            flow(current).filterOffset = -60 * direction
        } else {
            withAnimation(.linear(duration: 0.15)) { switcher.exit = -60 * direction }
        }
        do {
            try await Task.sleep(for: .milliseconds(150))
            guard animate, switcher.selected == next else { return }
            if !completing.isEmpty { completing.removeAll() }
            switcher.tab = next
            if box {
                switcher.exit = 90 * direction
                try await Task.sleep(for: .milliseconds(32))
                withAnimation(HomeMotion.spring(0.46)) { switcher.exit = 0 }
                return
            }
            switcher.exit = 0
            try await Task.sleep(for: .milliseconds(32))
            flow(next).filterOffset = 0
        } catch {}
    }

    private func list(_ shown: AssignmentTab, now: Date) -> some View {
        let snapshots = completing
        let items = snapshots.isEmpty ? model.assignments : model.assignments.map { snapshots[$0.id]?.item ?? $0 }
        let sections = AssignmentListBuilder.build(items, tab: shown, now: now)
        let entrance = flow(shown)
        return List {
            if shown == .pending, model.notificationsAllowed == false,
               !NotifyCard.isHidden(hiddenAt: notifyCardHiddenAt, now: now) {
                Section { NotifyCard().entranceRow(entrance) }.kadaiRow()
            }

            statusSection(now: now, in: entrance)

            if shown == .pending {
                daySections(sections.upcoming, now: now, in: entrance)
            } else if !sections.upcoming.isEmpty {
                Section {
                    ForEach(sections.upcoming, id: \.id) {
                        row($0, now: now, line: $0.id == sections.upcoming.last?.id ? nil : .bottom, in: entrance)
                    }
                }
            }

            if sections.upcoming.isEmpty { emptySection(sections, shown: shown, in: entrance) }
            foldSections(sections, now: now, in: entrance)
        }
        .kadaiList()
        .onScrollPhaseChange { _, phase in
            if phase == .interacting { entrance.finish() }
        }
        .animation(Motion.quick, value: model.banner)
        .refreshable { await model.refreshAfterAction(manual: true) }
    }

    /// 同期の失敗・Canvas の切れ・いつの内容か
    @ViewBuilder
    private func statusSection(now: Date, in entrance: HomeEntrance) -> some View {
        let canvasBroken = model.canvasStatus == "invalid"
        let note = Freshness.note(
            lastSyncedAt: model.lastSyncedAt, now: now, hasProblem: canvasBroken || model.banner != nil
        )
        let temporary = model.services.usesTemporaryDatabase
        if temporary || canvasBroken || model.banner != nil || note != nil || model.linkedNotice {
            Section {
                if model.linkedNotice {
                    HStack(alignment: .firstTextBaseline) {
                        Label("Canvas と連携しました。Canvas で提出した課題は自動で「提出済み」になります。", systemImage: "checkmark.circle")
                            .font(.footnote)
                        Spacer(minLength: 0)
                        Button("閉じる") { model.linkedNotice = false }
                            .font(.footnote)
                            .buttonStyle(.borderless)
                    }
                    .modifier(HomeEntranceItem(entrance: entrance))
                }
                if temporary {
                    Label("端末の保存領域を開けないため、一時的な保存で動いています。アプリを閉じると、まだ送れていない操作と小テストの下書きは消えます。", systemImage: "externaldrive.badge.exclamationmark")
                        .font(.footnote.weight(.semibold))
                        .modifier(HomeEntranceItem(entrance: entrance))
                }
                if canvasBroken {
                    VStack(alignment: .leading, spacing: 8) {
                        Label("Canvas とのつなぎ直しが必要です。新しい課題を取り込めていません。", systemImage: "exclamationmark.triangle.fill")
                            .font(.footnote.weight(.semibold))
                        Button("つなぎ直す") { showsCanvas = true }
                            .buttonStyle(.kadaiSecondary)
                            .controlSize(.small)
                    }
                    .modifier(HomeEntranceItem(entrance: entrance))
                }
                if let banner = model.banner {
                    Label(banner, systemImage: "exclamationmark.triangle")
                        .font(.footnote.weight(.semibold))
                        .modifier(HomeEntranceItem(entrance: entrance))
                }
                if let note {
                    Text(note).font(.footnote).foregroundStyle(Theme.muted)
                        .modifier(HomeEntranceItem(entrance: entrance))
                }
            }
            .listRowBackground(Theme.card.modifier(HomeEntranceItem(entrance: entrance)))
            .kadaiRow()
        }
    }

    private var canvasSheet: some View {
        NavigationStack {
            CanvasSettingsView()
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("閉じる") { showsCanvas = false }
                    }
                }
        }
    }

    /// 締切の日ごとの見出し。今日だけは、これからの授業と予定も時刻順に混ぜて 1 本で出す
    @ViewBuilder
    private func daySections(_ upcoming: [LocalAssignment], now: Date, in entrance: HomeEntrance) -> some View {
        let today = DayAgenda.dayKey(now)
        let groups = DayAgenda.groupByDay(upcoming)
        let todayRows = DayAgenda.todayRows(
            day: model.agendaDays[today],
            tasks: groups.first { $0.day == today }?.items ?? [],
            now: now
        )
        if !todayRows.isEmpty {
            Section {
                ForEach(todayRows) {
                    todayRow($0, now: now, line: $0.id == todayRows.last?.id ? nil : .bottom, in: entrance)
                }
            } header: {
                dayHeader(today, today: today, in: entrance)
            }
        }
        ForEach(groups.filter { $0.day != today }) { group in
            Section {
                ForEach(group.items, id: \.id) {
                    row($0, now: now, timeOnly: true, line: $0.id == group.items.last?.id ? nil : .bottom, in: entrance)
                }
            } header: {
                dayHeader(group.day, today: today, in: entrance)
            }
        }
    }

    private func dayHeader(_ day: String?, today: String, in entrance: HomeEntrance) -> some View {
        let h = DayAgenda.heading(day, today: today)
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            SectionTitle(h.label)
            Spacer(minLength: 0)
            if !h.after.isEmpty {
                Text(h.after).font(.footnote).foregroundStyle(Theme.muted)
            }
        }
        .textCase(nil)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .modifier(HomeEntranceItem(entrance: entrance))
    }

    @ViewBuilder
    private func todayRow(_ item: TodayRow, now: Date, line: VerticalAlignment?, in entrance: HomeEntrance) -> some View {
        switch item {
        case .lesson(let c): dayLink(now: now, line: line, in: entrance) { AgendaClassRow(lesson: c, nextLabel: nextLabel(for: c, now: now)) }
        case .event(let e): dayLink(now: now, line: line, in: entrance) { AgendaEventRow(event: e) }
        case .task(let a): row(a, now: now, timeOnly: true, line: line, in: entrance)
        }
    }

    /// 次に行く授業（授業中ならその授業）にだけ付ける言葉
    private func nextLabel(for lesson: AgendaClass, now: Date) -> String? {
        let day = model.agendaDays[DayAgenda.dayKey(now)]
        guard let next = DayAgenda.nextClass(day: day, now: now), next.lesson == lesson else { return nil }
        return next.isOngoing ? "授業中" : "次の授業"
    }

    /// 今日の授業・予定の行。押すと、カレンダーの今日を開く
    private func dayLink<Content: View>(
        now: Date, line: VerticalAlignment?, in entrance: HomeEntrance, @ViewBuilder content: () -> Content
    ) -> some View {
        let day = DayAgenda.dayKey(now)
        return Button {
            model.route(.calendar(date: day))
        } label: {
            content()
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
        }
        .buttonStyle(RowPressStyle())
        .accessibilityHint("カレンダーの今日を開きます")
        .entranceRow(entrance, line: line)
    }

    private func emptySection(_ sections: AssignmentSections, shown: AssignmentTab, in entrance: HomeEntrance) -> some View {
        Section {
            Group {
                // 一度も取得できていない間は「ありません」と言い切らない
                if model.awaitingFirstSync {
                    ContentUnavailableView(
                        firstSyncTimedOut ? "まだ取得中です" : "Canvas から取得中です",
                        systemImage: "arrow.triangle.2.circlepath",
                        description: Text(firstSyncTimedOut ? "下に引っ張ると、もう一度確かめます。" : "数十秒かかることがあります。")
                    )
                } else if model.lastSyncedAt == nil {
                    ContentUnavailableView(
                        model.isSyncing ? "課題を取得しています…" : "まだ課題を取得していません",
                        systemImage: "arrow.triangle.2.circlepath",
                        description: Text(model.isSyncing ? "" : "下に引っ張ると、もう一度取得します。")
                    )
                } else if sections.overdue.isEmpty && sections.past.isEmpty {
                    ContentUnavailableView {
                        Label(emptyText(shown), systemImage: "list.clipboard")
                    }
                } else {
                    Text(noUpcomingText(shown))
                        .font(.subheadline)
                        .foregroundStyle(Theme.muted)
                        .frame(maxWidth: .infinity)
                }
            }
            .modifier(HomeEntranceItem(entrance: entrance))
            .listRowBackground(Color.clear)
        }
    }

    private func emptyText(_ shown: AssignmentTab) -> String {
        switch shown {
        case .pending: return "未提出の課題はありません"
        case .done: return "提出済みにした課題はありません"
        case .muted: return "ミュートした課題はありません"
        }
    }

    private func noUpcomingText(_ shown: AssignmentTab) -> String {
        switch shown {
        case .pending: return "これから締切の課題はありません。"
        case .done: return "今のQの提出済みはありません。"
        case .muted: return "今のQのミュートはありません。"
        }
    }

    @ViewBuilder
    private func foldSections(_ sections: AssignmentSections, now: Date, in entrance: HomeEntrance) -> some View {
        if !sections.overdue.isEmpty {
            Section {
                MotionDisclosure(isExpanded: $overdueOpen) {
                    // 開いた中の行は、上に線を引く（見出しの行との境目にもなる）
                    ForEach(Array(sections.overdue.enumerated()), id: \.element.id) { index, item in
                        row(item, now: now, line: .top, in: entrance).disclosureRow(index)
                    }
                } label: {
                    Text("締切を過ぎた未提出（\(sections.overdue.count)件）")
                        .modifier(HomeEntranceItem(entrance: entrance))
                }
                .foregroundStyle(.primary)
            }
            .listRowBackground(Theme.card.modifier(HomeEntranceItem(entrance: entrance)))
            .kadaiRow()
        }
        if !sections.past.isEmpty {
            Section {
                MotionDisclosure(isExpanded: $pastOpen) {
                    ForEach(Array(sections.past.enumerated()), id: \.element.id) { index, item in
                        row(item, now: now, line: .top, in: entrance).disclosureRow(index)
                    }
                } label: {
                    Text("\(sections.pastLabel)（\(sections.past.count)件）")
                        .modifier(HomeEntranceItem(entrance: entrance))
                }
                .foregroundStyle(.primary)
            }
            .listRowBackground(Theme.card.modifier(HomeEntranceItem(entrance: entrance)))
            .kadaiRow()
        }
    }

    // MARK: - 課題の 1 行

    private func row(
        _ a: LocalAssignment, now: Date, timeOnly: Bool = false, line: VerticalAlignment?,
        in entrance: HomeEntrance
    ) -> some View {
        let progress = completing[a.id]
        return HStack(spacing: 4) {
            Button {
                entrance.finish()
                source = animate ? titles.origins[a.id].map { (id: a.id, origin: $0) } : nil
                openedId = a.id
                push([a.id], immediately: source != nil || reduceMotion || UIAccessibility.isReduceMotionEnabled)
            } label: {
                AssignmentRow(
                    assignment: a, now: now,
                    dot: Theme.courseDot(a.courseId, among: model.courses.filter(\.selected).map(\.id)),
                    timeOnly: timeOnly, pulse: entrance.pulseID == a.id,
                    struck: progress?.struck == true, titles: titles
                )
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(RowPressStyle())

            if a.status == .pending {
                Button {
                    act(.done, on: a)
                } label: {
                    CompletionCircle(progress: progress)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.borderless)
                .accessibilityLabel("「\(a.title)」を提出済みにする")
            }
        }
        .modifier(HomeEntranceItem(entrance: entrance))
        .completionExit(progress?.leaving == true)
        .disabled(progress != nil)
        .listRowBackground(
            EntranceRowBackground(entrance: entrance, line: line, leading: 16) { rowBackground(a.id) }
                .completionExit(progress?.leaving == true)
        )
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 8, leading: 16, bottom: 8, trailing: a.status == .pending ? 4 : 16))
        .swipeActions(edge: .leading, allowsFullSwipe: true) {
            Button {
                act(a.status == .done ? .undone : .done, on: a)
            } label: {
                Label(a.status == .done ? "未提出に戻す" : "提出済み", systemImage: a.status == .done ? "arrow.uturn.backward" : "checkmark.circle")
            }
            .tint(a.status == .done ? .gray : Theme.swipe)
        }
        .swipeActions(edge: .trailing) {
            Button {
                act(a.status == .muted ? .unmute : .mute, on: a)
            } label: {
                Label(a.status == .muted ? "ミュート解除" : "ミュート", systemImage: a.status == .muted ? "bell" : "bell.slash")
            }
            .tint(.gray)
        }
    }

    private func rowBackground(_ id: String) -> some View {
        ZStack {
            Theme.card
            Theme.track.opacity(openedId == id ? 1 : 0)
        }
    }

    /// 開いている間は目印を付け、一覧へ戻ったら色だけをゆっくり戻す（動きではないので、視差の設定に関係なく同じ）
    private func markOpened(_ id: String?) {
        if let id {
            openedId = id
        } else {
            withAnimation(.easeOut(duration: 0.4).delay(0.3)) { openedId = nil }
        }
    }

    // MARK: - 元に戻す

    private func act(_ action: MutationAction, on a: LocalAssignment) {
        guard completing[a.id] == nil else { return }
        if action == .done, a.status == .pending, animate {
            let row = CompletingRow(item: a)
            withAnimation(HomeMotion.spring(0.16)) { completing[a.id] = row }
            Task { await finishRow(row) }
        }
        let offer = UndoOffer(action: action, assignmentId: a.id, title: a.title, previous: a.status)
        withAnimation(Motion.quick) { undo = offer }
        if let offer {
            AccessibilityNotification.Announcement("\(offer.message)画面の下の「元に戻す」で戻せます。").post()
        }
        Task { await model.perform(action, assignmentId: a.id) }
    }

    private func finishRow(_ row: CompletingRow) async {
        let id = row.item.id
        // 取り消して再度完了した時、前の演出で新しい行を消さない。
        func active() -> Bool { completing[id]?.token == row.token }
        try? await Task.sleep(for: .milliseconds(80))
        guard active() else { return }
        withAnimation(.linear(duration: 0.18)) { completing[id]?.checked = true }
        try? await Task.sleep(for: .milliseconds(80))
        guard active() else { return }
        withAnimation(HomeMotion.spring(0.16)) { completing[id]?.bounced = true }
        try? await Task.sleep(for: .milliseconds(60))
        guard active() else { return }
        withAnimation(.linear(duration: 0.26)) { completing[id]?.struck = true }
        try? await Task.sleep(for: .milliseconds(340))
        guard active() else { return }
        withAnimation(.timingCurve(0.5, 0, 0.8, 0.4, duration: 0.36)) { completing[id]?.leaving = true }
        try? await Task.sleep(for: .milliseconds(360))
        guard active() else { return }
        withAnimation(HomeMotion.spring(0.42)) { completing[id] = nil }
    }

    private func closeUndo() {
        withAnimation(Motion.quick) { undo = nil }
    }

    @ViewBuilder
    private var undoBar: some View {
        if let offer = undo {
            // 操作の層なので、内容のカードではなくガラスにする（中のボタンにはガラスを重ねない）
            undoContent(offer)
                .padding(.leading, 16)
                .padding(.trailing, 4)
                .padding(.vertical, 4)
                // 後ろの課題名が透けて帯の文字と重なるので、地の色を強めに乗せる
                .glassEffect(.regular.tint(Theme.card.opacity(0.9)), in: RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous))
                .padding(.horizontal, 16)
                .padding(.bottom, 8)
                .transition(.move(edge: .bottom).combined(with: .opacity))
        }
    }

    private func undoContent(_ offer: UndoOffer) -> some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 8))
        return layout {
            Text(offer.message)
                .font(.subheadline)
                .lineLimit(typeSize.isAccessibilitySize ? nil : 2)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button {
                closeUndo()
                completing[offer.assignmentId] = nil
                Task { await model.perform(offer.undoAction, assignmentId: offer.assignmentId) }
            } label: {
                Text("元に戻す")
                    .font(.subheadline.weight(.bold))
                    .padding(.horizontal, 8)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            Button {
                closeUndo()
            } label: {
                Image(systemName: "xmark")
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("閉じる")
        }
    }

    private func push(_ destination: [String], immediately: Bool) {
        // 開く時だけ横移動を止め、戻る操作は NavigationStack に任せる。
        var transaction = Transaction()
        transaction.disablesAnimations = immediately
        withTransaction(transaction) { path = destination }
    }

    private func openIfNeeded(_ target: RouteTarget?) {
        guard case .assignment(let id) = target else { return }
        // 通知からは、折りたたみの中など一覧に見えていない課題も直接開く。
        entrance.finish()
        source = nil
        push([id], immediately: reduceMotion || UIAccessibility.isReduceMotionEnabled)
        model.pendingTarget = nil
    }
}

@MainActor
@Observable
private final class ListSwitch {
    /// 上の切り替えで選んだもの
    var selected: AssignmentTab = .pending
    /// いま見せている一覧
    var tab: AssignmentTab = .pending
    /// 古い一覧が横へ抜ける量
    var exit: CGFloat = 0
}

/// 重ねた一覧のうち、見せる 1 つを決める
private struct ListPage: ViewModifier {
    let switcher: ListSwitch
    let shown: AssignmentTab

    func body(content: Content) -> some View {
        let front = switcher.tab == shown
        let variant = PerfProbe.shared.variant
        content
            .offset(x: front && variant != .fadeOnly ? switcher.exit : 0)
            .opacity(front && (variant == .moveOnly || switcher.exit == 0) ? 1 : 0)
            .zIndex(front ? 1 : 0)
            .allowsHitTesting(front)
            .accessibilityHidden(!front)
    }
}

private struct ListFilterPicker: View {
    @Bindable var switcher: ListSwitch
    let changed: (AssignmentTab) async -> Void

    var body: some View {
        Picker("表示する課題", selection: $switcher.selected) {
            Text("未提出").tag(AssignmentTab.pending)
            Text("提出済み").tag(AssignmentTab.done)
            Text("ミュート").tag(AssignmentTab.muted)
        }
        .pickerStyle(.segmented)
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
        .task(id: switcher.selected) { await changed(switcher.selected) }
    }
}

struct AssignmentRow: View {
    let assignment: LocalAssignment
    let now: Date
    let dot: Color
    /// 日ごとの一覧では日付が見出しにあるので、左は時刻だけにする
    var timeOnly = false
    var pulse = false
    var struck = false
    let titles: HomeTitleFrames
    @Environment(\.dynamicTypeSize) private var typeSize

    /// 提出済みのものは、締切が近くても急がせる色を付けない
    private var urgency: Urgency {
        assignment.status == .done ? .normal : Urgency.of(dueAt: assignment.dueAt, now: now)
    }

    /// 残り時間は、日ごとの一覧では 24 時間以内だけ出す（それより先は見出しで分かる）
    private var showsRemaining: Bool {
        guard assignment.status != .done, assignment.dueAt != nil else { return false }
        return urgency == .soon || (!timeOnly && urgency != .overdue)
    }

    private var hasTags: Bool {
        assignment.status == .done || assignment.quizKind != nil || !assignment.formUrls.isEmpty
            || assignment.mismatch || isScheduled || isBeforeUnlock
    }

    private var isScheduled: Bool { !(assignment.scheduledStatus ?? "").isEmpty }
    private var isBeforeUnlock: Bool { assignment.unlockAt.map { $0 > now } ?? false }

    var body: some View {
        // 大きい文字では、時刻の柱を上に置いて、題名に横幅いっぱいを使う
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        layout {
            if assignment.dueAt != nil || !timeOnly {
                WhenColumn(due: assignment.dueAt, urgency: urgency, timeOnly: timeOnly)
            }
            details
        }
    }

    private var details: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(assignment.title)
                .font(.body.weight(.semibold))
                .lineLimit(typeSize.isAccessibilitySize ? nil : 2)
                .overlay {
                    Rectangle().fill(Theme.accent).frame(height: 2)
                        .scaleEffect(x: struck ? 1 : 0, y: 1, anchor: .leading)
                        .accessibilityHidden(true)
                }
                .onGeometryChange(for: CGPoint.self) { $0.frame(in: .global).origin } action: { point in
                    titles.origins[assignment.id] = point
                }
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                // 科目名は文字でも出ているので、色印は読み上げない
                Capsule()
                    .fill(dot)
                    .frame(width: 3, height: 13)
                    // 下端を基線の少し下に置き、文字の高さの中央にそろえる
                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 2 }
                    .accessibilityHidden(true)
                Text(assignment.courseName)
                    .font(.subheadline)
                    .foregroundStyle(Theme.muted)
                    .lineLimit(typeSize.isAccessibilitySize ? nil : 1)
            }
            if hasTags { tags }
            if showsRemaining {
                Text(JSTFormat.remainingText(assignment.dueAt, now: now))
                    .font(.subheadline.weight(urgency == .normal ? .regular : .semibold))
                    .monospacedDigit()
                    .foregroundStyle(Theme.color(for: urgency))
                    .scaleEffect(pulse ? HomeEntrance.pulseScale : 1, anchor: .leading)
            }
        }
    }

    private var tags: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(spacing: 4))
        return layout {
            if assignment.status == .done {
                TagLabel(assignment.doneSource == "canvas" ? "Canvasで提出済み" : "提出済み", .blue)
            }
            if assignment.quizKind != nil { TagLabel("小テスト") }
            if !assignment.formUrls.isEmpty { TagLabel("フォームあり") }
            if isScheduled { TagLabel("予約提出", .blue) }
            if isBeforeUnlock { TagLabel("公開前") }
            if assignment.mismatch { TagLabel("Canvasでは未提出", .red) }
        }
    }
}

/// 「今日」に混ぜる授業。課題と見分けられるように、細い字にして右のボタンを付けない
private struct AgendaClassRow: View {
    let lesson: AgendaClass
    /// 「次の授業」「授業中」。当てはまらない授業は nil
    var nextLabel: String?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let cancelled = lesson.status == .cancelled
        // 大きい文字では横に入らないので、縦に並べる
        let large = typeSize.isAccessibilitySize
        let details = large
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(spacing: 8))
        let row = large
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        row {
            WhenColumn(time: lesson.start)
            VStack(alignment: .leading, spacing: 4) {
                Text(lesson.shortName)
                    .strikethrough(cancelled)
                    .foregroundStyle(cancelled ? Theme.muted : Color.primary)
                details {
                    // 黄色と赤は使わず、札の言葉と教室の大きさで目立たせる
                    if let nextLabel { TagLabel(nextLabel, .pink) }
                    if cancelled { TagLabel("休講", .red) }
                    if lesson.status == .makeup { TagLabel("補講", .blue) }
                    if !cancelled && lesson.roomChanged { TagLabel("教室変更", .yellow) }
                    if lesson.periodNo > 0 { Text("\(lesson.periodNo)限").foregroundStyle(Theme.muted) }
                    if !cancelled && !lesson.rooms.isEmpty {
                        Text(lesson.rooms).font(nextLabel == nil ? .subheadline.weight(.semibold) : .title3.weight(.bold))
                            .foregroundStyle(nextLabel == nil ? Color.primary : Theme.pink)
                    }
                }
                .font(.subheadline)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct AgendaEventRow: View {
    let event: AgendaEvent
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let row = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        row {
            WhenColumn(time: event.startTime ?? "終日")
            VStack(alignment: .leading, spacing: 4) {
                Text(event.title)
                if !event.place.isEmpty {
                    Text(event.place).font(.subheadline).foregroundStyle(Theme.muted)
                }
            }
        }
        .accessibilityElement(children: .combine)
    }
}
