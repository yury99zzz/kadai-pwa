import KadaiCore
import SwiftUI

/// シラバスの試験の目安から「日を直す」時に、最初から入れておく値
struct ExamPreset {
    var courseId: Int
    var tag: String
    var startTime: String
    var endTime: String
    var examLesson: Int
    var place: String
    var hint: String
}

/// カレンダーの予定を作る・変える画面
struct EventFormView: View {
    let editing: EventEditing
    let onDone: (Bool) -> Void

    @EnvironmentObject private var model: AppModel
    @State private var kind: String
    @State private var title: String
    @State private var date: Date
    @State private var allDay: Bool
    @State private var start: Date
    @State private var hasEnd: Bool
    @State private var end: Date
    @State private var place: String
    @State private var memo: String
    @State private var memberIds: Set<Int>
    @State private var courseId: Int
    @State private var tag: String
    @State private var period: Int
    @State private var people: [Person]?
    @State private var peopleError: String?
    @State private var busy = false
    @State private var errorText: String?
    @State private var asksDelete = false
    /// 開いた時の内容。これと違えば、閉じる前に確かめる
    @State private var baseline: EventInput?
    @State private var asksDiscard = false

    private var isDirty: Bool { baseline.map { $0 != currentInput } ?? false }

    init(editing: EventEditing, onDone: @escaping (Bool) -> Void) {
        self.editing = editing
        self.onDone = onDone
        let ev = editing.event
        let pre = editing.preset
        _kind = State(initialValue: ev?.kind ?? (pre != nil ? "course" : "personal"))
        _title = State(initialValue: ev?.title ?? "")
        _date = State(initialValue: Self.date(day: ev?.day ?? editing.day))
        _allDay = State(initialValue: ev.map { $0.startTime == nil } ?? (pre == nil))
        _start = State(initialValue: Self.time(ev?.startTime ?? pre?.startTime ?? "10:00"))
        let endText = ev?.endTime ?? pre?.endTime
        _hasEnd = State(initialValue: endText != nil)
        _end = State(initialValue: Self.time(endText ?? "11:00"))
        _place = State(initialValue: ev?.place ?? pre?.place ?? "")
        _memo = State(initialValue: ev?.memo ?? "")
        _memberIds = State(initialValue: Set(ev?.members.map(\.id) ?? []))
        _courseId = State(initialValue: ev?.courseId ?? pre?.courseId ?? 0)
        _tag = State(initialValue: ev?.tag ?? pre?.tag ?? "midterm")
        _period = State(initialValue: ev?.periodNo ?? 0)
    }

    private var myCourses: [CourseInfo] {
        model.courses.filter(\.selected).sorted { ($0.isCurrent ? 0 : 1, $0.name) < ($1.isCurrent ? 0 : 1, $1.name) }
    }

    var body: some View {
        NavigationStack {
            Form {
                if let preset = editing.preset {
                    Section {
                        Text("シラバスの目安：\(preset.hint)。正しい日・時刻にして保存すると、目安の代わりにこの予定が出ます。")
                            .font(.footnote)
                            .foregroundStyle(Theme.muted)
                    }
                }
                if editing.event == nil && editing.preset == nil {
                    Section {
                        Picker("予定の種類", selection: $kind) {
                            Text("自分だけ").tag("personal")
                            Text("メンバーと").tag("members")
                            Text("授業の予定").tag("course")
                        }
                        .pickerStyle(.segmented)
                    }
                }
                if kind == "course" { courseSection }
                Section {
                    TextField(kind == "course" ? "タイトル（\(EventTag.label(tag))）" : "タイトル（例：歯医者、勉強会）", text: $title)
                    DatePicker("日付", selection: $date, displayedComponents: .date)
                    Toggle("終日", isOn: $allDay)
                    if !allDay {
                        DatePicker("始まり", selection: $start, displayedComponents: .hourAndMinute)
                        Toggle("終わりの時刻を入れる", isOn: $hasEnd)
                        if hasEnd { DatePicker("終わり", selection: $end, displayedComponents: .hourAndMinute) }
                    }
                    TextField("場所", text: $place)
                    TextField("メモ", text: $memo, axis: .vertical).lineLimit(2...6)
                }
                if kind == "members" { memberSection }
                if let errorText {
                    Section { Text(errorText).font(.footnote).foregroundStyle(Theme.dangerRed) }
                }
                if editing.event != nil {
                    Section {
                        Button("この予定を消す", role: .destructive) { asksDelete = true }.disabled(busy)
                    }
                }
            }
            // 日付と時刻は、端末の設定にかかわらず日本時間で扱う
            .environment(\.timeZone, KadaiDate.jstZone)
            .environment(\.calendar, KadaiDate.jst)
            .environment(\.locale, Locale(identifier: "ja_JP"))
            .navigationTitle(editing.event != nil ? "予定を変える" : editing.preset != nil ? "試験の日を直す" : "予定を追加")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("やめる") {
                        if isDirty { asksDiscard = true } else { onDone(false) }
                    }
                    .disabled(busy)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(editing.event != nil ? "保存" : "追加") { Task { await save() } }.disabled(busy)
                }
            }
            .alert("入力した内容を捨てますか？", isPresented: $asksDiscard) {
                Button("捨てる", role: .destructive) { onDone(false) }
                Button("編集を続ける", role: .cancel) {}
            }
            .alert("「\(editing.event?.title ?? "")」を消しますか？", isPresented: $asksDelete) {
                Button("消す", role: .destructive) { Task { await remove() } }
                Button("やめる", role: .cancel) {}
            } message: {
                Text(editing.event?.kind == "personal" ? "この予定を消します。" : "ほかの人のカレンダーからも消えます。")
            }
        }
        .interactiveDismissDisabled(busy || isDirty)
        .task(id: kind) { await loadPeople() }
        .onAppear {
            if courseId == 0, let first = myCourses.first { courseId = first.id }
            if baseline == nil { baseline = currentInput }
        }
    }

    private var courseSection: some View {
        Section {
            if myCourses.isEmpty {
                Text("受講しているコースがまだありません。").foregroundStyle(Theme.muted)
            } else {
                Picker("授業", selection: $courseId) {
                    ForEach(myCourses, id: \.id) { Text($0.name).tag($0.id) }
                }
            }
            Picker("種類", selection: $tag) {
                ForEach(EventTag.all, id: \.value) { Text($0.label).tag($0.value) }
            }
            .pickerStyle(.segmented)
            if tag == "cancel" {
                Picker("時限", selection: $period) {
                    Text("その日のこの授業すべて").tag(0)
                    ForEach(1...7, id: \.self) { Text("\($0)限").tag($0) }
                }
            }
        } footer: {
            Text("この授業を選んでいる人みんなのカレンダーに出ます（作った人の名前は出ません）。")
        }
    }

    private var memberSection: some View {
        Section("メンバー（選んだ人のカレンダーにも入ります）") {
            if let peopleError {
                Label(peopleError, systemImage: "exclamationmark.triangle").font(.footnote.weight(.semibold))
                Button("もう一度") { Task { await loadPeople() } }
            } else if let people {
                if people.isEmpty { Text("ほかのメンバーがいません。").foregroundStyle(Theme.muted) }
                ForEach(people) { p in
                    Button {
                        if memberIds.contains(p.id) { memberIds.remove(p.id) } else { memberIds.insert(p.id) }
                    } label: {
                        HStack {
                            Text(p.displayName).foregroundStyle(.primary)
                            Spacer()
                            if memberIds.contains(p.id) { Image(systemName: "checkmark").foregroundStyle(Theme.accent) }
                        }
                    }
                    .accessibilityAddTraits(memberIds.contains(p.id) ? .isSelected : [])
                }
            } else {
                ProgressView()
            }
        }
    }

    private func loadPeople() async {
        guard kind == "members", people == nil, let api = model.services.api() else { return }
        peopleError = nil
        do {
            people = try await api.fetchCalendarPeople()
        } catch {
            if Task.isCancelled { return }
            peopleError = model.message(for: error)
        }
    }

    /// 今の入力から作る、サーバーに送る形
    private var currentInput: EventInput {
        let isCourse = kind == "course"
        let examLesson = editing.event?.examLesson ?? editing.preset?.examLesson
        return EventInput(
            kind: kind,
            title: title.trimmingCharacters(in: .whitespacesAndNewlines),
            day: DayAgenda.dayKey(date),
            startTime: allDay ? nil : Self.text(start),
            endTime: allDay || !hasEnd ? nil : Self.text(end),
            place: place.trimmingCharacters(in: .whitespacesAndNewlines),
            memo: memo.trimmingCharacters(in: .whitespacesAndNewlines),
            memberIds: kind == "members" ? memberIds.sorted() : [],
            courseId: isCourse && courseId != 0 ? courseId : nil,
            tag: isCourse ? tag : nil,
            periodNo: isCourse && tag == "cancel" && period != 0 ? period : nil,
            examLesson: isCourse && (tag == "midterm" || tag == "final") ? examLesson : nil
        )
    }

    private func save() async {
        guard let api = model.services.api() else { return }
        let body = currentInput
        busy = true
        errorText = nil
        do {
            if let event = editing.event { try await api.updateEvent(id: event.id, body) } else { try await api.createEvent(body) }
            onDone(true)
        } catch {
            errorText = model.message(for: error)
            busy = false
        }
    }

    private func remove() async {
        guard let api = model.services.api(), let event = editing.event else { return }
        busy = true
        do {
            try await api.deleteEvent(id: event.id)
            onDone(true)
        } catch {
            errorText = model.message(for: error)
            busy = false
        }
    }

    private static func date(day: String) -> Date {
        KadaiDate.parse("\(day)T03:00:00Z") ?? Date()
    }

    /// 「13:25」→ 日本時間の固定の日の 13:25
    private static func time(_ text: String) -> Date {
        let p = text.split(separator: ":").compactMap { Int($0) }
        let c = DateComponents(year: 2026, month: 1, day: 5, hour: p.first ?? 10, minute: p.count > 1 ? p[1] : 0)
        return KadaiDate.jst.date(from: c) ?? Date()
    }

    private static func text(_ date: Date) -> String {
        let c = KadaiDate.jst.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }
}
