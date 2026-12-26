import KadaiCore
import SwiftUI

/// コース：表示名、非表示、新しく登録した人の最初のチェック
struct AdminCoursesList: View {
    @EnvironmentObject private var model: AppModel
    @State private var courses: [AdminCourse]?
    @State private var error: String?
    @State private var showsPast = false

    var body: some View {
        AdminList(ready: courses != nil, error: error, reload: load) {
            ForEach((courses ?? []).filter { !$0.isPast }) { course in
                NavigationLink { editor(course) } label: { row(course) }.kadaiRow()
            }
            let past = (courses ?? []).filter(\.isPast)
            if !past.isEmpty {
                Section {
                    Button(showsPast ? "過去のQのコースを隠す" : "過去のQのコースを出す（\(past.count)件）") { showsPast.toggle() }
                        .kadaiRow()
                    if showsPast {
                        ForEach(past) { course in
                            NavigationLink { editor(course) } label: { row(course) }.kadaiRow()
                        }
                    }
                }
            }
        }
    }

    private func row(_ c: AdminCourse) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(c.shownName).font(.body.weight(.semibold))
            HStack(spacing: 6) {
                if c.isCurrent { TagLabel("今のQ", .blue) }
                if c.isHidden { TagLabel("非表示") }
                if c.isDefault { TagLabel("最初からチェック") }
                Text("\(c.selectedCount)人が選択").font(.footnote).foregroundStyle(Theme.muted)
            }
        }
    }

    private func editor(_ course: AdminCourse) -> some View {
        AdminCourseEditor(course: course) { updated in
            if let i = courses?.firstIndex(where: { $0.id == updated.id }) { courses?[i] = updated }
        }
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        do {
            courses = try await api.adminCourses()
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }
}

private struct AdminCourseEditor: View {
    @State var course: AdminCourse
    let changed: (AdminCourse) -> Void
    @EnvironmentObject private var model: AppModel
    @State private var name = ""
    @State private var error: String?
    @State private var busy = false

    var body: some View {
        List {
            if let error {
                Section { Text(error).font(.footnote).foregroundStyle(Theme.dangerRed) }.kadaiRow()
            }
            Section {
                AdminRow("コース名", course.name)
                AdminRow("コースコード", course.courseCode ?? "—")
                if let term = course.termLabel { AdminRow("期", term) }
                AdminRow("選択している人", "\(course.selectedCount)人")
                if !course.isActive { Text("Canvas の一覧から消えたコースです").font(.footnote).foregroundStyle(Theme.muted) }
            }
            .kadaiRow()
            Section {
                TextField(course.name, text: $name)
                Button("表示名を保存") { Task { await patch(displayName: name) } }
                    .disabled(busy || name == (course.displayName ?? ""))
            } header: {
                SectionTitle("表示名（短い名前）")
            }
            .kadaiRow()
            Section {
                Toggle("一覧に出さない（非表示）", isOn: Binding(get: { course.isHidden }, set: { v in Task { await patch(isHidden: v) } }))
                Toggle("新しく登録した人に最初からチェックを入れる", isOn: Binding(get: { course.isDefault }, set: { v in Task { await patch(isDefault: v) } }))
            }
            .disabled(busy)
            .kadaiRow()
        }
        .kadaiList()
        .tint(Theme.accent)
        .navigationTitle(course.shownName)
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { name = course.displayName ?? "" }
    }

    private func patch(displayName: String? = nil, isHidden: Bool? = nil, isDefault: Bool? = nil) async {
        guard let api = model.services.api() else { return }
        busy = true
        defer { busy = false }
        do {
            course = try await api.adminPatchCourse(id: course.id, displayName: displayName, isHidden: isHidden, isDefault: isDefault)
            name = course.displayName ?? ""
            changed(course)
            error = nil
        } catch {
            self.error = model.message(for: error)
        }
    }
}
