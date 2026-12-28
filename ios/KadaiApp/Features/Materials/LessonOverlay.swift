import KadaiCore
import PDFKit
import SwiftUI

/// 教科書とは別の PDFView で、資料だけを拡大・ページ移動する。
struct LessonOverlay: View {
    let book: MaterialDocumentRef
    let height: CGFloat
    @Binding var isOpen: Bool
    @EnvironmentObject private var model: AppModel
    @State private var courseID: Int?
    @State private var choosingCourse = false
    @State private var groups: [MaterialGroup] = []
    @State private var file: MaterialFile?
    @State private var loading = true
    @State private var message: String?
    @State private var retry = 0
    @State private var expanded = false
    @State private var started = false
    @State private var initialized = false

    private var courses: [CourseInfo] {
        model.courses.filter(\.selected).sorted { $0.isCurrent && !$1.isCurrent }
    }

    private var key: String { "lesson.\(model.me?.id ?? 0).\(book.cacheKey)" }

    private var selectedID: Int? {
        let saved = courseID ?? UserDefaults.standard.integer(forKey: key + ".course")
        if courses.contains(where: { $0.id == saved }) { return saved }
        func english(_ name: String) -> Bool {
            name.contains("英語") || name.localizedCaseInsensitiveContains("English")
        }
        if english(book.name) || book.name.utf8.allSatisfy({ $0 < 128 }) {
            if let course = courses.first(where: { english($0.name) }) { return course.id }
        }
        return courses.first?.id
    }

    var body: some View {
        ZStack {
            if started { panel }
        }
        .onAppear {
            guard !initialized else { return }
            initialized = true
            isOpen = UserDefaults.standard.bool(forKey: key + ".open")
            if isOpen { start() }
        }
        .onChange(of: isOpen) { _, open in
            guard model.loggedIn else { return }
            UserDefaults.standard.set(open, forKey: key + ".open")
            if open { start() }
        }
    }

    private func start() {
        guard !started else {
            retry += 1
            return
        }
        started = true
        let defaults = UserDefaults.standard
        if let data = defaults.data(forKey: key + ".snapshot"),
           let saved = try? JSONDecoder().decode(MaterialFile.self, from: data),
           saved.canOpenLesson, saved.id == defaults.integer(forKey: key + ".file"),
           courses.isEmpty || selectedID == defaults.integer(forKey: key + ".course") {
            file = saved
        }
    }

    private func select(_ item: MaterialFile?, course: Int) {
        let defaults = UserDefaults.standard
        defaults.set(course, forKey: key + ".course")
        defaults.set(item?.id, forKey: key + ".file")
        defaults.set(item.flatMap { try? JSONEncoder().encode($0) }, forKey: key + ".snapshot")
        file = item
    }

    private var panel: some View {
        VStack(spacing: 0) {
            HStack {
                if let file {
                    Button { select(nil, course: selectedID ?? UserDefaults.standard.integer(forKey: key + ".course")) } label: {
                        HStack {
                            Text(file.name).lineLimit(1)
                            Image(systemName: "chevron.down")
                        }
                    }
                    .accessibilityHint("資料を選び直す")
                } else {
                    Text("授業資料").font(.headline)
                }
                Spacer()
                Button { expanded.toggle() } label: {
                    Image(systemName: expanded ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")
                        .frame(width: 40, height: 44)
                }
                .accessibilityLabel(expanded ? "枠を小さく" : "枠を大きく")
                Button { isOpen = false } label: {
                    Image(systemName: "xmark.circle.fill").frame(width: 40, height: 44)
                }
                .accessibilityLabel("授業資料を閉じる")
            }
            .padding(.horizontal, 12)
            Divider()
            if let file {
                LessonPages(file: file, positionKey: "\(key).page.\(file.id)")
                    .id(file.lessonVersion)
            } else {
                picker
            }
        }
        .frame(height: height * (expanded ? 0.78 : 0.49))
        .background(Theme.card)
        .clipShape(RoundedRectangle(cornerRadius: 18))
        .shadow(color: .black.opacity(0.18), radius: 8, y: 3)
        .padding(8)
        .task(id: "\(key).\(selectedID ?? 0).\(retry)") { await load() }
    }

    private var picker: some View {
        VStack(spacing: 4) {
            if let id = selectedID, let selected = courses.first(where: { $0.id == id }) {
                Button { choosingCourse = true } label: {
                    HStack {
                        MaterialCourseLabel(courseId: id, name: selected.name)
                        Image(systemName: "chevron.down").accessibilityHidden(true)
                    }
                }
                .accessibilityHint("授業を選び直す")
                .sheet(isPresented: $choosingCourse) {
                    NavigationStack {
                        List(courses, id: \.id) { course in
                            Button {
                                if course.id != id {
                                    select(nil, course: course.id)
                                    courseID = course.id
                                    groups = []
                                }
                                choosingCourse = false
                            } label: {
                                HStack {
                                    MaterialCourseLabel(courseId: course.id, name: course.name)
                                    Spacer()
                                    if course.id == id {
                                        Image(systemName: "checkmark").accessibilityHidden(true)
                                    }
                                }
                            }
                            .accessibilityAddTraits(course.id == id ? .isSelected : [])
                        }
                        .navigationTitle("授業")
                        .toolbar {
                            ToolbarItem(placement: .cancellationAction) {
                                Button("閉じる") { choosingCourse = false }
                            }
                        }
                    }
                    .presentationDetents([.medium, .large])
                }
                if loading {
                    ProgressView().frame(maxHeight: .infinity)
                } else if let message {
                    Text(message).font(.callout)
                    Button("もう一度") { retry += 1 }
                } else if groups.isEmpty {
                    Text("PDF・PowerPointの資料はありません。").font(.callout)
                } else {
                    List {
                        ForEach(groups.indices, id: \.self) { index in
                            Section(groups[index].name) {
                                ForEach(groups[index].files) { item in
                                    Button {
                                        select(item, course: id)
                                    } label: {
                                        Label(item.name, systemImage: item.isPDF ? "doc.richtext" : "rectangle.on.rectangle")
                                            .font(.subheadline)
                                    }
                                    .disabled(!item.canOpenLesson)
                                }
                            }
                        }
                    }
                    .listStyle(.plain)
                }
            } else {
                Text("受講中の授業がありません。")
            }
            Spacer(minLength: 0)
        }
    }

    private func lessonGroups(_ response: CourseMaterialsResponse) -> [MaterialGroup] {
        var seen = Set<Int>()
        return response.groups.compactMap { group in
            let files = group.files.filter { $0.isLessonCandidate && seen.insert($0.id).inserted }
            return files.isEmpty ? nil : MaterialGroup(name: group.name, files: files)
        }
    }

    private func load() async {
        groups = []
        loading = true
        message = nil
        guard let id = selectedID, let user = model.me?.id else { return }
        if id != UserDefaults.standard.integer(forKey: key + ".course") { file = nil }
        let cache = model.services.materialCache
        let name = CourseMaterialsScreen.listName(id)
        do {
            guard let api = model.services.api() else { throw KadaiAPIError.unauthorized }
            let response = try await api.fetchCourseMaterials(courseId: id)
            guard !Task.isCancelled, model.loggedIn, model.me?.id == user else { return }
            groups = lessonGroups(response)
            if response.available { cache.saveList(response, named: name) }
            if !response.available && groups.isEmpty {
                message = response.reason ?? "資料を取得できませんでした。"
            } else if id == UserDefaults.standard.integer(forKey: key + ".course") {
                let saved = UserDefaults.standard.integer(forKey: key + ".file")
                let fresh = groups.flatMap(\.files).first { $0.id == saved && $0.canOpenLesson }
                if let file, file.lessonVersion != fresh?.lessonVersion {
                    model.services.materialCache.removeLesson(file, user: user)
                }
                select(fresh, course: id)
            }
        } catch {
            guard !Task.isCancelled else { return }
            if let saved = cache.loadList(CourseMaterialsResponse.self, named: name) {
                groups = lessonGroups(saved.value)
            } else {
                message = "授業資料を取得できませんでした。"
            }
        }
        loading = false
    }
}

private struct LessonPages: View {
    let file: MaterialFile
    let positionKey: String
    @EnvironmentObject private var model: AppModel
    @State private var document: PDFDocument?
    @State private var page = 1
    @State private var failed = false
    @State private var retry = 0

    private func show(_ pdf: PDFDocument) {
        page = min(pdf.pageCount, max(1, ReadingPositionStore().page(for: positionKey) ?? 1))
        document = pdf
    }

    var body: some View {
        VStack(spacing: 0) {
            if let document {
                LessonPDF(document: document, page: page)
                HStack {
                    Button { page -= 1 } label: {
                        Image(systemName: "chevron.left").frame(width: 44, height: 44)
                    }
                    .accessibilityLabel("前のページ")
                    .disabled(page <= 1)
                    if document.pageCount > 1 {
                        Slider(value: Binding(get: { Double(page) }, set: { page = Int($0) }),
                               in: 1...Double(document.pageCount), step: 1)
                            .accessibilityLabel("資料のページ")
                    }
                    Text("\(page) / \(document.pageCount)").monospacedDigit().font(.caption)
                    Button { page += 1 } label: {
                        Image(systemName: "chevron.right").frame(width: 44, height: 44)
                    }
                    .accessibilityLabel("次のページ")
                    .disabled(page >= document.pageCount)
                }
                .padding(.horizontal, 8)
            } else if failed {
                Text("資料を開けませんでした。")
                Button("もう一度") { retry += 1 }
            } else {
                ProgressView(file.isPDF ? "PDFを読み込み中" : "スライドを準備中")
            }
        }
        .frame(maxHeight: .infinity)
        .onChange(of: page) { _, value in
            if model.loggedIn { ReadingPositionStore().save(value, for: positionKey) }
        }
        .task(id: retry) {
            guard document == nil else { return }
            failed = false
            do {
                guard let user = model.me?.id, file.canOpenLesson else { throw KadaiAPIError.unauthorized }
                let cache = model.services.materialCache
                if let data = cache.lessonData(file, user: user) {
                    if let pdf = PDFDocument(data: data), !pdf.isLocked, pdf.pageCount > 0 {
                        show(pdf)
                        return
                    }
                    cache.removeLesson(file, user: user)
                }
                // 通常の資料画面で保存済みの同じ版の PDF もそのまま使う。
                let ref = file.toDocumentRef()
                if file.isPDF, let entry = cache.entry(for: ref),
                   entry.ref.updatedAt == ref.updatedAt, entry.ref.size == ref.size,
                   let url = cache.cachedFileURL(for: ref),
                   let pdf = PDFDocument(url: url), !pdf.isLocked, pdf.pageCount > 0 {
                    show(pdf)
                    return
                }
                guard let api = model.services.api() else { throw KadaiAPIError.unauthorized }
                let data = try await api.lessonPDF(file)
                try Task.checkCancellation()
                guard let pdf = PDFDocument(data: data), !pdf.isLocked, pdf.pageCount > 0 else {
                    throw KadaiAPIError.decoding
                }
                guard model.loggedIn, model.me?.id == user else { return }
                show(pdf)
                cache.saveLessonInBackground(data, file: file, user: user)
            } catch {
                if !Task.isCancelled { failed = true }
            }
        }
    }
}

private struct LessonPDF: UIViewRepresentable {
    let document: PDFDocument
    let page: Int

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.displayMode = .singlePage
        view.autoScales = true
        view.document = document
        return view
    }

    func updateUIView(_ view: PDFView, context: Context) {
        if let target = document.page(at: page - 1), view.currentPage !== target {
            view.go(to: target)
        }
    }
}
