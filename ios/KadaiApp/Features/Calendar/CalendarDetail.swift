import KadaiCore
import SwiftUI

/// 左に時刻の柱がある 1 行
private struct AgendaLine<Content: View>: View {
    let top: String
    var sub: [String] = []
    @ViewBuilder let content: () -> Content
    @ScaledMetric(relativeTo: .subheadline) private var width: CGFloat = 52
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        // 大きい文字では、時刻を上に置いて中身に横幅いっぱいを使う
        let large = typeSize.isAccessibilitySize
        let layout = large
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
            : AnyLayout(HStackLayout(alignment: .top, spacing: 12))
        layout {
            VStack(alignment: .leading, spacing: 1) {
                Text(top).font(.subheadline.weight(.bold))
                ForEach(sub, id: \.self) { Text($0).font(.caption).foregroundStyle(Theme.muted) }
            }
            .monospacedDigit()
            .frame(width: large ? nil : width, alignment: .leading)
            VStack(alignment: .leading, spacing: 2, content: content)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 10)
        .contentShape(Rectangle())
    }
}

extension EnvironmentValues {
    @Entry var openCalendarAssignment: (String, CGPoint?) -> Void = { _, _ in }
}

struct DeadlineRows: View {
    @Environment(\.openCalendarAssignment) private var openAssignment
    @State private var titles = HomeTitleFrames()
    let day: CalendarDay
    var withDate = false

    var body: some View {
        if !day.deadlines.isEmpty {
            SectionLabel(withDate ? CalendarDates.title(day.date) : "締切")
            ForEach(day.deadlines) { a in
                Button {
                    openAssignment(a.id, titles.origins[a.id])
                } label: {
                    AgendaLine(top: JSTFormat.dueParts(a.dueAt).time, sub: [a.type == "quiz" ? "小テスト" : "課題"]) {
                        Text(a.title)
                            .font(.subheadline)
                            .onGeometryChange(for: CGPoint.self) { $0.frame(in: .global).origin } action: {
                                titles.origins[a.id] = $0
                            }
                            .strikethrough(a.done)
                            .foregroundStyle(a.done ? Theme.muted : Color.primary)
                        Text(CalendarDates.shortName(a.courseName) + (a.done ? "（提出済み）" : ""))
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                    }
                    .multilineTextAlignment(.leading)
                }
                .buttonStyle(.plain)
                Divider()
            }
        }
    }
}

/// 手で入れた予定の 1 行。押すと、メモと「変える・消す」「抜ける」が出る
struct EventRow: View {
    let event: CalendarEvent
    var withDate = false
    let onEdit: (CalendarEvent) -> Void
    let onChanged: () -> Void

    @EnvironmentObject private var model: AppModel
    @State private var isOpen = false
    @State private var asksLeave = false
    @State private var busy = false
    @State private var errorText: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { isOpen.toggle() } label: {
                AgendaLine(
                    top: withDate ? CalendarDates.short(event.day) : event.timeText,
                    sub: withDate
                        ? [CalendarDates.weekdayLabels[CalendarDates.weekday(of: event.day)], event.timeText]
                        : []
                ) {
                    Text(event.title).font(.subheadline)
                    if let who { Text(who).font(.footnote).foregroundStyle(Theme.muted) }
                    if !event.place.isEmpty {
                        Label(event.place, systemImage: "mappin").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
                .multilineTextAlignment(.leading)
            }
            .buttonStyle(.plain)
            .accessibilityValue(isOpen ? "開いています" : "閉じています")

            if isOpen {
                VStack(alignment: .leading, spacing: 8) {
                    if !event.memo.isEmpty { Text(event.memo).font(.footnote).textSelection(.enabled) }
                    if event.mine {
                        Button { onEdit(event) } label: { Label("変える・消す", systemImage: "pencil") }
                            .buttonStyle(.kadaiSecondary)
                            .controlSize(.small)
                    } else if event.kind == "members" {
                        Button("抜ける") { asksLeave = true }
                            .buttonStyle(.kadaiSecondary)
                            .controlSize(.small)
                            .disabled(busy)
                    } else {
                        Text("変えたり消したりできるのは作った人だけです。").font(.footnote).foregroundStyle(Theme.muted)
                    }
                    if let errorText { Text(errorText).font(.footnote).foregroundStyle(Theme.dangerRed) }
                }
                .padding(.bottom, 10)
            }
            Divider()
        }
        .alert("「\(event.title)」から抜けますか？", isPresented: $asksLeave) {
            Button("抜ける", role: .destructive) { Task { await leave() } }
            Button("やめる", role: .cancel) {}
        } message: {
            Text("自分のカレンダーから消えます")
        }
    }

    private var who: String? {
        if event.kind == "course" {
            let period = event.periodNo.map { "（\($0)限）" } ?? ""
            return "\(event.courseName ?? "授業")・\(EventTag.label(event.tag))\(period)"
        }
        if event.kind == "members" {
            let names = event.members.map(\.displayName)
            if event.mine { return "\(names.joined(separator: "・"))と" }
            return "\(event.creatorName ?? "")さんから（\((["自分"] + names.dropFirst()).joined(separator: "・"))）"
        }
        return nil
    }

    private func leave() async {
        guard let api = model.services.api() else { return }
        busy = true
        defer { busy = false }
        do {
            try await api.leaveEvent(id: event.id)
            onChanged()
        } catch {
            errorText = model.message(for: error)
        }
    }
}

struct DayDetailView: View {
    let day: CalendarDay
    let showsTitle: Bool
    let onEdit: (CalendarEvent) -> Void
    let onFix: (ExamPreset) -> Void
    let onChanged: () -> Void

    @EnvironmentObject private var model: AppModel
    @State private var materialsCourse: CourseInfo?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if showsTitle { Text(CalendarDates.title(day.date)).font(.body.weight(.bold)) }
            Text(day.statusText)
                .font(.subheadline.weight(.bold))
                .foregroundStyle(day.status == "class" ? Theme.accent : Theme.muted)
            if let holiday = day.holiday, day.status != "class", day.label != holiday {
                Text("祝日：\(holiday)").font(.footnote).foregroundStyle(Theme.muted)
            }
            if !day.events.isEmpty { Text(day.events.joined(separator: "・")).font(.footnote) }

            if !day.classes.isEmpty {
                SectionLabel("授業")
                ForEach(Array(day.classes.enumerated()), id: \.offset) { _, c in classRow(c) }
            }
            if !day.items.isEmpty {
                SectionLabel("予定")
                ForEach(day.items) { e in EventRow(event: e, onEdit: onEdit, onChanged: onChanged) }
            }
            DeadlineRows(day: day)
            ExamHintsView(day: day, onFix: onFix, onChanged: onChanged)
            if day.classes.isEmpty && day.deadlines.isEmpty && day.events.isEmpty && day.items.isEmpty {
                Text("授業・予定・締切はありません。").font(.subheadline).foregroundStyle(Theme.muted).padding(.top, 8)
            }
        }
        .fullCard()
        .sheet(isPresented: materialsPresented) {
            if let course = materialsCourse {
                CourseMaterialsScreen(courseId: course.id, title: course.name)
            }
        }
    }

    private var materialsPresented: Binding<Bool> {
        Binding(get: { materialsCourse != nil }, set: { if !$0 { materialsCourse = nil } })
    }

    @ViewBuilder
    private func materialsButton(_ c: CalendarClass) -> some View {
        if let course = model.courses.first(where: { $0.id == c.courseId }) {
            Button {
                materialsCourse = course
            } label: {
                Label("この授業の資料", systemImage: "folder")
            }
            .buttonStyle(.kadaiSecondary)
            .controlSize(.small)
            .padding(.bottom, 6)
            .accessibilityLabel("\(CalendarDates.shortName(c.name))の資料")
        }
    }

    @ViewBuilder
    private func classRow(_ c: CalendarClass) -> some View {
        let row = AgendaLine(
            top: c.periodNo == 0 ? "補講" : "\(c.periodNo)限",
            sub: [c.start, c.end.isEmpty ? "" : "〜\(c.end)"].filter { !$0.isEmpty }
        ) {
            Text(CalendarDates.shortName(c.name))
                .font(.subheadline.weight(.semibold))
                .strikethrough(c.isCancelled)
            HStack(spacing: 4) {
                if c.isCancelled { TagLabel("休講", .red) }
                if c.isMakeup { TagLabel("補講", .blue) }
                if c.roomChanged { TagLabel("教室変更", .yellow) }
            }
            // 教室は一番知りたいので大きく
            if !c.isCancelled && !c.rooms.isEmpty { Text(c.rooms).font(.body.weight(.bold)) }
            if let lesson = c.lesson { Text("第\(lesson)回").font(.footnote).foregroundStyle(Theme.muted) }
            if let note = c.note, c.status != "normal" { Text(note).font(.footnote).foregroundStyle(Theme.muted) }
            if c.hasHint, let hint = c.examHint {
                Text("試験の目安（シラバス）：\(hint)").font(.footnote.weight(.semibold))
            }
        }
        .multilineTextAlignment(.leading)

        if let year = c.year, let code = c.code {
            NavigationLink(value: CalendarRoute.syllabus(year: year, code: code)) { row }.buttonStyle(.plain)
        } else {
            row
        }
        materialsButton(c)
        Divider()
    }
}

/// 試験の目安を「この日で確定」「日を直す」「目安を消す（試験はない）」。消したものは「元に戻す」
struct ExamHintsView: View {
    let day: CalendarDay
    let onFix: (ExamPreset) -> Void
    let onChanged: () -> Void

    private enum Ask { case confirm, dismiss }

    @EnvironmentObject private var model: AppModel
    @State private var ask: Ask?
    @State private var target: ExamHintGroup?
    @State private var busy = false
    @State private var errorText: String?

    var body: some View {
        let groups = ExamHintGroup.groups(day)
        if !groups.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                SectionLabel("試験の目安（シラバスの授業計画から）")
                ForEach(Array(groups.enumerated()), id: \.offset) { _, g in row(g) }
                Text("確定すると、この授業を選んでいる人みんなのカレンダーに中間・期末テストとして出ます（作った人の名前は出ません）。")
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
                if let errorText { Text(errorText).font(.footnote).foregroundStyle(Theme.dangerRed) }
            }
            .alert(
                ask == .dismiss ? "目安を消しますか？" : "この日で確定しますか？",
                isPresented: Binding(get: { ask != nil }, set: { if !$0 { ask = nil } }),
                presenting: target
            ) { g in
                if ask == .dismiss {
                    Button("目安を消す", role: .destructive) { dismiss(g) }
                } else {
                    Button("確定する") { confirm(g) }
                }
                Button("やめる", role: .cancel) {}
            } message: { g in
                if ask == .dismiss {
                    Text("\(CalendarDates.shortName(g.first.name))の「\(g.first.examHint ?? "")」の目安を消します。「試験はない」として、この授業を選んでいる人みんなのカレンダーから消えます。あとで元に戻せます。")
                } else {
                    Text("\(CalendarDates.shortName(g.first.name))の\(EventTag.label(g.first.examTag ?? "midterm"))（\(CalendarDates.title(day.date)) \(periods(g))限）。この授業を選んでいる人みんなのカレンダーに出ます。")
                }
            }
        }
    }

    private func periods(_ g: ExamHintGroup) -> String {
        g.periods.map(String.init).joined(separator: "・")
    }

    private func row(_ g: ExamHintGroup) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                TagLabel("目安")
                VStack(alignment: .leading, spacing: 2) {
                    Text("\(CalendarDates.shortName(g.first.name)) \(periods(g))限").font(.subheadline)
                    Text(g.first.examDismissed ? "\(g.first.examHint ?? "")（試験はないとして消しました）" : g.first.examHint ?? "")
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
            }
            HStack(spacing: 8) {
                if g.first.examDismissed {
                    Button { restore(g) } label: { Label("元に戻す", systemImage: "arrow.uturn.backward") }
                        .buttonStyle(.kadaiSecondary)
                } else {
                    Button("この日で確定") { target = g; ask = .confirm }.buttonStyle(.kadaiPrimary)
                    Button("日を直す") { onFix(preset(g)) }.buttonStyle(.kadaiSecondary)
                    Button("目安を消す") { target = g; ask = .dismiss }.buttonStyle(.kadaiSecondary)
                }
            }
            .controlSize(.small)
            .disabled(busy)
        }
    }

    private func preset(_ g: ExamHintGroup) -> ExamPreset {
        ExamPreset(
            courseId: g.first.courseId,
            tag: g.first.examTag ?? "midterm",
            startTime: ExamHintGroup.pad(g.start),
            endTime: ExamHintGroup.pad(g.end),
            examLesson: g.first.examLesson ?? 1,
            place: g.first.rooms,
            hint: g.first.examHint ?? ""
        )
    }

    private func confirm(_ g: ExamHintGroup) {
        let p = preset(g)
        let body = EventInput(
            kind: "course", title: "", day: day.date, startTime: p.startTime, endTime: p.endTime,
            place: p.place, memo: "シラバスの\(p.hint)から確定", courseId: p.courseId, tag: p.tag, examLesson: p.examLesson
        )
        run { try await $0.createEvent(body) }
    }

    private func dismiss(_ g: ExamHintGroup) {
        guard let lesson = g.first.examLesson else { return }
        run { try await $0.dismissExamHint(courseId: g.first.courseId, lesson: lesson) }
    }

    private func restore(_ g: ExamHintGroup) {
        guard let lesson = g.first.examLesson else { return }
        run { try await $0.restoreExamHint(courseId: g.first.courseId, lesson: lesson) }
    }

    private func run(_ operation: @escaping (URLSessionKadaiAPI) async throws -> Void) {
        guard let api = model.services.api() else { return }
        busy = true
        errorText = nil
        Task {
            do {
                try await operation(api)
                onChanged()
            } catch {
                errorText = model.message(for: error)
            }
            busy = false
        }
    }
}

/// 週の表示の下に出す「この週の予定・締切」
struct WeekListView: View {
    let start: String
    let byDate: [String: CalendarDay]
    let onPick: (String) -> Void
    let onEdit: (CalendarEvent) -> Void
    let onChanged: () -> Void

    var body: some View {
        let all = (0..<7).compactMap { byDate[CalendarDates.add(start, days: $0)] }
        let items = all.flatMap(\.items)
        let hints = all.flatMap { day in day.classes.filter(\.hasHint).map { (day: day.date, c: $0) } }
        let withDeadlines = all.filter { !$0.deadlines.isEmpty }
        let withEvents = all.filter { !$0.events.isEmpty || ($0.status == "class" && $0.holiday != nil) }

        VStack(alignment: .leading, spacing: 0) {
            Text("この週の予定").font(.body.weight(.bold))
            if items.isEmpty {
                Text("予定はありません。右上の「＋」で足せます。").font(.subheadline).foregroundStyle(Theme.muted).padding(.top, 4)
            } else {
                ForEach(items) { e in EventRow(event: e, withDate: true, onEdit: onEdit, onChanged: onChanged) }
            }
            if !hints.isEmpty {
                SectionLabel("試験の目安（シラバスの授業計画から）")
                ForEach(Array(hints.enumerated()), id: \.offset) { _, h in
                    Button { onPick(h.day) } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            TagLabel("目安")
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(CalendarDates.shortName(h.c.name)) \(CalendarDates.title(h.day)) \(h.c.periodNo)限").font(.subheadline)
                                Text(h.c.examHint ?? "").font(.footnote).foregroundStyle(Theme.muted)
                            }
                            .multilineTextAlignment(.leading)
                            Spacer(minLength: 0)
                        }
                        .padding(.vertical, 8)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            Text("この週の締切").font(.body.weight(.bold)).padding(.top, 24)
            if withDeadlines.isEmpty {
                Text("締切はありません。").font(.subheadline).foregroundStyle(Theme.muted).padding(.top, 4)
            } else {
                ForEach(withDeadlines, id: \.date) { DeadlineRows(day: $0, withDate: true) }
            }
            if !withEvents.isEmpty {
                SectionLabel("行事・祝日")
                ForEach(withEvents, id: \.date) { d in
                    let names = (d.status == "class" ? [d.label].compactMap { $0 } : []) + d.events
                    Text("\(CalendarDates.title(d.date))　\(names.joined(separator: "・"))").font(.footnote).padding(.top, 2)
                }
            }
        }
        .fullCard()
    }
}
