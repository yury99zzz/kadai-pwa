import KadaiCore
import SwiftUI

/// 週の時間割とQの時間割の、1 コマの箱
struct ClassBox: View {
    let name: String
    let rooms: String
    let courseId: Int
    @EnvironmentObject private var model: AppModel
    var certain = true
    var cancelled = false
    var makeup = false
    var roomChanged = false
    var hint = false
    var notes: [String] = []
    /// 一覧（大きい文字）では省かずに出す
    var full = false
    /// 読み上げで先に言う曜日（「月」）と時限
    var weekday = ""
    var period = 0

    /// 7列の狭いマスでは「39号／館301」と割れるので、「39-301」と短くする
    private var shownRooms: String {
        full ? rooms : rooms.replacingOccurrences(of: #"(\d+)号館(?=\d)"#, with: "$1-", options: .regularExpression)
    }

    private var spoken: String {
        CalendarPresentation.lessonLabel(
            weekday: weekday, period: period, name: name, rooms: rooms, certain: certain,
            cancelled: cancelled, makeup: makeup, roomChanged: roomChanged, hint: hint, notes: notes
        )
    }

    @ViewBuilder
    private var roomLine: some View {
        if !cancelled && !rooms.isEmpty {
            Text(shownRooms)
                .font(.subheadline.bold())
                .monospacedDigit()
                .minimumScaleFactor(full ? 1 : 0.75)
        }
    }

    var body: some View {
        let color = Theme.courseDot(courseId, among: model.courses.filter(\.selected).map(\.id))
        let shape = RoundedRectangle(cornerRadius: Theme.tagRadius, style: .continuous)
        VStack(alignment: .leading, spacing: 2) {
            // 狭いマスでは、いちばん知りたい教室を先に出す
            if !full { roomLine }
            Text(CalendarDates.shortName(name))
                .font(.caption2.weight(.bold))
                .strikethrough(cancelled)
                .foregroundStyle(cancelled ? Theme.muted : Color.primary)
                .lineLimit(full ? nil : 2)
            if cancelled { TagLabel("休講", .red) }
            if makeup { TagLabel("補講", .blue) }
            if !cancelled && roomChanged { TagLabel("変更", .yellow) }
            if full { roomLine }
            if hint { TagLabel("試験?") }
            ForEach(notes, id: \.self) { note in
                Text(note).font(.caption2.weight(.semibold))
            }
            Spacer(minLength: 0)
        }
        .padding(3)
        .padding(.leading, 3)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(color.opacity(cancelled ? 0.07 : 0.14))
        .overlay(alignment: .leading) { color.frame(width: 3) }
        .clipShape(shape)
        .overlay(
            shape.strokeBorder(
                roomChanged ? Theme.warningAmber : color.opacity(certain ? 0 : 0.75),
                style: StrokeStyle(lineWidth: roomChanged ? 2 : 1, dash: certain ? [] : [3, 2])
            )
        )
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }
}

private let timeColumnWidth: CGFloat = 34

struct WeekGridView: View {
    let start: String
    let byDate: [String: CalendarDay]
    let today: String
    let onPick: (String) -> Void

    @Environment(\.dynamicTypeSize) private var typeSize

    private var dates: [String] { (0..<7).map { CalendarDates.add(start, days: $0) } }

    var body: some View {
        if typeSize.isAccessibilitySize {
            list
        } else {
            // 7列に収めるので、マス目の中の文字の拡大は抑える
            grid.dynamicTypeSize(...DynamicTypeSize.xLarge)
        }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 12) {
            let shown = dates.filter { !(byDate[$0]?.classes.isEmpty ?? true) }
            if shown.isEmpty {
                Text("この週の授業はありません。").font(.subheadline).foregroundStyle(Theme.muted)
            }
            ForEach(shown, id: \.self) { date in
                VStack(alignment: .leading, spacing: 6) {
                    Button(CalendarDates.title(date)) { onPick(date) }
                        .buttonStyle(.plain)
                        .font(.headline)
                        .frame(minHeight: 44)
                        .accessibilityHint("1日で見る")
                    ForEach(Array((byDate[date]?.classes ?? []).enumerated()), id: \.offset) { _, c in
                        if c.periodNo > 0 {
                            Text("\(c.periodNo)限").font(.subheadline).foregroundStyle(Theme.muted)
                        }
                        link(year: c.year, code: c.code) {
                            ClassBox(
                                name: c.name, rooms: c.rooms, courseId: c.courseId, certain: c.certain, cancelled: c.isCancelled,
                                makeup: c.isMakeup, roomChanged: c.roomChanged, hint: c.hasHint, full: true,
                                weekday: CalendarDates.weekdayLabels[CalendarDates.weekday(of: date)], period: c.periodNo
                            )
                            .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var grid: some View {
        // 土日は授業（補講など）がある時だけ、時限は使っている所までだけ出す
        let columns = CalendarDates.weekColumns(dates.map { byDate[$0]?.classes.count ?? 0 })
        let periods = CalendarDates.weekPeriods(dates.flatMap { byDate[$0]?.classes.map(\.periodNo) ?? [] })
        return VStack(spacing: 3) {
            HStack(alignment: .top, spacing: 3) {
                Color.clear.frame(width: timeColumnWidth, height: 1)
                ForEach(columns, id: \.self) { i in header(dates[i], index: i) }
            }
            ForEach(Array(periods.enumerated()), id: \.offset) { row, p in
                HStack(spacing: 3) {
                    VStack(spacing: 1) {
                        Text(p.no == 0 ? "他" : "\(p.no)").font(.subheadline.weight(.bold))
                        if !p.start.isEmpty { Text(p.start).font(.caption2) }
                    }
                    .monospacedDigit()
                    .foregroundStyle(Theme.muted)
                    .frame(width: timeColumnWidth)
                    ForEach(columns, id: \.self) { i in cell(dates[i], index: i, period: p.no, row: row) }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func header(_ date: String, index: Int) -> some View {
        Button { onPick(date) } label: {
            VStack(spacing: 1) {
                Text(CalendarDates.weekdayLabels[index]).font(.caption.weight(.bold))
                Text(CalendarDates.short(date)).font(.caption2).monospacedDigit()
                if let holiday = byDate[date]?.holiday {
                    Text(holiday).font(.caption2).lineLimit(1)
                }
            }
            .foregroundStyle(date == today ? Theme.accent : Color.primary)
            .frame(maxWidth: .infinity, minHeight: 44)
            .background(date == today ? Theme.accentSoft : .clear, in: RoundedRectangle(cornerRadius: Theme.tagRadius))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(CalendarDates.title(date))を1日で見る")
    }

    @ViewBuilder
    private func cell(_ date: String, index: Int, period: Int, row: Int) -> some View {
        let day = byDate[date]
        let classes = day?.classes.filter { $0.periodNo == period } ?? []
        if let day, day.status != "class", classes.isEmpty {
            Text(row == 0 && index < 5 ? (day.status == "no_class" ? day.label ?? "授業なし" : "授業期間外") : "")
                .font(.caption2)
                .foregroundStyle(Theme.muted)
                .padding(3)
                .frame(maxWidth: .infinity, minHeight: 64, maxHeight: .infinity, alignment: .topLeading)
        } else {
            // 空いているコマには地も枠も付けない（授業のある所だけが目に入るように）
            VStack(spacing: 2) {
                ForEach(Array(classes.enumerated()), id: \.offset) { _, c in
                    link(year: c.year, code: c.code) {
                        ClassBox(
                            name: c.name, rooms: c.rooms, courseId: c.courseId, certain: c.certain, cancelled: c.isCancelled,
                            makeup: c.isMakeup, roomChanged: c.roomChanged, hint: c.hasHint,
                            weekday: CalendarDates.weekdayLabels[index], period: c.periodNo
                        )
                    }
                }
            }
            .frame(maxWidth: .infinity, minHeight: 64, maxHeight: .infinity, alignment: .top)
        }
    }
}

/// シラバスが分かる授業は、押すと開く
@ViewBuilder
private func link<Content: View>(year: Int?, code: String?, @ViewBuilder content: () -> Content) -> some View {
    if let year, let code {
        NavigationLink(value: CalendarRoute.syllabus(year: year, code: code)) { content() }
            .buttonStyle(.plain)
    } else {
        content()
    }
}

struct MonthGridView: View {
    let start: String
    let end: String
    let month: String
    let byDate: [String: CalendarDay]
    let today: String
    let selected: String
    let onPick: (String) -> Void

    @EnvironmentObject private var model: AppModel

    private let columns = Array(repeating: GridItem(.flexible(minimum: 0), spacing: 3), count: 7)

    var body: some View {
        let selectedCourses = model.courses.filter(\.selected)
        let ids = selectedCourses.map(\.id)
        let assignmentCourses = Dictionary(model.assignments.map { ($0.id, $0.courseId) }, uniquingKeysWith: { first, _ in first })
        let names = Dictionary(grouping: selectedCourses, by: \.name)
        let dotColor: (CalendarDeadline) -> Color = { deadline in
            if let id = assignmentCourses[deadline.id] {
                return Theme.courseDot(id, among: ids)
            }
            if let matches = names[deadline.courseName], matches.count == 1, let course = matches.first {
                return Theme.courseDot(course.id, among: ids)
            }
            // hashValue は起動ごとに変わるため、科目名から固定の番号を作る。
            let seed = deadline.courseName.utf8.reduce(0) { ($0 &* 31) &+ Int($1) }
            return Theme.courseDot(seed, among: [])
        }
        return LazyVGrid(columns: columns, spacing: 3) {
            ForEach(0..<7, id: \.self) { i in
                Text(CalendarDates.weekdayLabels[i])
                    .font(.caption.weight(.bold))
                    .foregroundStyle(i >= 5 ? Theme.muted : Color.primary)
            }
            ForEach(CalendarDates.days(from: start, to: end), id: \.self) { d in cell(d, dotColor: dotColor) }
        }
        .dynamicTypeSize(...DynamicTypeSize.xLarge)
    }

    private func cell(_ d: String, dotColor: @escaping (CalendarDeadline) -> Color) -> some View {
        let day = byDate[d]
        let deadlines = day?.deadlines ?? []
        let dots = deadlines.filter { !$0.done } + deadlines.filter { $0.done }
        let marked = day.map { value in
            !value.items.isEmpty || !value.events.isEmpty || value.holiday != nil ||
            value.status == "no_class" || value.classes.contains {
                $0.isCancelled || $0.isMakeup || $0.roomChanged || $0.hasHint
            }
        } ?? false

        return Button { onPick(d) } label: {
            VStack(spacing: 3) {
                Text("\(CalendarDates.day(d))")
                    .font(.subheadline.weight(.semibold))
                    .monospacedDigit()
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                    .foregroundStyle(d == today ? Theme.onAccent : Color.primary)
                    .frame(width: 28, height: 28)
                    .background(d == today ? Theme.accent : .clear, in: Circle())
                    .padding(3)
                    .overlay(Circle().strokeBorder(d == selected ? Theme.accent : .clear, lineWidth: 2))
                HStack(spacing: 3) {
                    ForEach(dots.prefix(3)) { deadline in
                        DeadlineDot(color: deadline.done ? nil : dotColor(deadline))
                    }
                }
                .frame(height: 6)
                ScheduleMark().opacity(marked ? 1 : 0)
            }
            .frame(maxWidth: .infinity, minHeight: 54)
            .opacity(CalendarDates.month(d) == CalendarDates.month(month) ? 1 : 0.45)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(CalendarPresentation.monthCellLabel(date: d, day: day, isToday: d == today))
        .accessibilityAddTraits(d == selected ? .isSelected : [])
    }
}

private struct DeadlineDot: View {
    let color: Color?

    var body: some View {
        Circle()
            .fill(color ?? Color.clear)
            .overlay(Circle().strokeBorder(color == nil ? Color.gray : .clear, lineWidth: 1.5))
            .frame(width: 6, height: 6)
    }
}

private struct ScheduleMark: View {
    var body: some View {
        Capsule().fill(Theme.muted).frame(width: 14, height: 3)
    }
}

struct MonthLegendView: View {
    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { keys }.fixedSize(horizontal: true, vertical: false)
            VStack(alignment: .leading, spacing: 6) { keys }
        }
        .font(.caption)
        .foregroundStyle(Theme.muted)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var keys: some View {
        HStack(spacing: 4) {
            DeadlineDot(color: Theme.courseDot(0, among: []))
            Text("未提出の締切")
        }
        HStack(spacing: 4) {
            DeadlineDot(color: nil)
            Text("提出済み")
        }
        HStack(spacing: 4) {
            ScheduleMark()
            Text("予定・休講など")
        }
    }
}

/// カレンダーの週表示の中の「クォーターごとの時間割」（休講などを入れない、ふだんの時間割）
struct QuarterTimetableView: View {
    /// nil なら今のQ（サーバーが決める）
    @Binding var quarter: Int?
    let onClose: () -> Void

    @EnvironmentObject private var model: AppModel
    @State private var week: WeekTimetable?
    @State private var errorText: String?
    @State private var attempt = 0
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("クォーターごとの時間割").font(.body.weight(.bold))
                Spacer()
                Button("日付の週に戻る", action: onClose)
                    .buttonStyle(.kadaiSecondary)
                    .controlSize(.small)
            }
            quarterPicker
            if let errorText {
                LoadErrorView(message: errorText) { attempt += 1 }
            }
            // 読み込めない時も、端末に残っている同じQの分は出す
            if let week, errorText == nil || quarter == nil || week.quarter == quarter {
                content(week)
            } else if errorText == nil {
                LoadingView()
            }
        }
        .task(id: "\(quarter ?? 0)|\(attempt)") { await load() }
    }

    private var quarterPicker: some View {
        Picker("クォーター", selection: Binding(get: { quarter ?? week?.quarter ?? 0 }, set: { quarter = $0 })) {
            ForEach(1...4, id: \.self) { q in
                Text(week?.currentQuarter == q ? "\(q)Q・今" : "\(q)Q").tag(q)
            }
        }
        .pickerStyle(.segmented)
    }

    @ViewBuilder
    private func content(_ week: WeekTimetable) -> some View {
        if let year = week.year {
            Text("\(String(year))年度 \(week.quarter)Q（受講しているコースを表示しています）")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
        }
        if week.isEmpty && week.unscheduled.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("このクォーターに表示できる授業がありません。")
                    .font(.subheadline)
            }
            .fullCard()
        }
        if typeSize.isAccessibilitySize {
            list(week)
        } else {
            grid(week).dynamicTypeSize(...DynamicTypeSize.xLarge)
        }
        if !week.unscheduled.isEmpty {
            SectionTitle("曜日・時限が決まっていない授業（集中講義など）")
            VStack(alignment: .leading, spacing: 8) {
                ForEach(week.unscheduled, id: \.courseId) { u in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(u.name).font(.subheadline)
                        Text("\(u.periodText)・\(u.rooms)").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
            }
            .fullCard()
        }
        if week.missingCount > 0 {
            Text("時間割表に見つからないコースが\(week.missingCount)件あります（学部の時間割にない科目か、準備中です）。")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
        }
        Text("授業時間は 1限 9:00〜10:40 / 2限 10:55〜12:35 / 3限 13:25〜15:05 / 4限 15:20〜17:00 / 5限 17:15〜18:55 / 6限 19:05〜20:45。点線の枠は、教室が班などで分かれる科目（候補を表示）です。「変更」の印は、大学のポータルの教室変更で次の授業の教室が変わっているものです。")
            .font(.footnote)
            .foregroundStyle(Theme.muted)
    }

    private func list(_ week: WeekTimetable) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(Array(week.weekdays.enumerated()), id: \.offset) { di, weekday in
                let rows = week.periods.enumerated().flatMap { pi, p in
                    (di < week.cells.count && pi < week.cells[di].count ? week.cells[di][pi] : []).map { (no: p.no, c: $0) }
                }
                if !rows.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("\(weekday)曜日").font(.headline).accessibilityAddTraits(.isHeader)
                        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                            Text("\(row.no)限").font(.subheadline).foregroundStyle(Theme.muted)
                            link(year: row.c.year, code: row.c.code) {
                                ClassBox(
                                    name: row.c.name, rooms: row.c.rooms, courseId: row.c.courseId, certain: row.c.certain,
                                    roomChanged: row.c.roomChanged, notes: row.c.notes, full: true,
                                    weekday: weekday, period: row.no
                                )
                                .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func grid(_ week: WeekTimetable) -> some View {
        VStack(spacing: 3) {
            HStack(spacing: 3) {
                Color.clear.frame(width: timeColumnWidth, height: 1)
                ForEach(week.weekdays, id: \.self) { d in
                    Text(d).font(.caption.weight(.bold)).frame(maxWidth: .infinity)
                }
            }
            ForEach(Array(week.periods.enumerated()), id: \.offset) { pi, p in
                HStack(spacing: 3) {
                    VStack(spacing: 1) {
                        Text("\(p.no)").font(.subheadline.weight(.bold))
                        Text(p.start).font(.caption2)
                        Text(p.end).font(.caption2)
                    }
                    .monospacedDigit()
                    .foregroundStyle(Theme.muted)
                    .frame(width: timeColumnWidth)
                    ForEach(week.weekdays.indices, id: \.self) { di in
                        let cells = di < week.cells.count && pi < week.cells[di].count ? week.cells[di][pi] : []
                        VStack(spacing: 2) {
                            ForEach(cells, id: \.courseId) { c in
                                link(year: c.year, code: c.code) {
                                    ClassBox(
                                        name: c.name, rooms: c.rooms, courseId: c.courseId, certain: c.certain,
                                        roomChanged: c.roomChanged, notes: c.notes,
                                        weekday: di < week.weekdays.count ? week.weekdays[di] : "", period: p.no
                                    )
                                }
                            }
                        }
                        .frame(maxWidth: .infinity, minHeight: 64, maxHeight: .infinity, alignment: .top)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func load() async {
        errorText = nil
        // 端末に残っている分があれば先に出す（圏外でも見られる）
        if let saved = try? model.services.db.weekTimetable(), quarter == nil || saved.quarter == quarter {
            week = saved
        }
        guard let api = model.services.api() else { return }
        do {
            week = try await api.fetchWeekTimetable(quarter: quarter)
        } catch {
            if Task.isCancelled { return }
            errorText = model.message(for: error)
        }
    }
}
