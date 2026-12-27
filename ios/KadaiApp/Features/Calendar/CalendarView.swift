import KadaiCore
import SwiftUI

enum CalendarMode: String, Hashable, CaseIterable { case day, week, month }

enum CalendarRoute: Hashable {
    case assignment(String)
    case syllabus(year: Int, code: String)
}

/// 予定の入力画面に渡すもの：新しい予定（日だけ決まっている）・変える予定・試験の目安の日を直す
struct EventEditing: Identifiable {
    let id = UUID()
    var day: String
    var event: CalendarEvent?
    var preset: ExamPreset?
}

/// カレンダー。並びと言葉は、新しいデザインにする前の Web 版（CalendarPage.tsx）と同じ。
struct CalendarView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dynamicTypeSize) private var typeSize
    private var motion = MotionSettings()
    @State private var titleOrigin: CGPoint?
    @State private var requested: CalendarMode?
    @State private var exitOffset: CGFloat = 0
    @State private var entrance = HomeEntrance(forFilter: true)
    @State private var path: [CalendarRoute] = []
    /// 起動し直しても同じ表示を開く（日付は今日から）。行き先の指定がある時は、そちらが勝つ（consume）
    @AppStorage("calendar.mode") private var mode: CalendarMode = .week
    @State private var selected = CalendarDates.today()
    @State private var showsQuarter = false
    @State private var quarter: Int?
    /// 読み込んだ範囲ごとに持つ。前の週の分で描くと、まだ分からないだけの日に「締切はありません」と出てしまう
    @State private var loaded: [String: [CalendarDay]] = [:]
    @State private var errorText: String?
    @State private var notices: [ClassNotice] = []
    @State private var noticesFailed = false
    @State private var showsAllNotices = false
    @State private var editing: EventEditing?
    @State private var version = 0
    /// 取れた時刻。タブへ戻るたびの取り直しを間引く
    @State private var fetchedAt: [String: Date] = [:]
    @State private var noticesFetchedAt: Date?

    private static let reuseInterval: TimeInterval = 3 * 60

    private var today: String { CalendarDates.today() }

    private var range: (start: String, end: String) {
        if mode == .month { return CalendarDates.monthGrid(selected) }
        let monday = CalendarDates.monday(of: selected)
        return (monday, CalendarDates.add(monday, days: 6))
    }

    private var rangeKey: String { "\(range.start)_\(range.end)" }
    private var days: [CalendarDay]? { loaded[rangeKey] }
    private var byDate: [String: CalendarDay] {
        Dictionary((days ?? []).map { ($0.date, $0) }, uniquingKeysWith: { _, new in new })
    }

    var body: some View {
        NavigationStack(path: $path) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if showsQuarter {
                        QuarterTimetableView(quarter: $quarter) { showsQuarter = false }
                    } else {
                        swipeableContent
                            .environment(\.openCalendarAssignment) { id, origin in
                                titleOrigin = motion.enabled ? origin : nil
                                var transaction = Transaction()
                                transaction.disablesAnimations = titleOrigin != nil || motion.reduce
                                withTransaction(transaction) { path.append(.assignment(id)) }
                            }
                    }
                }
                .padding(16)
            }
            .safeAreaBar(edge: .top, spacing: 0) { modePicker }
            .background(Theme.bg)
            .navigationTitle("カレンダー")
            .toolbarTitleDisplayMode(.inlineLarge)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("時間割") {
                        resetSlide()
                        mode = .week
                        quarter = nil
                        showsQuarter = true
                    }
                    .accessibilityLabel("クォーターごとの時間割")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        editing = EventEditing(day: selected)
                    } label: {
                        Image(systemName: "plus")
                    }
                    .accessibilityLabel("予定を追加")
                }
            }
            .refreshable { await reload() }
            .navigationDestination(for: CalendarRoute.self) { route in
                switch route {
                case .assignment(let id): AssignmentDetailView(assignmentId: id, titleOrigin: titleOrigin)
                case .syllabus(let year, let code): SyllabusDetailView(year: year, code: code)
                }
            }
            .sheet(item: $editing) { item in
                EventFormView(editing: item) { didChange in
                    editing = nil
                    if didChange { changed() }
                }
                .holdsNavigation()
            }
        }
        .task(id: requested) { await switchMode() }
        .onDisappear { resetSlide() }
        .onChange(of: motion.enabled) { _, enabled in
            if !enabled {
                mode = requested ?? mode
                resetSlide()
            }
        }
        .task(id: "\(rangeKey)|\(version)") { await load() }
        .task(id: version) { await loadNotices() }
        .onAppear { consume(model.pendingTarget) }
        .onChange(of: model.pendingTarget) { _, target in consume(target) }
    }

    private var modePicker: some View {
        Picker("表示", selection: Binding(get: { requested ?? mode }, set: { next in
            if showsQuarter || !motion.enabled || next == mode {
                resetSlide()
                mode = next
            } else {
                requested = next
            }
            showsQuarter = false
        })) {
            Text("日").tag(CalendarMode.day)
            Text("週（時間割）").tag(CalendarMode.week)
            Text("月").tag(CalendarMode.month)
        }
        .pickerStyle(.segmented)
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
    }

    private func resetSlide() {
        requested = nil
        entrance.filterOffset = 0
        exitOffset = 0
    }

    private func switchMode() async {
        guard let next = requested, next != mode else { return }
        await entrance.slide(from: mode, to: next, order: CalendarMode.allCases, exit: $exitOffset) {
            guard requested == next else { return false }
            mode = next
            return true
        }
        if !Task.isCancelled && requested == next { resetSlide() }
    }

    // MARK: - 日付のある表示

    /// 日・週・月のどれでも、横に払うと前後へ移れる（上の矢印と同じ）
    private var swipeableContent: some View {
        VStack(alignment: .leading, spacing: 12) {
            datedContent
                .modifier(HomeEntranceItem(entrance: entrance))
        }
        .offset(x: exitOffset)
        .opacity(exitOffset == 0 ? 1 : 0)
        // 中身が少ない日でも、払える広さを残す
        .frame(maxWidth: .infinity, minHeight: 360, alignment: .topLeading)
        .contentShape(Rectangle())
        .gesture(HorizontalSwipe { moved in
            if let n = CalendarPresentation.swipeStep(dx: moved.width, dy: moved.height) { step(n) }
        })
    }

    @ViewBuilder
    private var datedContent: some View {
        navigationRow

        if let errorText {
            LoadErrorView(message: errorText) { version += 1 }
        }
        if days == nil && errorText == nil {
            LoadingView()
        }

        if days != nil {
            switch mode {
            case .month:
                MonthGridView(
                    start: range.start, end: range.end, month: selected, byDate: byDate, today: today,
                    selected: selected
                ) { selected = $0 }
                MonthLegendView()
                dayDetail(showsTitle: true)
            case .week:
                WeekGridView(start: range.start, byDate: byDate, today: today) { pick($0) }
                WeekListView(
                    start: range.start, byDate: byDate, onPick: { pick($0) },
                    onEdit: { editing = EventEditing(day: $0.day, event: $0) }, onChanged: changed
                )
            case .day:
                dayDetail(showsTitle: false)
            }
        }

        if noticesFailed {
            HStack {
                Text(noticesFailureText)
                Button("もう一度") { Task { await loadNotices() } }
                    .buttonStyle(.kadaiSecondary)
                    .controlSize(.small)
            }
            .font(.footnote)
            .foregroundStyle(Theme.muted)
        }
        if !notices.isEmpty { noticeCard }

        Text("授業の有無は大学の授業日程の通りです（祝日でも授業がある日があります）。")
            .font(.footnote)
            .foregroundStyle(Theme.muted)
    }

    @ViewBuilder
    private func dayDetail(showsTitle: Bool) -> some View {
        if let day = byDate[selected] {
            DayDetailView(
                day: day, showsTitle: showsTitle,
                onEdit: { editing = EventEditing(day: selected, event: $0) },
                onFix: { editing = EventEditing(day: selected, preset: $0) },
                onChanged: changed
            )
            .id(selected)
        }
    }

    private var title: String {
        switch mode {
        case .day: return "\(CalendarDates.title(selected))\(selected == today ? " 今日" : "")"
        case .month: return "\(CalendarDates.year(selected))年\(CalendarDates.month(selected))月"
        case .week:
            let r = range
            return CalendarPresentation.weekTitle(start: r.start, end: r.end)
        }
    }

    @ViewBuilder
    private var navigationRow: some View {
        if typeSize.isAccessibilitySize {
            // 大きい文字では、期間を 1 行目に分けて切れないようにする
            VStack(spacing: 8) {
                periodTitle
                HStack(spacing: 8) {
                    previousArrow
                    Spacer(minLength: 0)
                    todayButton
                    Spacer(minLength: 0)
                    nextArrow
                }
            }
        } else {
            HStack(spacing: 8) {
                previousArrow
                periodTitle
                nextArrow
                todayButton
            }
        }
    }

    private var periodTitle: some View {
        Text(title)
            .font(.body.weight(.bold))
            .monospacedDigit()
            .lineLimit(typeSize.isAccessibilitySize ? 2 : 1)
            .minimumScaleFactor(0.7)
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
    }

    private var previousArrow: some View { arrow("chevron.left", label: "前へ") { step(-1) } }
    private var nextArrow: some View { arrow("chevron.right", label: "次へ") { step(1) } }

    @ViewBuilder
    private var todayButton: some View {
        if selected != today {
            Button("今日") { selected = today }
                .buttonStyle(.kadaiSecondary)
        }
    }

    private var noticesFailureText: String {
        let text = "休講・教室変更の情報を読み込めませんでした。"
        guard !notices.isEmpty, let at = model.lastSyncedAt else { return text }
        return "\(text)\(Freshness.asOf(at, now: Date()))を表示しています。"
    }

    private func arrow(_ icon: String, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .frame(width: 44, height: 44)
                .background(Theme.card, in: Circle())
                .overlay(Circle().strokeBorder(Theme.line, lineWidth: 1))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }

    private var noticeCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("休講・補講・教室変更").font(.subheadline.weight(.bold))
            ForEach(showsAllNotices ? notices : Array(notices.prefix(3)), id: \.rowID) { n in
                Button {
                    if let d = n.dateFrom { pick(d) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        TagLabel(n.kindLabel, n.kind == "cancel" ? .red : n.kind == "makeup" ? .blue : .yellow)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(CalendarDates.shortName(n.courseName)) \(n.when)").font(.subheadline)
                            if !n.detail.isEmpty {
                                Text(n.detail).font(.footnote).foregroundStyle(Theme.muted)
                            }
                        }
                        .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                    }
                    .padding(.vertical, 10)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            if notices.count > 3 {
                Button {
                    showsAllNotices.toggle()
                } label: {
                    Text(showsAllNotices ? "閉じる" : "ほか\(notices.count - 3)件を見る")
                        .font(.footnote)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                }
            }
        }
        .fullCard()
    }

    // MARK: - 操作と読み込み

    private func step(_ n: Int) {
        switch mode {
        case .month: selected = CalendarDates.add(selected, months: n)
        case .week: selected = CalendarDates.add(selected, days: 7 * n)
        case .day: selected = CalendarDates.add(selected, days: n)
        }
    }

    private func pick(_ d: String) {
        resetSlide()
        selected = d
        mode = .day
    }

    /// 予定を足した・変えた後は、ほかの範囲の分も古くなっているので捨てる（今の範囲は出したまま読み直す）
    private func changed() {
        loaded = loaded.filter { $0.key == rangeKey }
        fetchedAt = [:]
        noticesFetchedAt = nil
        version += 1
        Task { await model.sync() }
    }

    private func consume(_ target: RouteTarget?) {
        switch target {
        case .calendarToday:
            mode = .week
            selected = today
            showsQuarter = false
        case .calendarDay(let d):
            selected = d
            mode = .day
            showsQuarter = false
        case .timetable:
            mode = .week
            quarter = nil
            showsQuarter = true
        default:
            return
        }
        resetSlide()
        path = []
        model.pendingTarget = nil
    }

    private func reload() async {
        await load(force: true)
        await loadNotices(force: true)
    }

    private func isFresh(_ date: Date?) -> Bool {
        guard let date else { return false }
        return Date().timeIntervalSince(date) < Self.reuseInterval
    }

    private func load(force: Bool = false) async {
        let r = range
        let key = rangeKey
        if !force, loaded[key] != nil, isFresh(fetchedAt[key]) {
            errorText = nil
            return
        }
        // 端末に残っている分があれば先に出す（圏外でも見られる）
        if loaded[key] == nil, let stored = storedDays(start: r.start, end: r.end) { loaded[key] = stored }
        guard let api = model.services.api() else { return }
        do {
            let fresh = try await api.fetchCalendar(start: r.start, end: r.end)
            loaded[key] = fresh
            fetchedAt[key] = Date()
            errorText = nil
        } catch {
            if Task.isCancelled { return }
            let text = model.message(for: error)
            errorText = loaded[key] == nil ? text : "\(text)（前に読み込んだ内容を表示しています）"
        }
    }

    private func storedDays(start: String, end: String) -> [CalendarDay]? {
        let all = ((try? model.services.db.calendarDays()) ?? []).compactMap(CalendarDay.fromStored)
        let inRange = all.filter { $0.date >= start && $0.date <= end }
        return inRange.count == CalendarDates.days(from: start, to: end).count ? inRange : nil
    }

    private func loadNotices(force: Bool = false) async {
        if !force, !noticesFailed, isFresh(noticesFetchedAt) { return }
        // 端末に残っている分があれば先に出す（圏外でも見られる）
        if notices.isEmpty, noticesFetchedAt == nil { notices = (try? model.services.db.classNotices()) ?? [] }
        guard let api = model.services.api() else { return }
        do {
            notices = try await api.fetchClassNotices()
            noticesFetchedAt = Date()
            noticesFailed = false
        } catch {
            if Task.isCancelled { return }
            _ = model.message(for: error)
            noticesFailed = true
        }
    }
}
