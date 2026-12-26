import SwiftUI
import KadaiCore

struct AssignmentListView: View {
    @EnvironmentObject private var model: AppModel
    @State private var tab: AssignmentTab = .pending
    @State private var path: [String] = []
    /// 一覧の丸いボタンで提出済みにした直後の課題（押し間違いをその場で戻せるようにする）
    @State private var justDone: LocalAssignment?
    @AppStorage("home.overdueOpen") private var overdueOpen = false
    @AppStorage("home.notifyCardHiddenAt") private var notifyCardHiddenAt = 0.0
    @AppStorage("home.pastOpen") private var pastOpen = false
    @AppStorage(SetupCard.key) private var showsSetup = false

    var body: some View {
        NavigationStack(path: $path) {
            // 開いたままでも、残り時間と「今日」のこれからの授業が古くならないように 1 分ごとに描き直す
            TimelineView(.everyMinute) { _ in
                list(now: Date())
            }
            .background(Theme.bg)
            .navigationTitle("課題")
            .toolbarTitleDisplayMode(.inlineLarge)
            .navigationDestination(for: String.self) { id in
                AssignmentDetailView(assignmentId: id)
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    if model.isSyncing {
                        ProgressView()
                    } else {
                        Button {
                            Task { await model.sync(refreshCanvas: true) }
                        } label: {
                            Image(systemName: "arrow.clockwise")
                        }
                        .accessibilityLabel("更新")
                    }
                }
            }
            .safeAreaInset(edge: .bottom) { undoBar }
            .sensoryFeedback(.success, trigger: model.feedbackTick)
        }
        .task(id: justDone?.id) {
            guard justDone != nil else { return }
            try? await Task.sleep(for: .seconds(6))
            if !Task.isCancelled { justDone = nil }
        }
        .onChange(of: model.openAssignmentId) { _, id in openIfNeeded(id) }
        .onAppear { openIfNeeded(model.openAssignmentId) }
    }

    // MARK: - 一覧

    private func list(now: Date) -> some View {
        let sections = AssignmentListBuilder.build(model.assignments, tab: tab, now: now)
        return List {
            Section {
                SegmentTabs(
                    items: [(AssignmentTab.pending, "未提出"), (.done, "提出済み"), (.muted, "ミュート")],
                    selection: $tab
                )
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
            }

            if showsSetup {
                Section { SetupCard() }.kadaiRow()
            } else if model.notificationsAllowed == false, !NotifyCard.isHidden(hiddenAt: notifyCardHiddenAt, now: now) {
                Section { NotifyCard() }.kadaiRow()
            }

            if let banner = model.banner {
                Section {
                    Label(banner, systemImage: "wifi.slash")
                        .font(.footnote)
                        .foregroundStyle(Theme.warningAmber)
                }
            }

            if tab == .pending {
                daySections(sections.upcoming, now: now)
            } else if !sections.upcoming.isEmpty {
                Section {
                    ForEach(sections.upcoming, id: \.id) { row($0, now: now) }
                }
            }

            if sections.upcoming.isEmpty { emptySection(sections) }
            foldSections(sections, now: now)
        }
        .kadaiList()
        .refreshable { await model.sync(refreshCanvas: true) }
    }

    /// 締切の日ごとの見出し。今日だけは、これからの授業と予定も時刻順に混ぜて 1 本で出す
    @ViewBuilder
    private func daySections(_ upcoming: [LocalAssignment], now: Date) -> some View {
        let today = DayAgenda.dayKey(now)
        let groups = DayAgenda.groupByDay(upcoming)
        let todayRows = DayAgenda.todayRows(
            day: model.agendaDays[today],
            tasks: groups.first { $0.day == today }?.items ?? [],
            now: now
        )
        if !todayRows.isEmpty {
            Section {
                ForEach(todayRows) { todayRow($0, now: now) }
            } header: {
                dayHeader(today, today: today)
            }
        }
        ForEach(groups.filter { $0.day != today }) { group in
            Section {
                ForEach(group.items, id: \.id) { row($0, now: now, timeOnly: true) }
            } header: {
                dayHeader(group.day, today: today)
            }
        }
    }

    private func dayHeader(_ day: String?, today: String) -> some View {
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
    }

    @ViewBuilder
    private func todayRow(_ item: TodayRow, now: Date) -> some View {
        switch item {
        case .lesson(let c): AgendaClassRow(lesson: c).kadaiRow()
        case .event(let e): AgendaEventRow(event: e).kadaiRow()
        case .task(let a): row(a, now: now, timeOnly: true)
        }
    }

    private func emptySection(_ sections: AssignmentSections) -> some View {
        Section {
            Group {
                // 一度も取得できていない間は「ありません」と言い切らない
                if model.lastSyncedAt == nil {
                    ContentUnavailableView(
                        model.isSyncing ? "課題を取得しています…" : "まだ課題を取得していません",
                        systemImage: "arrow.triangle.2.circlepath",
                        description: Text(model.isSyncing ? "" : "下に引っ張ると、もう一度取得します。")
                    )
                } else if sections.overdue.isEmpty && sections.past.isEmpty {
                    ContentUnavailableView {
                        Label(emptyText, systemImage: "list.clipboard")
                    } actions: {
                        if tab == .pending, model.me?.courseCount == 0 {
                            Text("コースを選んでいないと課題は出てきません。").foregroundStyle(Theme.muted)
                            Button("受講するコースを選ぶ") { model.route(.courses) }
                                .buttonStyle(.kadaiSecondary)
                        }
                    }
                } else {
                    Text(noUpcomingText)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity)
                }
            }
            .listRowBackground(Color.clear)
        }
    }

    private var emptyText: String {
        switch tab {
        case .pending: return "未提出の課題はありません"
        case .done: return "提出済みにした課題はありません"
        case .muted: return "ミュートした課題はありません"
        }
    }

    private var noUpcomingText: String {
        switch tab {
        case .pending: return "これから締切の課題はありません。"
        case .done: return "今のQの提出済みはありません。"
        case .muted: return "今のQのミュートはありません。"
        }
    }

    @ViewBuilder
    private func foldSections(_ sections: AssignmentSections, now: Date) -> some View {
        if !sections.overdue.isEmpty {
            Section {
                DisclosureGroup("締切を過ぎた未提出（\(sections.overdue.count)件）", isExpanded: $overdueOpen) {
                    ForEach(sections.overdue, id: \.id) { row($0, now: now) }
                }
                .foregroundStyle(.primary)
            }
            .kadaiRow()
        }
        if !sections.past.isEmpty {
            Section {
                DisclosureGroup("\(sections.pastLabel)（\(sections.past.count)件）", isExpanded: $pastOpen) {
                    ForEach(sections.past, id: \.id) { row($0, now: now) }
                }
                .foregroundStyle(.primary)
            }
            .kadaiRow()
        }
    }

    // MARK: - 課題の 1 行

    private func row(_ a: LocalAssignment, now: Date, timeOnly: Bool = false) -> some View {
        HStack(spacing: 4) {
            Button {
                path.append(a.id)
            } label: {
                AssignmentRow(assignment: a, now: now, timeOnly: timeOnly)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            if a.status == .pending {
                Button {
                    markDone(a)
                } label: {
                    Circle()
                        .strokeBorder(Theme.fieldBorder, lineWidth: 1.5)
                        .frame(width: 28, height: 28)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.borderless)
                .accessibilityLabel("「\(a.title)」を提出済みにする")
            }
        }
        .kadaiRow()
        .listRowInsets(EdgeInsets(top: 8, leading: 16, bottom: 8, trailing: a.status == .pending ? 4 : 16))
        .swipeActions(edge: .leading, allowsFullSwipe: true) {
            Button {
                if a.status == .done {
                    Task { await model.perform(.undone, assignmentId: a.id) }
                } else {
                    markDone(a)
                }
            } label: {
                Label(a.status == .done ? "未提出に戻す" : "提出済み", systemImage: a.status == .done ? "arrow.uturn.backward" : "checkmark.circle")
            }
            .tint(a.status == .done ? .gray : Theme.accent)
        }
        .swipeActions(edge: .trailing) {
            Button {
                Task { await model.perform(a.status == .muted ? .unmute : .mute, assignmentId: a.id) }
            } label: {
                Label(a.status == .muted ? "ミュート解除" : "ミュート", systemImage: a.status == .muted ? "bell" : "bell.slash")
            }
            .tint(.gray)
        }
    }

    private func markDone(_ a: LocalAssignment) {
        // ミュートから提出済みにした分は、「元に戻す」で未提出に戻ってしまうので出さない
        justDone = a.status == .pending ? a : nil
        Task { await model.perform(.done, assignmentId: a.id) }
    }

    @ViewBuilder
    private var undoBar: some View {
        if let a = justDone {
            HStack(spacing: 12) {
                Text("「\(a.title)」を提出済みにしました。")
                    .font(.subheadline)
                    .lineLimit(2)
                Spacer(minLength: 0)
                Button("元に戻す") {
                    justDone = nil
                    Task { await model.perform(.undone, assignmentId: a.id) }
                }
                .buttonStyle(.kadaiSecondary)
            }
            .card()
            .padding(.horizontal, 16)
            .padding(.bottom, 8)
        }
    }

    private func openIfNeeded(_ id: String?) {
        guard let id else { return }
        path = [id]
        model.openAssignmentId = nil
    }
}

struct AssignmentRow: View {
    let assignment: LocalAssignment
    let now: Date
    /// 日ごとの一覧では日付が見出しにあるので、左は時刻だけにする
    var timeOnly = false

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
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            if assignment.dueAt != nil || !timeOnly {
                WhenColumn(due: assignment.dueAt, urgency: urgency, timeOnly: timeOnly)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text(assignment.title)
                    .font(.body.weight(.semibold))
                    .lineLimit(2)
                Text(assignment.courseName)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                if hasTags { tags }
                if showsRemaining {
                    Text(JSTFormat.remainingText(assignment.dueAt, now: now))
                        .font(.subheadline.weight(urgency == .normal ? .regular : .semibold))
                        .monospacedDigit()
                        .foregroundStyle(Theme.color(for: urgency))
                }
            }
        }
    }

    private var tags: some View {
        HStack(spacing: 4) {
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

    var body: some View {
        let cancelled = lesson.status == .cancelled
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            WhenColumn(time: lesson.start)
            VStack(alignment: .leading, spacing: 4) {
                Text(lesson.shortName)
                    .strikethrough(cancelled)
                    .foregroundStyle(cancelled ? .secondary : .primary)
                HStack(spacing: 8) {
                    if cancelled { TagLabel("休講", .red) }
                    if lesson.status == .makeup { TagLabel("補講", .blue) }
                    if !cancelled && lesson.roomChanged { TagLabel("教室変更", .yellow) }
                    if lesson.periodNo > 0 { Text("\(lesson.periodNo)限").foregroundStyle(.secondary) }
                    if !cancelled && !lesson.rooms.isEmpty { Text(lesson.rooms).fontWeight(.semibold) }
                }
                .font(.subheadline)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

private struct AgendaEventRow: View {
    let event: AgendaEvent

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            WhenColumn(time: event.startTime ?? "終日")
            VStack(alignment: .leading, spacing: 4) {
                Text(event.title)
                if !event.place.isEmpty {
                    Text(event.place).font(.subheadline).foregroundStyle(.secondary)
                }
            }
        }
        .accessibilityElement(children: .combine)
    }
}
