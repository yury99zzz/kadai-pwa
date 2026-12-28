import KadaiCore
import PDFKit
import SwiftUI
import UIKit

enum CompanionDrawerHeight: Equatable {
    case collapsed
    case medium
    case expanded
}

struct PDFOutlineEntry: Identifiable, Equatable {
    let id = UUID()
    let title: String
    let level: Int
    let pageIndex: Int?
}

@MainActor
final class PDFViewerController: ObservableObject {
    @Published var currentPageNumber: Int = 1
    var mapping = PaperPages()
    var span: ClosedRange<Int>?
    var originalLabels: [Int: String] = [:]
    var offset: Int { (span?.lowerBound ?? 1) - 1 }

    private func printed(_ page: PDFPage, number: Int) -> String {
        mapping.label(number + offset, original: span == nil ? page.label : originalLabels[number])
    }

    @Published var totalPages: Int = 0
    @Published var currentPageLabel: String?
    @Published var outlineEntries: [PDFOutlineEntry] = []

    @Published var isSearching = false
    @Published var searchMatches: [PDFSelection] = []
    @Published var activeMatchIndex: Int = 0
    /// 検索し終えた（0 件の知らせを出すため）
    @Published var hasSearched = false
    /// 一致が多すぎて打ち切った
    @Published var isTruncated = false
    /// PDF として開けなかった
    @Published var loadFailed = false

    weak var pdfView: PDFView?
    var onDocumentLoaded: (() -> Void)?
    /// 読んでいたページを覚える資料。開き直している間は nil にして、1 ページ目を覚えないようにする
    var documentKey: String?
    private var searchActive = false

    func goToPage(oneBased: Int) {
        guard let pdfView, let doc = pdfView.document, doc.pageCount > 0 else { return }
        let clamped = min(max(0, oneBased - 1), doc.pageCount - 1)
        if let page = doc.page(at: clamped) {
            pdfView.go(to: page)
        }
    }

    func goToPageLabel(_ label: String, physicalFallback: Bool = true) {
        guard let pdfView, let doc = pdfView.document else { return }
        let target = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !target.isEmpty else { return }

        // 補正済みの区間を優先。重複する紙面番号は後の区間を選ぶ。
        for i in (0..<doc.pageCount).reversed() {
            if let page = doc.page(at: i), printed(page, number: i + 1) == target {
                pdfView.go(to: page)
                return
            }
        }
        if physicalFallback, let num = Int(target) { goToPage(oneBased: num) }
    }

    func startSearch(_ query: String) {
        guard let doc = pdfView?.document else { return }
        doc.cancelFindString()
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            clearSearch()
            return
        }
        isSearching = true
        searchActive = true
        hasSearched = false
        isTruncated = false
        searchMatches = []
        activeMatchIndex = 0
        pdfView?.highlightedSelections = nil
        doc.beginFindString(trimmed, withOptions: [.caseInsensitive])
    }

    func clearSearch() {
        searchActive = false
        pdfView?.document?.cancelFindString()
        isSearching = false
        hasSearched = false
        isTruncated = false
        searchMatches = []
        activeMatchIndex = 0
        pdfView?.highlightedSelections = nil
        pdfView?.clearSelection()
    }

    func focusMatch(at index: Int) {
        guard !searchMatches.isEmpty else { return }
        let safe = (index % searchMatches.count + searchMatches.count) % searchMatches.count
        activeMatchIndex = safe
        let sel = searchMatches[safe]
        pdfView?.setCurrentSelection(sel, animate: true)
        pdfView?.go(to: sel)
    }

    func stepMatch(delta: Int) {
        guard !searchMatches.isEmpty else { return }
        focusMatch(at: activeMatchIndex + delta)
    }

    func syncPageState(remember: Bool = false) {
        guard let pdfView, let doc = pdfView.document else { return }
        totalPages = doc.pageCount
        if let page = pdfView.currentPage {
            currentPageNumber = doc.index(for: page) + 1
            currentPageLabel = printed(page, number: currentPageNumber)
            if remember, let documentKey {
                ReadingPositionStore().save(currentPageNumber, for: documentKey)
            }
        }
    }

    func finishSearch(with matches: [PDFSelection], truncated: Bool) {
        guard searchActive, let doc = pdfView?.document else { return }
        isSearching = false
        hasSearched = true
        isTruncated = truncated
        for s in matches {
            s.color = .systemYellow
        }
        searchMatches = matches
        pdfView?.highlightedSelections = matches
        if !matches.isEmpty {
            // 読んでいる所より後ろの一致から見せる
            let pages = matches.map { match in match.pages.first.map { doc.index(for: $0) } ?? 0 }
            focusMatch(at: PDFSearchPlan.startIndex(matchPages: pages, currentPage: currentPageNumber - 1))
        }
    }

    static func extractOutline(from doc: PDFDocument) -> [PDFOutlineEntry] {
        guard let root = doc.outlineRoot else { return [] }
        var out: [PDFOutlineEntry] = []
        func walk(_ node: PDFOutline, level: Int) {
            guard level <= 6, out.count < 1500 else { return }
            if let label = node.label?.trimmingCharacters(in: .whitespacesAndNewlines), !label.isEmpty {
                let idx = node.destination?.page.map { doc.index(for: $0) }.flatMap { $0 < doc.pageCount ? $0 : nil }
                out.append(PDFOutlineEntry(title: label, level: level, pageIndex: idx))
            }
            for i in 0..<node.numberOfChildren {
                if let child = node.child(at: i) {
                    walk(child, level: level + 1)
                }
            }
        }
        for i in 0..<root.numberOfChildren {
            if let child = root.child(at: i) {
                walk(child, level: 0)
            }
        }
        return out
    }
}

private struct PDFKitDocumentView: UIViewRepresentable {
    let url: URL
    /// 同じ URL の中身が差し替わった回数
    let revision: Int
    let documentKey: String
    @ObservedObject var controller: PDFViewerController

    func makeCoordinator() -> Coordinator {
        Coordinator(controller: controller)
    }

    func makeUIView(context: Context) -> PDFView {
        let view = PDFView()
        view.autoScales = true
        view.displayMode = .singlePageContinuous
        view.displayDirection = .vertical
        view.usePageViewController(false)
        view.backgroundColor = .secondarySystemBackground
        context.coordinator.attach(to: view, url: url, revision: revision, documentKey: documentKey)
        return view
    }

    func updateUIView(_ uiView: PDFView, context: Context) {
        if context.coordinator.loadedURL != url || context.coordinator.loadedRevision != revision {
            context.coordinator.attach(to: uiView, url: url, revision: revision, documentKey: documentKey)
        }
    }

    final class Coordinator: NSObject, PDFDocumentDelegate {
        private weak var controller: PDFViewerController?
        private var observer: NSObjectProtocol?
        var loadedURL: URL?
        var loadedRevision = 0

        private let matchLock = NSLock()
        private var collectedMatches: [PDFSelection] = []
        private var overflowed = false

        init(controller: PDFViewerController) {
            self.controller = controller
        }

        deinit {
            if let observer {
                NotificationCenter.default.removeObserver(observer)
            }
        }

        @MainActor
        func attach(to view: PDFView, url: URL, revision: Int, documentKey: String) {
            loadedURL = url
            loadedRevision = revision
            controller?.pdfView = view
            controller?.documentKey = nil

            if let observer {
                NotificationCenter.default.removeObserver(observer)
                self.observer = nil
            }
            observer = NotificationCenter.default.addObserver(
                forName: .PDFViewPageChanged,
                object: view,
                queue: .main
            ) { [weak controller] _ in
                Task { @MainActor in
                    controller?.syncPageState(remember: true)
                }
            }

            let doc = PDFDocument(url: url)
            if let doc, let span = controller?.span, span.lowerBound >= 1, span.upperBound <= doc.pageCount {
                // Preserve original labels before editing only this in-memory PDFKit document.
                for n in span {
                    controller?.originalLabels[n - span.lowerBound + 1] = doc.page(at: n - 1)?.label
                }
                while doc.pageCount > span.upperBound { doc.removePage(at: doc.pageCount - 1) }
                for _ in 1..<span.lowerBound { doc.removePage(at: 0) }
            }
            doc?.delegate = self
            view.document = doc
            if let doc {
                controller?.outlineEntries = PDFViewerController.extractOutline(from: doc)
            } else {
                controller?.outlineEntries = []
            }
            controller?.syncPageState()
            controller?.onDocumentLoaded?()
            let resume = ReadingPositionStore().page(for: documentKey)
            let failed = doc == nil
            Task { @MainActor [weak controller] in
                controller?.loadFailed = failed
                if let resume { controller?.goToPage(oneBased: resume) }
                controller?.documentKey = documentKey
                controller?.syncPageState()
            }
        }

        func documentDidBeginDocumentFind(_ notification: Notification) {
            matchLock.lock()
            collectedMatches.removeAll()
            overflowed = false
            matchLock.unlock()
        }

        func didMatchString(_ instance: PDFSelection) {
            matchLock.lock()
            if collectedMatches.count < PDFSearchPlan.limit {
                collectedMatches.append(instance)
            } else {
                overflowed = true
            }
            matchLock.unlock()
        }

        func documentDidEndDocumentFind(_ notification: Notification) {
            matchLock.lock()
            let results = collectedMatches
            let truncated = overflowed
            collectedMatches.removeAll()
            matchLock.unlock()

            DispatchQueue.main.async { [weak controller] in
                MainActor.assumeIsolated {
                    controller?.finishSearch(with: results, truncated: truncated)
                }
            }
        }
    }
}

/// 授業資料・180MB超教科書のネイティブ PDFKit ビューア（目次・検索・ページジャンプ・オフラインピン・/PageLabels 連動シート）。
struct NativePdfViewerView: View {
    let ref: MaterialDocumentRef

    @EnvironmentObject private var model: AppModel
    @StateObject private var downloader: MaterialDownloader
    @StateObject private var controller = PDFViewerController()

    @State private var isPinned = false
    @State private var streamPage: Int
    @State private var editingCorrection = false
    @State private var correction = ""
    @State private var correctionError = false
    private var library: BookLibrary? { model.me?.libraryKey.map { BookLibrary($0) } }
    private var localBook: Bool { ref.kind == .textbook && !model.services.isDemo }
    private var physical: Int { controller.currentPageNumber + controller.offset }
    @State private var answers: [String: [String: [String]]] = [:]
    @State private var showCompanion = true
    @State private var showMaterials = false
    @State private var drawerHeight: CompanionDrawerHeight = .collapsed

    @State private var showSearchBar = false
    @State private var searchQuery = ""
    @State private var activeSheet: ModalSheet?
    @State private var pageJumpInput = ""

    private enum ModalSheet: Identifiable {
        case outline
        case pageJump
        case share(URL)
        case quickLook(URL)

        var id: String {
            switch self {
            case .outline: return "outline"
            case .pageJump: return "pageJump"
            case .share(let u): return "share-\(u.path)"
            case .quickLook(let u): return "ql-\(u.path)"
            }
        }
    }

    init(ref: MaterialDocumentRef) {
        self.ref = ref
        _downloader = StateObject(wrappedValue: MaterialDownloader.shared(for: ref))
        // 前に読んでいたページから始める
        _streamPage = State(initialValue: ReadingPositionStore().page(for: ref.cacheKey) ?? 1)
    }

    private var hasAnswers: Bool {
        !answers.isEmpty
    }

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .bottom) {
                contentBody

                LessonOverlay(book: ref, height: geo.size.height, isOpen: $showMaterials)
                    .id("lesson.\(model.me?.id ?? 0).\(ref.cacheKey)")
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                    .opacity(showMaterials && !showSearchBar ? 1 : 0)
                    .allowsHitTesting(showMaterials && !showSearchBar)
                    .accessibilityHidden(!showMaterials || showSearchBar)

                if case .ready = downloader.state, hasAnswers, showCompanion, !showMaterials, !showSearchBar {
                    companionDrawer(maxHeight: geo.size.height)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
            }
        }
        .navigationTitle(ref.name)
        .navigationBarTitleDisplayMode(.inline)
        // 読んでいる間は、紙面を広く取る
        .toolbarVisibility(.hidden, for: .tabBar)
        .toolbar { toolbarContent }
        .alert("PDF \(physical)ページの紙面番号", isPresented: $editingCorrection) {
            TextField("紙面番号", text: $correction).keyboardType(.numberPad)
            Button("保存") { saveCorrection(remove: false) }
            Button("この位置の補正を削除", role: .destructive) { saveCorrection(remove: true) }
            Button("キャンセル", role: .cancel) {}
        } message: {
            Text("このページから次の補正まで適用します。登録済み " +
                controller.mapping.anchors.sorted { $0.key < $1.key }.map { "\($0.key)→\($0.value)" }.joined(separator: "、"))
        }
        .alert("補正を保存できませんでした。正の整数と空き容量を確認してください。", isPresented: $correctionError) {
            Button("閉じる") {}
        }
        .sheet(item: $activeSheet) { sheet in
            switch sheet {
            case .outline:
                PDFOutlineSheet(entries: controller.outlineEntries) { index in
                    controller.goToPage(oneBased: index + 1)
                }
            case .pageJump:
                PageJumpSheet(
                    currentNumber: controller.currentPageNumber,
                    totalPages: controller.totalPages,
                    currentLabel: controller.currentPageLabel,
                    input: $pageJumpInput
                ) { target in
                    controller.goToPageLabel(target)
                }
            case .share(let url):
                FileURLShareSheet(url: url)
            case .quickLook(let url):
                QuickLookPreviewSheet(url: url, title: ref.name)
            }
        }
        .task(id: ref.id) {
            isPinned = model.services.materialCache.entry(for: ref)?.isPinned ?? false
            if localBook || model.services.isDemo {
                startDownload()
            } else if canStream {
                // 従量制の回線では大きいものは全部は取らず、読む所だけを取る
                let cache = model.services.materialCache
                if cache.cachedFileURL(for: ref) != nil {
                    var hold = false
                    if cache.isOutdated(for: ref) {
                        hold = !ref.savesOnOpen(unmetered: await MaterialNetwork.onUnmeteredNetwork())
                    }
                    startDownload(holdsLargeDownloads: hold)
                } else if ref.savesOnOpen(unmetered: await MaterialNetwork.onUnmeteredNetwork()) {
                    startDownload()
                }
            } else {
                startDownload()
            }
            if ref.kind == .textbook {
                await loadTextbookAnswers()
            }
        }
        .onChange(of: streamPage) { _, page in
            ReadingPositionStore().save(page, for: ref.cacheKey)
        }
        .onDisappear {
            controller.clearSearch()
        }
    }

    @ViewBuilder
    private var contentBody: some View {
        switch downloader.state {
        case .idle, .downloading:
            if canStream { streamingView } else { downloadProgressView }
        case .failed where canStream:
            // 全部の保存に失敗しても、読むページは取れることがある
            streamingView
        case .failed(let message):
            ContentUnavailableView {
                Label("開けませんでした", systemImage: "exclamationmark.triangle")
            } description: {
                Text(message)
            } actions: {
                Button("やり直す") { startDownload(force: true) }
                    .buttonStyle(.kadaiPrimary)
            }
        case .ready(let fileURL):
            VStack(spacing: 0) {
                refreshBar
                if ref.isPDF {
                    pdfReadyView(fileURL: fileURL)
                } else {
                    nonPDFReadyView(fileURL: fileURL)
                }
            }
        }
    }

    private func pdfReadyView(fileURL: URL) -> some View {
        VStack(spacing: 0) {
            if showSearchBar {
                searchBar
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
            ZStack(alignment: .topTrailing) {
                PDFKitDocumentView(
                    url: fileURL,
                    revision: downloader.revision,
                    documentKey: localBook ? (model.me?.libraryKey ?? "") + "." + ref.cacheKey : ref.cacheKey,
                    controller: controller
                )
                .ignoresSafeArea(edges: .bottom)

                if controller.loadFailed {
                    brokenFileView
                } else if controller.totalPages > 0 {
                    pageBadge
                        .padding(.top, 10)
                        .padding(.trailing, 12)
                }
            }
        }
    }

    private var brokenFileView: some View {
        ContentUnavailableView {
            Label("開けませんでした", systemImage: "exclamationmark.triangle")
        } description: {
            Text(localBook ? "教科書一覧で長押ししてPDFを差し替えてください。" : "保存したファイルが壊れているようです。電波の良い所で取り直してください。")
        } actions: {
            if !localBook { Button("取り直す") { startDownload(force: true) }.buttonStyle(.kadaiPrimary) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    /// 保存してある版を出している時の、新しい版の知らせ
    @ViewBuilder
    private var refreshBar: some View {
        switch downloader.refresh {
        case .none:
            EmptyView()
        case .available:
            refreshRow("新しい版があります。従量制の回線なので、保存してある版を表示しています。", action: "取り直す")
        case .updating(let fraction):
            HStack(spacing: 12) {
                ProgressView()
                Text("新しく取り直しています\(fraction.map { " \(Int($0 * 100))%" } ?? "…")。保存してある版を表示中です。")
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .font(.caption)
            .foregroundStyle(Theme.muted)
            .padding(.horizontal, 16)
            .padding(.vertical, 6)
        case .failed(let message):
            refreshRow("取り直せないので、保存してある版を表示しています。\(message)", action: "もう一度")
        }
    }

    private func refreshRow(_ text: String, action: String) -> some View {
        HStack(spacing: 12) {
            Text(text).frame(maxWidth: .infinity, alignment: .leading)
            Button(action) { startDownload(force: true) }
                .buttonStyle(.kadaiSecondary)
        }
        .font(.caption)
        .foregroundStyle(Theme.muted)
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
    }

    /// 保存を待たずに開く
    private var canStream: Bool { ref.opensByPages }

    @ViewBuilder
    private var streamingView: some View {
        if let api = model.services.api(), let request = try? api.materialDownloadRequest(for: ref) {
            VStack(spacing: 0) {
                saveStatusBar
                StreamingPDFView(request: request, size: ref.size ?? 0, page: $streamPage)
            }
        }
    }

    private func startDownload(force: Bool = false, holdsLargeDownloads: Bool = false) {
        if localBook {
            guard let id = ref.remoteId, let library, let book = library.resolve(id) else {
                downloader.openLocal(nil)
                return
            }
            controller.mapping = PaperPages(anchors: book.anchors)
            controller.span = book.ranges[id]
            answers = book.answers
            downloader.openLocal(library.file(book))
            return
        }
        downloader.start(
            ref: ref,
            api: model.services.api(),
            cache: model.services.materialCache,
            forceRefresh: force,
            holdsLargeDownloads: holdsLargeDownloads
        )
    }

    private func refetch() {
        startDownload(force: true)
    }

    private var saveStatusBar: some View {
        HStack(spacing: 12) {
            if case .downloading(let fraction, _, _) = downloader.state {
                ProgressView(value: fraction ?? 0).frame(width: 80)
                Text("このまま読めます。裏で保存中\(fraction.map { " \(Int($0 * 100))%" } ?? "…")（終わると検索と目次も使えます）")
                    .frame(maxWidth: .infinity, alignment: .leading)
            } else if case .failed(let message) = downloader.state {
                Text(message).frame(maxWidth: .infinity, alignment: .leading)
                Button("やり直す") { startDownload() }
                    .buttonStyle(.kadaiSecondary)
            } else {
                Text("通信量を抑えるため、読むページだけを取っています。")
                    .frame(maxWidth: .infinity, alignment: .leading)
                Button("保存する") { startDownload() }
                    .buttonStyle(.kadaiSecondary)
            }
        }
        .font(.caption)
        .foregroundStyle(Theme.muted)
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
    }

    private var downloadProgressView: some View {
        VStack(spacing: 16) {
            Spacer()
            Image(systemName: ref.isPDF ? "doc.richtext" : "doc")
                .font(.system(size: 44))
                .foregroundStyle(Theme.accent)
            Text(ref.name)
                .font(.headline)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)

            if case .downloading(let fraction, let received, let expected) = downloader.state {
                VStack(spacing: 8) {
                    if let fraction {
                        ProgressView(value: fraction)
                            .frame(maxWidth: 260)
                    } else {
                        ProgressView()
                    }
                    let recvText = TextbookAnswerHelper.formatByteSize(received)
                    let totalText = expected > 0 ? " / \(TextbookAnswerHelper.formatByteSize(expected))" : ""
                    Text("読み込み中… \(recvText)\(totalText)")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(Theme.muted)
                }
            } else {
                ProgressView("準備中…")
            }

            Button("中止") {
                downloader.cancel()
            }
            .buttonStyle(.kadaiSecondary)
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    private func nonPDFReadyView(fileURL: URL) -> some View {
        VStack(spacing: 16) {
            Spacer()
            Image(systemName: "doc.fill")
                .font(.system(size: 44))
                .foregroundStyle(Theme.accent)
            Text(ref.name)
                .font(.headline)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            HStack(spacing: 12) {
                Button {
                    activeSheet = .quickLook(fileURL)
                } label: {
                    Label("プレビュー", systemImage: "eye")
                }
                .buttonStyle(.kadaiPrimary)

                Button {
                    activeSheet = .share(fileURL)
                } label: {
                    Label("共有・保存", systemImage: "square.and.arrow.up")
                }
                .buttonStyle(.kadaiSecondary)
            }
            Spacer()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    private var pageBadge: some View {
        Button {
            pageJumpInput = controller.currentPageLabel ?? "\(controller.currentPageNumber)"
            activeSheet = .pageJump
        } label: {
            HStack(spacing: 4) {
                if let label = controller.currentPageLabel,
                   label != String(controller.currentPageNumber) {
                    Text("p.\(label) ·")
                        .fontWeight(.semibold)
                }
                Text("\(controller.currentPageNumber)/\(controller.totalPages)")
            }
            .font(.caption.monospacedDigit())
            .frame(minWidth: 44, minHeight: 30)
            .contentShape(Rectangle())
        }
        .buttonStyle(.glass)
        .accessibilityLabel("ページ移動（今は\(controller.currentPageNumber)ページ目、全\(controller.totalPages)ページ）")
    }

    private var searchBar: some View {
        VStack(alignment: .leading, spacing: 4) {
            // 帯には素材を敷かず、入力欄とボタンだけをガラスにする
            GlassEffectContainer(spacing: 8) { searchFieldRow }
            if controller.hasSearched && controller.searchMatches.isEmpty {
                Text("見つかりません")
                    .font(.caption)
                    .foregroundStyle(Theme.muted)
                    .padding(.leading, 12)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Theme.bg)
        .onChange(of: searchQuery) { _, _ in controller.hasSearched = false }
    }

    private func closeSearch() {
        withAnimation(Motion.quick) { showSearchBar = false }
        searchQuery = ""
        controller.clearSearch()
    }

    private var searchFieldRow: some View {
        HStack(spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass")
                    .foregroundStyle(Theme.muted)
                TextField("PDF内を検索", text: $searchQuery)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.search)
                    .onSubmit {
                        controller.startSearch(searchQuery)
                    }
                if !searchQuery.isEmpty {
                    Button {
                        searchQuery = ""
                        controller.clearSearch()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(Theme.muted)
                            .frame(width: 44, height: 30)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel("消去")
                }
            }
            .padding(.horizontal, 12)
            .frame(minHeight: 44)
            .glassEffect(.regular.interactive(), in: Capsule())

            if controller.isSearching {
                ProgressView()
                    .controlSize(.small)
            } else if !controller.searchMatches.isEmpty {
                Text(PDFSearchPlan.countText(
                    active: controller.activeMatchIndex,
                    total: controller.searchMatches.count,
                    truncated: controller.isTruncated
                ))
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(Theme.muted)
                searchButton("chevron.up", label: "前の一致") { controller.stepMatch(delta: -1) }
                searchButton("chevron.down", label: "次の一致") { controller.stepMatch(delta: 1) }
            }

            searchButton("xmark", label: "検索を閉じる") { closeSearch() }
        }
    }

    /// 検索欄の横の丸いガラスのボタン（余白を足して 44pt ほどになる）
    private func searchButton(_ icon: String, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon).frame(width: 24, height: 30)
        }
        .buttonStyle(.glass)
        .buttonBorderShape(.circle)
        .accessibilityLabel(label)
    }

    private func companionDrawer(maxHeight: CGFloat) -> some View {
        TextbookCompanionSheet(
            currentPageLabel: controller.currentPageLabel,
            answers: answers,
            drawerHeight: $drawerHeight,
            maxHeight: maxHeight,
            onJumpToPageLabel: { label in
                controller.goToPageLabel(label, physicalFallback: false)
            }
        )
    }

    @ToolbarContentBuilder
    private var toolbarContent: some ToolbarContent {
        if ref.kind == .textbook {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    if showSearchBar { closeSearch() }
                    showMaterials.toggle()
                } label: {
                    Label("授業資料", systemImage: showMaterials ? "rectangle.on.rectangle.fill" : "rectangle.on.rectangle")
                }
            }
        }
        if case .ready(let fileURL) = downloader.state {
            if ref.isPDF {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    if hasAnswers {
                        Button {
                            withAnimation(Motion.quick) {
                                if showMaterials {
                                    showMaterials = false
                                    showCompanion = true
                                    drawerHeight = .medium
                                } else if showCompanion {
                                    showCompanion = false
                                } else {
                                    showCompanion = true
                                    if drawerHeight == .collapsed { drawerHeight = .medium }
                                }
                            }
                        } label: {
                            Image(systemName: showCompanion ? "text.book.closed.fill" : "text.book.closed")
                        }
                        .accessibilityLabel("単語・解答")
                    }

                    Button {
                        if showSearchBar {
                            closeSearch()
                        } else {
                            withAnimation(Motion.quick) { showSearchBar = true }
                        }
                    } label: {
                        Image(systemName: "magnifyingglass")
                    }
                    .accessibilityLabel("検索")

                    Menu {
                        if !controller.outlineEntries.isEmpty {
                            Button {
                                activeSheet = .outline
                            } label: {
                                Label("目次", systemImage: "list.bullet.indent")
                            }
                        }
                        Button {
                            pageJumpInput = controller.currentPageLabel ?? "\(controller.currentPageNumber)"
                            activeSheet = .pageJump
                        } label: {
                            Label("ページ移動", systemImage: "arrow.right.doc.on.clipboard")
                        }
                        if localBook {
                            Button {
                                correction = controller.currentPageLabel ?? ""
                                editingCorrection = true
                            } label: {
                                Label("紙面ページを補正", systemImage: "number")
                            }
                        } else {
                            Button { togglePin() } label: {
                                Label(isPinned ? "オフラインピンを解除" : "オフラインにピン留め",
                                      systemImage: isPinned ? "pin.slash" : "pin")
                            }
                        }
                        Button {
                            activeSheet = .quickLook(fileURL)
                        } label: {
                            Label("QuickLook で表示", systemImage: "eye")
                        }
                        Button {
                            activeSheet = .share(fileURL)
                        } label: {
                            Label("共有・ファイルに保存", systemImage: "square.and.arrow.up")
                        }
                        if !localBook {
                            Button { refetch() } label: { Label("取り直す", systemImage: "arrow.clockwise") }
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                }
            } else {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button {
                        togglePin()
                    } label: {
                        Image(systemName: isPinned ? "pin.fill" : "pin")
                    }
                    .accessibilityLabel(isPinned ? "オフラインピンを解除" : "オフラインにピン留め")
                    Button {
                        activeSheet = .share(fileURL)
                    } label: {
                        Image(systemName: "square.and.arrow.up")
                    }
                    .accessibilityLabel("共有・ファイルに保存")
                    Button {
                        refetch()
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }
                    .accessibilityLabel("取り直す")
                }
            }
        }
    }

    private func togglePin() {
        let next = !isPinned
        do {
            try model.services.materialCache.setPinned(next, for: ref)
            isPinned = next
            // 置き場が変わるので、表示と共有が指す場所を合わせる
            if let url = model.services.materialCache.cachedFileURL(for: ref) {
                downloader.relocated(to: url)
            }
        } catch {
            // キャッシュ未保存時は無視
        }
    }

    private func saveCorrection(remove: Bool) {
        guard let id = ref.remoteId, let library, var book = library.resolve(id) else { return }
        if remove { book.anchors.removeValue(forKey: physical) }
        else if let value = Int(correction), (1...9_999_999).contains(value) { book.anchors[physical] = value }
        else { correctionError = true; return }
        do {
            try library.save(book)
            controller.mapping = PaperPages(anchors: book.anchors)
            controller.syncPageState()
        } catch { correctionError = true }
    }

    private func loadTextbookAnswers() async {
        guard let id = ref.remoteId, id == 400 || model.services.isDemo,
              let api = model.services.api() else { return }
        let source = library
        if let fresh = try? await api.fetchTextbookAnswers(id: id), !fresh.isEmpty, !Task.isCancelled {
            answers = fresh
            if !model.services.isDemo, let source, var book = source.read(id) {
                book.answers = fresh
                try? source.save(book)
            }
        }
    }
}

private struct PDFOutlineSheet: View {
    let entries: [PDFOutlineEntry]
    let onSelect: (Int) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List(entries) { entry in
                Button {
                    if let idx = entry.pageIndex {
                        onSelect(idx)
                        dismiss()
                    }
                } label: {
                    HStack {
                        Text(entry.title)
                            .font(entry.level == 0 ? .subheadline.weight(.semibold) : .subheadline)
                            .padding(.leading, CGFloat(entry.level) * 14)
                        Spacer()
                        if let idx = entry.pageIndex {
                            Text("p.\(idx + 1)")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(Theme.muted)
                        }
                    }
                }
                .disabled(entry.pageIndex == nil)
            }
            .navigationTitle("目次")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("閉じる") { dismiss() }
                }
            }
        }
    }
}

private struct PageJumpSheet: View {
    let currentNumber: Int
    let totalPages: Int
    let currentLabel: String?
    @Binding var input: String
    let onJump: (String) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("紙面ページ番号 または ページ番号", text: $input)
                        .keyboardType(.asciiCapable)
                        .submitLabel(.go)
                        .onSubmit {
                            submit()
                        }
                } header: {
                    Text("移動先")
                } footer: {
                    Text("現在：\(currentLabel.map { "紙面 p.\($0) / " } ?? "")全 \(totalPages) ページ（\(currentNumber) ページ目）")
                }
            }
            .navigationTitle("ページ移動")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("キャンセル") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("移動") { submit() }
                        .disabled(input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
        .presentationDetents([.height(220)])
    }

    private func submit() {
        onJump(input)
        dismiss()
    }
}
