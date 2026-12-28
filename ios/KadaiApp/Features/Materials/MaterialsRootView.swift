import KadaiCore
import SwiftUI
import PDFKit
import UniformTypeIdentifiers

struct MaterialsRootView: View {
    @EnvironmentObject private var model: AppModel
    private var motion = MotionSettings()
    @State private var covers = CoverFrames()
    @State private var opening: BookOpening?
    @State private var enlarged = false
    @State private var turned = false
    @State private var path: [MaterialsDestination] = []
    @State private var textbooks: [TextbookInfo] = []
    @State private var coverImages: [String: UIImage] = [:]
    @State private var imported: [Int: ImportedBook] = [:]
    @State private var picking = false
    @State private var targetBook: Int?
    @State private var pendingBook: ImportedBook?
    private static let strokeBookType = UTType(exportedAs: "com.yury99zzz.kadai.textbook", conformingTo: .data)
    @State private var rangeBook: ImportedBook?
    @State private var deleting: ImportedBook?
    @State private var importProgress: Double?
    @State private var importTask: Task<Void, Never>?
    @State private var bookError: String?
    private var library: BookLibrary? { model.me?.libraryKey.map { BookLibrary($0) } }
    private var lessons: [TextbookInfo] { textbooks.filter { $0.lesson != nil } }
    @State private var cachedEntries: [CachedMaterialEntry] = []
    /// 保存済みの資料の鍵。行ごとにディスクを読まないようにする
    @State private var savedKeys: Set<String> = []
    /// 取り直せず、端末に残した一覧を出している時の、その一覧を取った時刻
    @State private var textbooksStaleAt: Date?
    @State private var courseStaleAt: [Int: Date] = [:]
    @State private var isOffline = false
    @State private var expandedCourseIds: Set<Int> = []
    @State private var courseMaterials: [Int: CourseMaterialsResponse] = [:]
    @State private var courseErrors: [Int: String] = [:]
    @State private var loadingCourses: Set<Int> = []
    @State private var latest: [Int: LatestMaterial] = [:]
    @State private var roomError: String?
    /// 取れた時刻。タブへ戻るたびの取り直しを間引く
    @State private var textbooksFetchedAt: Date?
    @State private var latestFetchedAt: Date?
    @AppStorage("materials.biologyExpanded") private var biologyExpanded = false
    @AppStorage("materials.savedExpanded") private var savedExpanded = true
    @AppStorage("materials.pastExpanded") private var pastExpanded = false

    /// 今のQの授業を、週のはじめの時限から並べる
    private var currentCourses: [CourseInfo] {
        model.courses
            .filter { $0.selected && !$0.isPast }
            .sorted { (SyllabusHelper.slotOrder($0.timetable), $0.id) < (SyllabusHelper.slotOrder($1.timetable), $1.id) }
    }

    private var pastCourses: [CourseInfo] {
        model.courses.filter { $0.selected && $0.isPast }
    }

    var body: some View {
        NavigationStack(path: $path) {
            // 教科書を一番上に、次に今の授業の資料。たまに使うシラバスは下に置く
            List {
                // 圏外では、開ける保存済みを先に出す
                if isOffline { savedSection }
                textbookSection
                currentSection
                if !isOffline { savedSection }
                pastSection
                linkSection
            }
            .kadaiList()
            .opacity(enlarged && !turned ? 0 : 1)
            .allowsHitTesting(opening == nil)
            .listSectionSpacing(.compact)
            .alert("教室を保存できませんでした", isPresented: Binding(get: { roomError != nil }, set: { if !$0 { roomError = nil } })) {
                Button("OK") { roomError = nil }
            } message: {
                Text(roomError ?? "")
            }
            .navigationTitle("授業")
            .toolbarTitleDisplayMode(.inlineLarge)
            .navigationDestination(for: MaterialsDestination.self) { dest in
                switch dest {
                case .syllabus:
                    SyllabusSearchView { item in
                        path.append(.syllabusDetail(year: item.year, code: item.code))
                    }
                case .syllabusDetail(let year, let code):
                    SyllabusDetailView(year: year, code: code)
                case .viewer(let ref):
                    NativePdfViewerView(ref: ref)
                }
            }
            .refreshable {
                await refreshAll()
            }
            .onReceive(NotificationCenter.default.publisher(for: .materialCacheDidChange).receive(on: RunLoop.main)) { _ in
                reloadCachedEntries()
            }
            .onAppear {
                reloadCachedEntries()
                restoreLists()
                #if DEBUG
                demoOpenTextbook()
                #endif
                consume(model.pendingTarget)
            }
            .onChange(of: path) { _, _ in
                reloadCachedEntries()
            }
            .onChange(of: model.pendingTarget) { _, target in
                consume(target)
            }
            .task {
                await loadTextbooks()
                await loadLatest()
                #if DEBUG
                demoOpenTextbook()
                #endif
            }
        }
        .overlay {
            if let opening, motion.enabled {
                GeometryReader { proxy in
                    let start = opening.frame
                    let bounds = proxy.frame(in: .global)
                    let width = bounds.width * 260 / 300
                    let height = bounds.height * 440 / 580
                    BookCover(image: coverImage(opening.ref.name))
                        .frame(width: enlarged ? width : start.width, height: enlarged ? height : start.height)
                        .rotation3DEffect(.degrees(turned ? -105 : 0), axis: (x: 0, y: 1, z: 0),
                                          anchor: .leading, perspective: 0.5)
                        .opacity(turned ? 0 : 1)
                        .offset(x: enlarged ? (bounds.width - width) / 2 : start.minX - bounds.minX,
                                y: enlarged ? bounds.height * 80 / 580 : start.minY - bounds.minY)
                }
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            }
        }
        .task(id: opening?.id) { await turnCover() }
        .onChange(of: textbooks, initial: true) { _, _ in reloadBooks() }
        .onChange(of: model.me?.libraryKey) { previous, _ in
            importTask?.cancel()
            if let previous, let pendingBook {
                try? FileManager.default.removeItem(at: BookLibrary(previous).file(pendingBook))
            }
            pendingBook = nil
            picking = false
            deleting = nil
            rangeBook = nil
            opening = nil
            path = []
            reloadBooks()
        }
        .fileImporter(isPresented: $picking, allowedContentTypes: targetBook == nil ? [Self.strokeBookType] : [.pdf]) { result in
            switch result {
            case .success(let url): importBook(url, id: targetBook)
            case .failure(let error):
                if (error as NSError).code != NSUserCancelledError { bookError = "ファイルを開けませんでした。" }
            }
        }
        .alert("取り込み済みの教科書を差し替えますか？", isPresented: Binding(
            get: { pendingBook != nil }, set: { if !$0 { pendingBook = nil } }
        ), presenting: pendingBook) { book in
            Button("差し替える", role: .destructive) {
                guard let library else { return }
                do { try finishImport(book, library: library) }
                catch {
                    try? FileManager.default.removeItem(at: library.file(book))
                    bookError = "保存できませんでした。空き容量を確認してください。"
                }
            }
            Button("キャンセル", role: .cancel) {
                if let library { try? FileManager.default.removeItem(at: library.file(book)) }
            }
        } message: { book in
            Text(textbooks.first(where: { $0.templateId == book.id })?.name ?? "教科書")
        }
        .sheet(item: $rangeBook) { book in
            LessonRanges(lessons: lessons, book: book) { ranges in
                guard let library, var updated = library.read(book.id),
                      updated.version == book.version else { throw CocoaError(.fileNoSuchFile) }
                updated.ranges = ranges
                try library.save(updated)
                biologyExpanded = true
                reloadBooks()
            }
        }
        .alert("このPDFと関連する設定を削除しますか？", isPresented: Binding(
            get: { deleting != nil }, set: { if !$0 { deleting = nil } }
        ), presenting: deleting) { book in
            Button("削除", role: .destructive) {
                do { try library?.delete(book); reloadBooks() }
                catch { bookError = "削除できませんでした。" }
            }
            Button("キャンセル", role: .cancel) {}
        }
        .alert("教科書", isPresented: Binding(get: { bookError != nil }, set: { if !$0 { bookError = nil } })) {
            Button("閉じる") { bookError = nil }
        } message: { Text(bookError ?? "") }
        .onDisappear { resetCover() }
        .onChange(of: path) { _, next in
            if let opening, next.last != .viewer(opening.ref) { resetCover() }
        }
        .onChange(of: motion.enabled) { _, enabled in
            guard !enabled, let opening else { return }
            if path.isEmpty { showBook(opening.ref) }
            resetCover()
        }
    }

    private func coverImage(_ name: String) -> UIImage? { coverImages[name] }

    private func resolved(_ id: Int) -> ImportedBook? {
        if let single = imported[id] { return single }
        let full = imported[BookLibrary.whole]
        return full?.ranges[id] == nil ? nil : full
    }

    private func reloadBooks() {
        imported = [:]
        coverImages = [:]
        if model.services.isDemo {
            if let name = textbooks.first?.name {
                coverImages[name] = PDFDocument(data: DemoServer.textbookPDF)?.page(at: 0)?
                    .thumbnail(of: CGSize(width: 126, height: 168), for: .mediaBox)
            }
        } else if let library {
            for id in textbooks.compactMap(\.templateId) + [BookLibrary.whole] {
                imported[id] = library.read(id)
            }
            for book in textbooks {
                if let id = book.templateId, let item = resolved(id) {
                    coverImages[book.name] = UIImage(data: item.cover)
                }
            }
        }
        reloadCachedEntries()
    }

    private func pick(_ id: Int?) {
        guard importTask == nil else { return }
        guard library != nil else { bookError = "オンラインでアカウントを更新してください。"; return }
        targetBook = id
        picking = true
    }

    private func importBook(_ source: URL, id: Int?) {
        guard let library, let owner = model.me?.libraryKey else { return }
        importProgress = 0
        let report: @Sendable (Double) -> Void = { value in
            Task { @MainActor in if importTask != nil { importProgress = value } }
        }
        let allowed = Set(textbooks.compactMap(\.templateId))
        let worker = Task.detached(priority: .userInitiated) {
            try library.prepare(source, target: id, allowed: allowed, progress: report)
        }
        importTask = Task { @MainActor in
            defer { importTask = nil; importProgress = nil }
            do {
                let book = try await withTaskCancellationHandler {
                    try await worker.value
                } onCancel: { worker.cancel() }
                do {
                    guard !Task.isCancelled, model.loggedIn, model.me?.libraryKey == owner else { throw CancellationError() }
                    if library.read(book.id) != nil {
                        pendingBook = book
                        return
                    }
                    try finishImport(book, library: library)
                } catch {
                    try? FileManager.default.removeItem(at: library.file(book))
                    throw error
                }
            } catch is CancellationError {
            } catch {
                bookError = "取り込めませんでした。空き容量、iCloudの接続、PDFの破損やパスワード保護を確認してください。"
            }
        }
    }

    private func finishImport(_ book: ImportedBook, library: BookLibrary) throws {
        try library.save(book, replacing: true)
        reloadBooks()
        let id = book.id
        if id == BookLibrary.whole { rangeBook = book }
        if lessons.contains(where: { $0.templateId == id }) { biologyExpanded = true }
    }

    @ViewBuilder
    private func bookActions(_ id: Int) -> some View {
        Button(imported[id] == nil ? "PDFを追加" : "PDFを差し替える") { pick(id) }
        if let book = imported[id] {
            if id == BookLibrary.whole {
                Button("授業回のページ範囲") { rangeBook = book }
            }
            Button("PDFを削除", role: .destructive) { deleting = book }
        } else if let full = imported[BookLibrary.whole], id > 300, id < 400 {
            Button("授業回のページ範囲") { rangeBook = full }
        }
    }

    private func cover(_ key: String, title: String) -> some View {
        BookCover(image: coverImage(title))
            .frame(width: 42, height: 56)
            .accessibilityHidden(true)
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: {
                covers.frames[key] = $0
            }
    }

    private func open(_ ref: MaterialDocumentRef, key: String) {
        guard opening == nil else { return }
        guard ref.kind == .textbook, motion.enabled, let frame = covers.frames[key], !frame.isEmpty else {
            if ref.kind == .textbook && motion.reduce { showBook(ref) }
            else { path.append(.viewer(ref)) }
            return
        }
        opening = BookOpening(ref: ref, frame: frame)
    }

    private func showBook(_ ref: MaterialDocumentRef) {
        var transaction = Transaction()
        transaction.disablesAnimations = true
        withTransaction(transaction) { path.append(.viewer(ref)) }
    }

    private func resetCover() {
        opening = nil
        enlarged = false
        turned = false
    }

    private func turnCover() async {
        guard let book = opening else { return }
        do {
            try await Task.sleep(for: .milliseconds(16))
            guard opening?.id == book.id else { return }
            withAnimation(HomeMotion.smooth(0.46)) { enlarged = true }
            try await Task.sleep(for: .milliseconds(460))
            guard opening?.id == book.id, path.isEmpty else { return }
            showBook(book.ref)
            // 横移動を止めた遷移と、表紙をめくるアニメーションを別の描画にする。
            try await Task.sleep(for: .milliseconds(20))
            guard opening?.id == book.id, path.last == .viewer(book.ref) else { return }
            withAnimation(.easeInOut(duration: 0.52)) { turned = true }
            try await Task.sleep(for: .milliseconds(520))
            if opening?.id == book.id { resetCover() }
        } catch {}
    }

    #if DEBUG
    /// 画面の確認用：`-kadai-textbook 1` で、最初の教科書を開く
    private func demoOpenTextbook() {
        guard DemoMode.isOn, UserDefaults.standard.bool(forKey: "kadai-textbook"), path.isEmpty,
              let book = textbooks.first else { return }
        path = [.viewer(book.toDocumentRef())]
    }
    #endif

    // MARK: - 一覧の区切り

    @ViewBuilder
    private var currentSection: some View {
        if currentCourses.isEmpty && pastCourses.isEmpty {
            Section {
                ContentUnavailableView(
                    "授業がまだありません",
                    systemImage: "folder",
                    description: Text("受講しているコースをまだ取れていません。下に引っ張ると、もう一度取得します。")
                )
                .listRowBackground(Color.clear)
            }
        } else {
            if currentCourses.isEmpty {
                Section {
                    Text("今のQの授業はありません。").foregroundStyle(Theme.muted)
                } header: {
                    sectionTitle("今のQの授業")
                }
                .kadaiRow()
            }
            ForEach(currentCourses, id: \.id) { course in
                Section {
                    courseRows(course)
                } header: {
                    if course.id == currentCourses.first?.id { sectionTitle("今のQの授業") }
                }
                .kadaiRow()
            }
        }
    }

    @ViewBuilder
    private var textbookSection: some View {
        if !textbooks.isEmpty {
            Section {
                ForEach(TextbookAnswerHelper.groupTextbooks(textbooks)) { entry in
                    switch entry {
                    case .single(let book):
                        textbookRow(book: book, label: book.name)
                    case .biologyGroup(let title, let lessons):
                        MotionDisclosure(isExpanded: $biologyExpanded) {
                            ForEach(Array(lessons.enumerated()), id: \.element.id) { index, lesson in
                                textbookRow(book: lesson.book, label: lesson.label)
                                    .disclosureRow(index)
                            }
                        } label: {
                            HStack {
                                BookCover(image: lessons.compactMap { coverImage($0.book.name) }.first)
                                    .frame(width: 42, height: 56)
                                    .accessibilityHidden(true)
                                Text(title)
                            }
                        }
                    }
                }
            } header: {
                sectionTitle("教科書")
            } footer: {
                if !model.services.isDemo {
                    if let importProgress {
                        ProgressView(value: importProgress)
                        Button("取り込みを中止") { importTask?.cancel() }
                    } else {
                        Menu("ここからインポート・管理") {
                            Button("iOS用ファイルを取り込む") { pick(nil) }
                            Menu("やさしい基礎生物学（1冊まとめて）") { bookActions(BookLibrary.whole) }
                            ForEach(textbooks) { book in
                                if let id = book.templateId {
                                    Menu(book.name) { bookActions(id) }
                                }
                            }
                        }
                        if imported.isEmpty {
                            Text("利用する権利のあるPDFを選んでください。iPhoneアプリはPDFを自動取得しません。PDFと同梱の解答・単語は端末内だけに保存します。長押しで削除できます。")
                        }
                    }
                }
                if let textbooksStaleAt {
                    Text(staleListText(textbooksStaleAt))
                }
            }
            .kadaiRow()
        }
    }

    @ViewBuilder
    private var savedSection: some View {
        if !cachedEntries.isEmpty {
            Section {
                MotionDisclosure(isExpanded: $savedExpanded) {
                    ForEach(Array(cachedEntries.enumerated()), id: \.element.id) { index, entry in
                        savedRow(entry).disclosureRow(index)
                    }
                } label: { Text("端末に保存済み（\(cachedEntries.count)件）") }
            } footer: {
                Text("電波がなくても開けます。")
            }
            .kadaiRow()
        }
    }

    @ViewBuilder
    private var pastSection: some View {
        if !pastCourses.isEmpty {
            Section {
                MotionDisclosure(isExpanded: $pastExpanded) {
                    ForEach(Array(pastCourses.enumerated()), id: \.element.id) { index, course in
                        courseRows(course).disclosureRow(index)
                    }
                } label: { Text("終わったQ・前年度の資料（\(pastCourses.count)件）") }
            }
            .kadaiRow()
        }
    }

    private var linkSection: some View {
        Section {
            NavigationLink(value: MaterialsDestination.syllabus) {
                linkLabel("シラバス", note: "授業を検索して内容・評価方法を見る", icon: "magnifyingglass")
            }
        } footer: {
            Text("学校のプリンターで印刷する時は、学校のパソコンを使ってください（スマホからは印刷できません）。")
        }
        .kadaiRow()
    }

    private func sectionTitle(_ text: String) -> some View {
        SectionTitle(text)
    }

    private func linkLabel(_ title: String, note: String, icon: String) -> some View {
        Label {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.body)
                Text(note).font(.footnote).foregroundStyle(Theme.muted)
            }
        } icon: {
            Image(systemName: icon)
        }
    }

    @ViewBuilder
    private func courseRows(_ course: CourseInfo) -> some View {
        CourseMaterialsSectionView(
            course: course,
            isExpanded: bindingForCourse(course.id),
            latest: latest[course.id],
            response: courseMaterials[course.id],
            isLoading: loadingCourses.contains(course.id),
            errorMessage: courseErrors[course.id],
            staleText: courseStaleAt[course.id].map(staleListText),
            savedKeys: savedKeys,
            onOpenDocument: { path.append(.viewer($0)) },
            onRetry: { Task { await loadCourseMaterials(courseId: course.id) } }
        )
        ForEach(splitSlots(course), id: \.options) { choice in
            roomPicker(course: course, choice: choice)
        }
    }

    private struct RoomSplit {
        let options: [String]
        let chosen: String?
        let slots: [String]
    }

    /// 教室が分かれるコマを、候補の組ごとにまとめる
    private func splitSlots(_ course: CourseInfo) -> [RoomSplit] {
        var out: [RoomSplit] = []
        for s in course.timetable {
            guard let options = s.options, options.count > 1 else { continue }
            if let i = out.firstIndex(where: { $0.options == options }) {
                out[i] = RoomSplit(options: options, chosen: out[i].chosen, slots: out[i].slots + [s.slot])
            } else {
                out.append(RoomSplit(options: options, chosen: s.certain ? s.rooms : nil, slots: [s.slot]))
            }
        }
        return out
    }

    private func roomPicker(course: CourseInfo, choice: RoomSplit) -> some View {
        Menu {
            ForEach(choice.options, id: \.self) { room in
                Button {
                    chooseRoom(course: course, options: choice.options, room: room)
                } label: {
                    if choice.chosen == room { Label(room, systemImage: "checkmark") } else { Text(room) }
                }
            }
            if choice.chosen != nil {
                Button("未選択に戻す") { chooseRoom(course: course, options: choice.options, room: nil) }
            }
        } label: {
            HStack {
                if choice.chosen == nil { Image(systemName: "exclamationmark.circle") }
                Text(choice.chosen == nil ? "自分の教室を選ぶ（\(choice.slots.joined(separator: "・"))）" : "教室を選び直す（\(choice.slots.joined(separator: "・"))）")
                Spacer()
                Image(systemName: "chevron.up.chevron.down")
            }
            .font(.subheadline.weight(choice.chosen == nil ? .semibold : .regular))
            .foregroundStyle(choice.chosen == nil ? Color.primary : Theme.muted)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
    }

    private func chooseRoom(course: CourseInfo, options: [String], room: String?) {
        guard let api = model.services.api() else { return }
        Task {
            do {
                try await api.chooseRoom(courseId: course.id, options: options, room: room)
                await model.sync()
            } catch {
                roomError = model.message(for: error)
            }
        }
    }

    private func savedRow(_ entry: CachedMaterialEntry) -> some View {
        Button {
            open(entry.ref, key: "saved-" + entry.ref.cacheKey)
        } label: {
            HStack(spacing: 12) {
                if entry.ref.kind == .textbook { cover("saved-" + entry.ref.cacheKey, title: entry.ref.name) }
                VStack(alignment: .leading, spacing: 2) {
                    Text(entry.ref.name)
                        .font(.body)
                        .foregroundStyle(.primary)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(TextbookAnswerHelper.formatByteSize(entry.byteSize))
                        .font(.footnote)
                        .foregroundStyle(Theme.muted)
                }
                Spacer(minLength: 0)
                if entry.isPinned {
                    Image(systemName: "pin.fill")
                        .foregroundStyle(Theme.accent)
                        .accessibilityLabel("ピン留め")
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func textbookRow(book: TextbookInfo, label: String) -> some View {
        let ref = book.toDocumentRef()
        let id = book.templateId ?? 0
        let item = resolved(id)
        let isCached = model.services.isDemo || item != nil
        return Button {
            if isCached { open(ref, key: ref.cacheKey) }
            else if book.lesson != nil, let full = imported[BookLibrary.whole] { rangeBook = full }
            else { pick(id) }
        } label: {
            HStack {
                cover(ref.cacheKey, title: book.name)
                VStack(alignment: .leading, spacing: 2) {
                    Text(label)
                        .font(.subheadline)
                        .foregroundStyle(.primary)
                    if !model.services.isDemo, book.companion != nil || id == 400,
                       item?.answers.isEmpty != false {
                        Text("解答と単語は、Web版の「iOS用」から保存したファイルを取り込むと使えます。")
                            .font(.caption)
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    HStack(spacing: 6) {
                        Text(isCached ? TextbookAnswerHelper.formatByteSize(item?.size ?? book.size) : "PDFを追加")
                        if isCached {
                            Label("保存済み", systemImage: "checkmark.circle.fill")
                                .foregroundStyle(Theme.accent)
                        }
                    }
                    .font(.caption)
                    .foregroundStyle(Theme.muted)
                }
                Spacer()
                if isCached { OpenBadge(text: "開く") }
                else { Image(systemName: "plus.circle").foregroundStyle(Theme.accent) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu { if !model.services.isDemo { bookActions(id) } }
    }

    private func bindingForCourse(_ courseId: Int) -> Binding<Bool> {
        Binding(
            get: { expandedCourseIds.contains(courseId) },
            set: { open in
                if open {
                    expandedCourseIds.insert(courseId)
                    Task { await loadCourseMaterials(courseId: courseId) }
                } else {
                    expandedCourseIds.remove(courseId)
                }
            }
        )
    }

    private func consume(_ target: RouteTarget?) {
        guard target == .syllabus else { return }
        path = [.syllabus]
        model.pendingTarget = nil
    }

    private func reloadCachedEntries() {
        cachedEntries = model.services.materialCache.allEntries().filter { $0.ref.kind != .textbook }
        for book in textbooks {
            guard let id = book.templateId, let item = resolved(id) else { continue }
            let ref = book.toDocumentRef()
            cachedEntries.append(CachedMaterialEntry(key: ref.cacheKey, ref: ref, fileName: book.name,
                byteSize: Int64(item.size), savedAt: .distantPast, isPinned: false))
        }
        savedKeys = Set(cachedEntries.map(\.key))
    }

    /// 前に取った一覧を先に出す（圏外で開き直しても、教科書と資料の一覧が消えないように）
    private func restoreLists() {
        let cache = model.services.materialCache
        if textbooks.isEmpty, let saved = cache.loadList([TextbookInfo].self, named: "textbooks") {
            textbooks = saved.value.filter { $0.templateId != nil }
        }
        if latest.isEmpty, let saved = cache.loadList([LatestMaterial].self, named: "latest") {
            latest = Dictionary(saved.value.map { ($0.courseId, $0) }, uniquingKeysWith: { first, _ in first })
        }
    }

    private func refreshAll() async {
        await model.sync()
        await loadTextbooks(force: true)
        await loadLatest(force: true)
        for id in expandedCourseIds {
            await loadCourseMaterials(courseId: id)
        }
        reloadCachedEntries()
    }

    private func isFresh(_ date: Date?) -> Bool {
        guard let date else { return false }
        return Date().timeIntervalSince(date) < 5 * 60
    }

    private func loadTextbooks(force: Bool = false) async {
        if !force, isFresh(textbooksFetchedAt) { return }
        guard let api = model.services.api() else { return }
        do {
            var fresh = try await api.fetchTextbooks()
            let old = model.services.materialCache.loadList([TextbookInfo].self, named: "textbooks")?.value ?? []
            for i in fresh.indices where fresh[i].lesson != nil && !fresh[i].name.contains("（") {
                guard let number = fresh[i].lesson else { continue }
                let pattern = "^やさしい基礎生物学 第0*\(number)回（[0-9]+月[0-9]+日）$"
                if let previous = old.first(where: { $0.name.range(of: pattern, options: .regularExpression) != nil }) {
                    fresh[i].name = previous.name
                }
            }
            textbooks = fresh.filter { $0.templateId != nil }
            textbooksFetchedAt = Date()
            textbooksStaleAt = nil
            isOffline = false
            if model.loggedIn { model.services.materialCache.saveList(textbooks, named: "textbooks") }
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            // 端末に残した一覧を出したままにする
            textbooksStaleAt = model.services.materialCache.loadList([TextbookInfo].self, named: "textbooks")?.savedAt
            if let e = error as? KadaiAPIError, e == .network { isOffline = true }
        }
    }

    private func loadLatest(force: Bool = false) async {
        if !force, isFresh(latestFetchedAt) { return }
        // 取れなくても、コースを開けばこれまでどおり見られる
        guard let list = try? await model.services.api()?.fetchLatestMaterials() else { return }
        latestFetchedAt = Date()
        latest = Dictionary(list.map { ($0.courseId, $0) }, uniquingKeysWith: { first, _ in first })
        if model.loggedIn { model.services.materialCache.saveList(list, named: "latest") }
    }

    private func loadCourseMaterials(courseId: Int) async {
        guard let api = model.services.api() else { return }
        loadingCourses.insert(courseId)
        courseErrors[courseId] = nil
        defer { loadingCourses.remove(courseId) }
        let name = CourseMaterialsScreen.listName(courseId)
        do {
            let fresh = try await api.fetchCourseMaterials(courseId: courseId)
            courseMaterials[courseId] = fresh
            courseStaleAt[courseId] = nil
            if model.loggedIn { model.services.materialCache.saveList(fresh, named: name) }
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            if let saved = model.services.materialCache.loadList(CourseMaterialsResponse.self, named: name) {
                courseMaterials[courseId] = saved.value
                courseStaleAt[courseId] = saved.savedAt
            } else {
                courseErrors[courseId] = "授業資料を読み込めませんでした。"
            }
        }
    }
}

/// 端末に残した一覧を出している時の断り書き
private func staleListText(_ date: Date) -> String {
    "取り直せないため、\(JSTFormat.full(date))に取得した一覧です。"
}

/// 「開く」「取り出す」の小さな札。行全体が押せることを、枠で示す
private struct OpenBadge: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.caption.weight(.semibold))
            .foregroundStyle(Theme.accent)
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .overlay(Capsule().strokeBorder(Theme.lineStrong, lineWidth: 1))
    }
}

struct MaterialCourseLabel: View {
    let courseId: Int
    let name: String
    @EnvironmentObject private var model: AppModel

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Capsule()
                .fill(Theme.courseDot(courseId, among: model.courses.filter(\.selected).map(\.id)))
                .frame(width: 3, height: 13)
                .alignmentGuide(.firstTextBaseline) { $0[.bottom] - 2 }
                .accessibilityHidden(true)
            Text(name)
        }
    }
}

/// 1 科目の授業資料だけを開く画面。課題の詳細や授業の行から、シートで出す
struct CourseMaterialsScreen: View {
    let courseId: Int
    let title: String

    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var response: CourseMaterialsResponse?
    @State private var isLoading = false
    @State private var errorMessage: String?
    @State private var opened: MaterialDocumentRef?
    @State private var staleText: String?
    @State private var savedKeys: Set<String> = []

    /// 端末に残す一覧の名前
    static func listName(_ courseId: Int) -> String { "course-\(courseId)" }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    CourseFilesList(
                        response: response,
                        isLoading: isLoading,
                        errorMessage: errorMessage,
                        staleText: staleText,
                        savedKeys: savedKeys,
                        onOpenDocument: { opened = $0 },
                        onRetry: { Task { await load() } }
                    )
                }
                .kadaiRow()
            }
            .kadaiList()
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    MaterialCourseLabel(courseId: courseId, name: title)
                        .font(.headline)
                        .accessibilityAddTraits(.isHeader)
                }
                ToolbarItem(placement: .cancellationAction) {
                    Button("閉じる") { dismiss() }
                }
            }
            .navigationDestination(item: $opened) { ref in
                NativePdfViewerView(ref: ref)
            }
            .onAppear { reloadSavedKeys() }
            .onReceive(NotificationCenter.default.publisher(for: .materialCacheDidChange).receive(on: RunLoop.main)) { _ in
                reloadSavedKeys()
            }
            .task { await load() }
        }
    }

    private func reloadSavedKeys() {
        savedKeys = Set(model.services.materialCache.allEntries().map(\.key))
    }

    private func load() async {
        guard let api = model.services.api() else { return }
        isLoading = true
        errorMessage = nil
        defer { isLoading = false }
        let cache = model.services.materialCache
        let name = Self.listName(courseId)
        do {
            let fresh = try await api.fetchCourseMaterials(courseId: courseId)
            response = fresh
            staleText = nil
            if model.loggedIn { cache.saveList(fresh, named: name) }
        } catch let e as KadaiAPIError where e == .unauthorized {
            model.handleUnauthorized()
        } catch {
            if let saved = cache.loadList(CourseMaterialsResponse.self, named: name) {
                response = saved.value
                staleText = staleListText(saved.savedAt)
            } else {
                errorMessage = "授業資料を読み込めませんでした。"
            }
        }
    }
}

/// 科目の資料の行の並び（一覧の中に置く）
private struct CourseFilesList: View {
    let response: CourseMaterialsResponse?
    let isLoading: Bool
    let errorMessage: String?
    let staleText: String?
    let savedKeys: Set<String>
    let onOpenDocument: (MaterialDocumentRef) -> Void
    let onRetry: () -> Void

    @State private var backupsExpanded = false

    @ViewBuilder
    var body: some View {
        if isLoading && response == nil {
            HStack {
                Spacer()
                ProgressView()
                Spacer()
            }
        } else if let errorMessage {
            VStack(alignment: .leading, spacing: 6) {
                Text(errorMessage)
                    .font(.footnote)
                    .foregroundStyle(Theme.dangerRed)
                Button("再読み込み", action: onRetry)
                    .font(.caption)
                    .buttonStyle(.kadaiSecondary)
            }
        } else if let response {
            if let staleText {
                Text(staleText)
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            files(response)
        }
    }

    @ViewBuilder
    private func files(_ response: CourseMaterialsResponse) -> some View {
        if !response.unblocked.isEmpty {
            Text("解答表示版")
                .font(.caption.weight(.bold))
                .foregroundStyle(Theme.muted)
            ForEach(Array(response.unblocked.enumerated()), id: \.element.id) { index, u in
                documentButtonRow(
                    ref: u.toDocumentRef(),
                    meta: [TextbookAnswerHelper.formatByteSize(u.size), dateText(u.updatedAt)].filter { !$0.isEmpty }.joined(separator: "  "),
                    badge: "解答表示版",
                    badgeColor: Theme.accent
                )
                .disclosureRow(index)
            }
        }

        if !response.backups.isEmpty {
            MotionDisclosure(isExpanded: $backupsExpanded) {
                ForEach(Array(response.backups.enumerated()), id: \.element.id) { index, b in
                    documentButtonRow(
                        ref: b.toDocumentRef(),
                        meta: [TextbookAnswerHelper.formatByteSize(b.size), dateText(b.backedUpAt)].filter { !$0.isEmpty }.joined(separator: "  "),
                        badge: "バックアップ",
                        badgeColor: Theme.accent
                    )
                    .disclosureRow(index)
                }
            } label: { Text("バックアップ（\(response.backups.count)件）") }
            .font(.caption.weight(.medium))
        }

        if !response.available, let reason = response.reason {
            Text(reason)
                .font(.footnote)
                .foregroundStyle(Theme.muted)
        } else if response.available && response.groups.isEmpty && response.unblocked.isEmpty {
            Text("資料はありません。")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
        }

        if response.available {
            ForEach(Array(response.groups.enumerated()), id: \.offset) { groupIndex, group in
                let start = response.unblocked.count + response.groups.prefix(groupIndex).reduce(0) {
                    $0 + $1.files.count + 1
                }
                Text(group.name)
                    .font(.caption.weight(.bold))
                    .foregroundStyle(Theme.muted)
                    .disclosureRow(start)
                ForEach(Array(group.files.enumerated()), id: \.element.id) { index, file in
                    materialFileRow(file)
                        .disclosureRow(start + 1 + index)
                }
            }
        }
    }

    @ViewBuilder
    private func materialFileRow(_ file: MaterialFile) -> some View {
        let meta = [
            TextbookAnswerHelper.formatByteSize(file.size),
            file.updatedAt.map(dateText) ?? ""
        ].filter { !$0.isEmpty }.joined(separator: "  ")

        if !file.isAccessible {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(file.name)
                        .font(.subheadline)
                        .foregroundStyle(Theme.muted)
                    if !meta.isEmpty {
                        Text(meta)
                            .font(.caption)
                            .foregroundStyle(Theme.muted)
                    }
                }
                Spacer()
                Text("公開前")
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Color(.tertiarySystemFill))
                    .foregroundStyle(Theme.muted)
                    .clipShape(Capsule())
            }
        } else {
            documentButtonRow(
                ref: file.toDocumentRef(),
                meta: meta,
                badge: file.backupId != nil ? "バックアップあり" : nil,
                badgeColor: Theme.accent
            )
        }
    }

    private func documentButtonRow(
        ref: MaterialDocumentRef,
        meta: String,
        badge: String?,
        badgeColor: Color
    ) -> some View {
        Button {
            onOpenDocument(ref)
        } label: {
            HStack {
                VStack(alignment: .leading, spacing: 3) {
                    Text(ref.name)
                        .font(.subheadline)
                        .foregroundStyle(.primary)
                        .multilineTextAlignment(.leading)
                    HStack(spacing: 6) {
                        if !meta.isEmpty {
                            Text(meta)
                                .font(.caption)
                                .foregroundStyle(Theme.muted)
                        }
                        if let badge {
                            Text(badge)
                                .font(.caption2.weight(.medium))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 1)
                                .background(badgeColor.opacity(0.14))
                                .foregroundStyle(badgeColor)
                                .clipShape(Capsule())
                        }
                        if savedKeys.contains(ref.cacheKey) {
                            Label("保存済み", systemImage: "checkmark.circle.fill")
                                .font(.caption2)
                                .foregroundStyle(Theme.accent)
                        }
                    }
                }
                Spacer()
                OpenBadge(text: ref.isPDF ? "開く" : "取り出す")
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
    }

    private func dateText(_ date: Date) -> String {
        let p = JSTFormat.dueParts(date)
        return "\(p.date) \(p.time)"
    }
}

private struct CourseMaterialsSectionView: View {
    let course: CourseInfo
    @Binding var isExpanded: Bool
    let latest: LatestMaterial?
    let response: CourseMaterialsResponse?
    let isLoading: Bool
    let errorMessage: String?
    let staleText: String?
    let savedKeys: Set<String>
    let onOpenDocument: (MaterialDocumentRef) -> Void
    let onRetry: () -> Void

    @Environment(\.dynamicTypeSize) private var typeSize

    @ViewBuilder
    var body: some View {
        MotionDisclosure(isExpanded: $isExpanded) {
            CourseFilesList(
                response: response,
                isLoading: isLoading,
                errorMessage: errorMessage,
                staleText: staleText,
                savedKeys: savedKeys,
                onOpenDocument: onOpenDocument,
                onRetry: onRetry
            )
        } label: {
            VStack(alignment: .leading, spacing: 4) {
                MaterialCourseLabel(courseId: course.id, name: course.name)
                    .font(.body.weight(.semibold))
                if !course.timetable.isEmpty { ClassroomLines(slots: course.timetable) }
            }
            .padding(.vertical, 2)
        }

        // 閉じている時は、いちばん新しい資料だけをすぐ開けるようにする
        if !isExpanded, let latest {
            Button {
                onOpenDocument(latest.toDocumentRef())
            } label: {
                latestLabel(latest)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("最新の資料 \(latest.name)")
        }
    }

    private func latestLabel(_ latest: LatestMaterial) -> some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4)) : AnyLayout(HStackLayout(spacing: 8))
        return layout {
            // 科目名と見分けられるよう、札を付けて一段下げる
            TagLabel("最新の資料")
            Text(latest.name)
                .foregroundStyle(.primary)
                .lineLimit(typeSize.isAccessibilitySize ? nil : 2)
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
            Text(JSTFormat.dueParts(latest.backedUpAt).date)
                .monospacedDigit()
                .foregroundStyle(Theme.muted)
        }
        .font(.subheadline)
        .contentShape(Rectangle())
    }
}

private final class CoverFrames {
    var frames: [String: CGRect] = [:]
}

private struct BookOpening {
    let id = UUID()
    let ref: MaterialDocumentRef
    let frame: CGRect
}

private struct BookCover: View {
    let image: UIImage?

    var body: some View {
        if let image {
            Image(uiImage: image)
                .resizable()
                .scaledToFit()
                .clipShape(RoundedRectangle(cornerRadius: 3))
                .shadow(color: .black.opacity(0.2), radius: 2, y: 1)
        } else {
            RoundedRectangle(cornerRadius: 5)
                .fill(LinearGradient(colors: [
                    Color(red: 143.0 / 255, green: 152.0 / 255, blue: 1),
                    Color(red: 232.0 / 255, green: 121.0 / 255, blue: 249.0 / 255)
                ], startPoint: .topLeading, endPoint: .bottomTrailing))
        }
    }
}
