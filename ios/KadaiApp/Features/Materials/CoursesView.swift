import KadaiCore
import SwiftUI

struct CoursesView: View {
    @EnvironmentObject private var model: AppModel
    @State private var courses: [CourseInfo] = []
    @State private var loading = false
    @State private var saving = false
    @State private var errorMessage: String?
    @State private var saveFailed = false
    @State private var savedOnce = false
    /// まだ送っていない、選んだコースの一覧。続けて切り替えた時は最後の状態だけを送る
    @State private var wanted: [Int]?
    /// 切り替えた回数。読み込みの間に操作があったかを見分ける
    @State private var edits = 0
    @State private var pastExpanded = false

    let onOpenSyllabus: (Int, String) -> Void

    var body: some View {
        List {
            Section {
                Text("オンのコースの課題だけが、一覧と通知に出ます。Qが変わると、新しいQのコースは自動でオンになります。")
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

            if saveFailed {
                Section {
                    Text("保存できませんでした。通信状態を確認してください。")
                        .font(.footnote)
                        .foregroundStyle(Theme.dangerRed)
                    Button("もう一度保存する") { Task { await flush() } }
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
                if saving || (savedOnce && !saveFailed) {
                    Text(saving ? "保存中…" : "保存しました")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .task {
            if courses.isEmpty {
                courses = model.courses
            }
            await refresh()
        }
    }

    private func courseRow(_ c: CourseInfo) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Toggle(isOn: Binding(get: { c.selected }, set: { setSelected(c.id, $0) })) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(c.name).font(.body)
                    if !c.timetable.isEmpty {
                        ClassroomLines(slots: c.timetable)
                    } else if !c.termLabel.isEmpty {
                        Text(c.termLabel).font(.subheadline).foregroundStyle(.secondary)
                    }
                }
            }
            if let year = c.syllabusYear, let code = c.syllabusCode, !code.isEmpty {
                Button("シラバス") { onOpenSyllabus(year, code) }
                    .font(.subheadline)
                    .buttonStyle(.borderless)
                    .frame(minHeight: 32)
            }
        }
    }

    private func setSelected(_ id: Int, _ on: Bool) {
        guard let idx = courses.firstIndex(where: { $0.id == id }) else { return }
        courses[idx].selected = on
        edits += 1
        wanted = courses.filter { $0.selected }.map { $0.id }
        Task { await flush() }
    }

    private func refresh() async {
        guard let api = model.services.api() else { return }
        loading = true
        defer { loading = false }
        let before = edits
        do {
            let fresh = try await api.fetchCourses()
            // 読み込みの間に切り替えていたら、その操作を古い内容で消さない
            guard edits == before else { return }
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

    /// 切り替えたらすぐ保存する。送っている間の切り替えは、終わってから最後の状態を 1 回で送る
    private func flush() async {
        guard !saving, let api = model.services.api() else { return }
        saving = true
        saveFailed = false
        while let ids = wanted {
            wanted = nil
            do {
                let updated = try await api.updateMyCourses(courseIds: ids)
                try? model.services.db.updateCourses(updated)
                if wanted == nil { courses = updated }
            } catch let e as KadaiAPIError where e == .unauthorized {
                saving = false
                model.handleUnauthorized()
                return
            } catch {
                if wanted == nil { wanted = ids }
                saving = false
                saveFailed = true
                return
            }
        }
        // 同期を待つ間の切り替えも送れるように、先に「保存中」を終える
        saving = false
        savedOnce = true
        model.reload()
        await model.sync()
    }
}
