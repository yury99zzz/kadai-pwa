import KadaiCore
import SwiftUI

struct CoursesView: View {
    @EnvironmentObject private var model: AppModel
    @State private var courses: [CourseInfo] = []
    @State private var loading = false
    @State private var saving = false
    @State private var errorMessage: String?
    @State private var savedBanner = false
    @State private var pastExpanded = false

    let onOpenSyllabus: (Int, String) -> Void

    var body: some View {
        List {
            Section {
                Text("チェックしたコースの課題だけが一覧と通知に出ます。Qが変わると、新しいQのコースに自動でチェックが入ります（外したものはそのまま）。")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .listRowBackground(Color.clear)
            }

            if let errorMessage {
                Section {
                    Label(errorMessage, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(Theme.dangerRed)
                }
            }

            if savedBanner {
                Section {
                    Label("保存しました。", systemImage: "checkmark.circle.fill")
                        .font(.footnote)
                        .foregroundStyle(.green)
                }
            }

            if loading && courses.isEmpty {
                Section {
                    HStack {
                        Spacer()
                        ProgressView()
                        Spacer()
                    }
                }
            } else if courses.isEmpty {
                Section {
                    ContentUnavailableView(
                        "コースがまだありません",
                        systemImage: "books.vertical",
                        description: Text("まだコースを取得できていません。少し待ってから開き直してください。")
                    )
                    .listRowBackground(Color.clear)
                }
            } else {
                let current = courses.filter { $0.isCurrent }
                let other = courses.filter { !$0.isCurrent && !$0.isPast }
                let past = courses.filter { $0.isPast }

                if !current.isEmpty {
                    Section("今のQ") {
                        ForEach(current, id: \.id) { courseRow($0) }
                    }
                }
                if !other.isEmpty {
                    Section("そのほか") {
                        ForEach(other, id: \.id) { courseRow($0) }
                    }
                }
                if !past.isEmpty {
                    Section {
                        DisclosureGroup("終わったQ・前年度のコース（\(past.count)件）", isExpanded: $pastExpanded) {
                            ForEach(past, id: \.id) { courseRow($0) }
                        }
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .navigationTitle("受講するコース")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    Task { await save() }
                } label: {
                    if saving {
                        ProgressView()
                    } else {
                        Text("保存").fontWeight(.semibold)
                    }
                }
                .disabled(saving || courses.isEmpty)
            }
        }
        .task {
            if courses.isEmpty {
                courses = model.courses
            }
            await refresh()
        }
    }

    @ViewBuilder
    private func courseRow(_ c: CourseInfo) -> some View {
        let grouped = SyllabusHelper.groupTimetableSlots(c.timetable)
        HStack(alignment: .top, spacing: 12) {
            Button {
                toggle(c.id)
            } label: {
                HStack(alignment: .top, spacing: 10) {
                    Image(systemName: c.selected ? "checkmark.circle.fill" : "circle")
                        .font(.title3)
                        .foregroundStyle(c.selected ? Theme.accent : .secondary)
                        .padding(.top, 1)

                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 4) {
                            Text(c.name)
                                .font(.body)
                                .foregroundStyle(.primary)
                                .multilineTextAlignment(.leading)
                            if !c.termLabel.isEmpty {
                                Text("(\(c.termLabel))")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }

                        ForEach(Array(grouped.enumerated()), id: \.offset) { _, g in
                            Text("\(g.slots.joined(separator: "・"))：\(g.rooms)\(!g.certain && g.rooms.contains("または") ? "（班などで分かれます）" : "")")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.borderless)

            if let year = c.syllabusYear, let code = c.syllabusCode, !code.isEmpty {
                Button("シラバス") {
                    onOpenSyllabus(year, code)
                }
                .font(.caption.weight(.medium))
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
        }
        .padding(.vertical, 2)
    }

    private func toggle(_ id: Int) {
        if let idx = courses.firstIndex(where: { $0.id == id }) {
            courses[idx].selected.toggle()
            savedBanner = false
        }
    }

    private func refresh() async {
        guard let api = model.services.api() else { return }
        loading = true
        defer { loading = false }
        do {
            let fresh = try await api.fetchCourses()
            courses = fresh
            try? model.services.db.updateCourses(fresh)
            model.reload()
            errorMessage = nil
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            if courses.isEmpty {
                errorMessage = "コースを読み込めませんでした（オフライン）"
            }
        }
    }

    private func save() async {
        guard let api = model.services.api() else { return }
        saving = true
        errorMessage = nil
        defer { saving = false }
        do {
            let selectedIds = courses.filter { $0.selected }.map { $0.id }
            let updated = try await api.updateMyCourses(courseIds: selectedIds)
            courses = updated
            try? model.services.db.updateCourses(updated)
            model.reload()
            savedBanner = true
            await model.sync()
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            errorMessage = "保存できませんでした。通信状態を確認してください。"
        }
    }
}
