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
    @Published var totalPages: Int = 0
    @Published var currentPageLabel: String?
    @Published var outlineEntries: [PDFOutlineEntry] = []

    @Published var isSearching = false
    @Published var searchMatches: [PDFSelection] = []
    @Published var activeMatchIndex: Int = 0

    weak var pdfView: PDFView?
    var onDocumentLoaded: (() -> Void)?
    /// 保存が終わって表示を切り替えた時に、読んでいたページへ戻す
    var pendingPage: Int?

    func goToPage(oneBased: Int) {
        guard let pdfView, let doc = pdfView.document, doc.pageCount > 0 else { return }
        let clamped = min(max(0, oneBased - 1), doc.pageCount - 1)
        if let page = doc.page(at: clamped) {
            pdfView.go(to: page)
        }
    }

    func goToPageLabel(_ label: String) {
        guard let pdfView, let doc = pdfView.document else { return }
        let target = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !target.isEmpty else { return }

        // 1. /PageLabels に完全一致するページを探す（教科書の紙面ページ番号対応）
        for i in 0..<doc.pageCount {
            if let page = doc.page(at: i),
               page.label?.trimmingCharacters(in: .whitespacesAndNewlines) == target {
                pdfView.go(to: page)
                return
            }
        }
        // 2. 見つからなければ物理ページ番号として扱う
        if let num = Int(target) {
            goToPage(oneBased: num)
        }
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
        searchMatches = []
        activeMatchIndex = 0
        pdfView?.highlightedSelections = nil
        doc.beginFindString(trimmed, withOptions: [.caseInsensitive])
    }

    func clearSearch() {
        pdfView?.document?.cancelFindString()
        isSearching = false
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

    func syncPageState() {
        guard let pdfView, let doc = pdfView.document else { return }
        totalPages = doc.pageCount
        if let page = pdfView.currentPage {
            currentPageNumber = doc.index(for: page) + 1
            let raw = page.label?.trimmingCharacters(in: .whitespacesAndNewlines)
            currentPageLabel = (raw?.isEmpty == false) ? raw : String(currentPageNumber)
        }
    }

    func finishSearch(with matches: [PDFSelection]) {
        isSearching = false
        for s in matches {
            s.color = .systemYellow
        }
        searchMatches = matches
        pdfView?.highlightedSelections = matches
        if !matches.isEmpty {
            focusMatch(at: 0)
        }
    }

    static func extractOutline(from doc: PDFDocument) -> [PDFOutlineEntry] {
        guard let root = doc.outlineRoot else { return [] }
        var out: [PDFOutlineEntry] = []
        func walk(_ node: PDFOutline, level: Int) {
            guard level <= 6, out.count < 1500 else { return }
            if let label = node.label?.trimmingCharacters(in: .whitespacesAndNewlines), !label.isEmpty {
                let idx = node.destination?.page.map { doc.index(for: $0) }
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
        context.coordinator.attach(to: view, url: url)
        return view
    }

    func updateUIView(_ uiView: PDFView, context: Context) {
        if context.coordinator.loadedURL != url {
            context.coordinator.attach(to: uiView, url: url)
        }
    }

    final class Coordinator: NSObject, PDFDocumentDelegate {
        private weak var controller: PDFViewerController?
        private var observer: NSObjectProtocol?
        var loadedURL: URL?

        private let matchLock = NSLock()
        private var collectedMatches: [PDFSelection] = []

        init(controller: PDFViewerController) {
            self.controller = controller
        }

        deinit {
            if let observer {
                NotificationCenter.default.removeObserver(observer)
            }
        }

        @MainActor
        func attach(to view: PDFView, url: URL) {
            loadedURL = url
            controller?.pdfView = view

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
                    controller?.syncPageState()
                }
            }

            let doc = PDFDocument(url: url)
            doc?.delegate = self
            view.document = doc
            if let doc {
                controller?.outlineEntries = PDFViewerController.extractOutline(from: doc)
            } else {
                controller?.outlineEntries = []
            }
            controller?.syncPageState()
            controller?.onDocumentLoaded?()
            if let page = controller?.pendingPage {
                controller?.pendingPage = nil
                Task { @MainActor [weak controller] in controller?.goToPage(oneBased: page) }
            }
        }

        func documentDidBeginDocumentFind(_ notification: Notification) {
            matchLock.lock()
            collectedMatches.removeAll()
            matchLock.unlock()
        }

        func didMatchString(_ instance: PDFSelection) {
            matchLock.lock()
            if collectedMatches.count < 500 {
                collectedMatches.append(instance)
            }
            matchLock.unlock()
        }

        func documentDidEndDocumentFind(_ notification: Notification) {
            matchLock.lock()
            let results = collectedMatches
            collectedMatches.removeAll()
            matchLock.unlock()

            DispatchQueue.main.async { [weak controller] in
                MainActor.assumeIsolated {
                    controller?.finishSearch(with: results)
                }
            }
        }
    }
}

/// 授業資料・180MB超教科書のネイティブ PDFKit ビューア（目次・検索・ページジャンプ・オフラインピン・/PageLabels 連動シート）。
struct NativePdfViewerView: View {
    let ref: MaterialDocumentRef

    @EnvironmentObject private var model: AppModel
    @StateObject private var downloader = MaterialDownloader()
    @StateObject private var controller = PDFViewerController()

    @State private var isPinned = false
    @State private var streamPage = 1
    @State private var answers: [String: [String: [String]]] = [:]
    @State private var showCompanion = true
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

    private var hasAnswers: Bool {
        !answers.isEmpty
    }

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .bottom) {
                contentBody

                if case .ready = downloader.state, hasAnswers, showCompanion, !showSearchBar {
                    companionDrawer(maxHeight: geo.size.height)
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
            }
        }
        .navigationTitle(ref.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { toolbarContent }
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
            if canStream {
                // 従量制の回線では全部は取らず、読む所だけを取る
                let cached = model.services.materialCache.cachedFileURL(for: ref) != nil
                if cached { startDownload() }
                else if await TextbookPrefetcher.onUnmeteredNetwork() { startDownload() }
            } else {
                startDownload()
            }
            if ref.kind == .textbook {
                await loadTextbookAnswers()
            }
        }
        .onChange(of: downloader.state) { _, state in
            if case .ready = state, canStream, streamPage > 1 {
                controller.pendingPage = streamPage
            }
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
                Button("やり直す") {
                    downloader.start(
                        ref: ref,
                        api: model.services.api(),
                        cache: model.services.materialCache,
                        forceRefresh: true
                    )
                }
                .buttonStyle(.kadaiPrimary)
            }
        case .ready(let fileURL):
            if ref.isPDF {
                VStack(spacing: 0) {
                    if showSearchBar {
                        searchBar
                    }
                    ZStack(alignment: .topTrailing) {
                        PDFKitDocumentView(url: fileURL, controller: controller)
                            .ignoresSafeArea(edges: .bottom)

                        if controller.totalPages > 0 {
                            pageBadge
                                .padding(.top, 10)
                                .padding(.trailing, 12)
                        }
                    }
                }
            } else {
                nonPDFReadyView(fileURL: fileURL)
            }
        }
    }

    /// 教科書は大きいので、保存を待たずに開く
    private var canStream: Bool { ref.kind == .textbook && ref.isPDF && (ref.size ?? 0) > 0 }

    @ViewBuilder
    private var streamingView: some View {
        if let api = model.services.api(), let size = ref.size {
            VStack(spacing: 0) {
                saveStatusBar
                StreamingPDFView(request: api.materialDownloadRequest(for: ref), size: size, page: $streamPage)
            }
        }
    }

    private func startDownload() {
        // 裏の自動保存が同じ本を取っている最中なら、二重に取らない
        if TextbookPrefetcher.shared.activeId == ref.id { TextbookPrefetcher.shared.stop() }
        controller.pendingPage = nil
        downloader.start(ref: ref, api: model.services.api(), cache: model.services.materialCache)
    }

    private var saveStatusBar: some View {
        HStack(spacing: 12) {
            if case .downloading(let fraction, _, _) = downloader.state {
                ProgressView(value: fraction ?? 0).frame(width: 80)
                Text("端末に保存中\(fraction.map { " \(Int($0 * 100))%" } ?? "…")。終わると検索と目次も使えます。")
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
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(.ultraThinMaterial)
            .clipShape(Capsule())
            .overlay(Capsule().stroke(Theme.line, lineWidth: 1))
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("ページ移動（今は\(controller.currentPageNumber)ページ目、全\(controller.totalPages)ページ）")
    }

    private var searchBar: some View {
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
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .frame(minHeight: 44)
            .background(Color(.tertiarySystemFill))
            .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous))

            if controller.isSearching {
                ProgressView()
                    .controlSize(.small)
            } else if !controller.searchMatches.isEmpty {
                Text("\(controller.activeMatchIndex + 1)/\(controller.searchMatches.count)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(Theme.muted)
                Button { controller.stepMatch(delta: -1) } label: {
                    Image(systemName: "chevron.up").frame(width: 44, height: 44).contentShape(Rectangle())
                }
                .accessibilityLabel("前の一致")
                Button { controller.stepMatch(delta: 1) } label: {
                    Image(systemName: "chevron.down").frame(width: 44, height: 44).contentShape(Rectangle())
                }
                .accessibilityLabel("次の一致")
            }

            Button("閉じる") {
                showSearchBar = false
                searchQuery = ""
                controller.clearSearch()
            }
            .font(.subheadline)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(.regularMaterial)
    }

    @ViewBuilder
    private func companionDrawer(maxHeight: CGFloat) -> some View {
        let targetHeight: CGFloat = {
            switch drawerHeight {
            case .collapsed: return 64
            case .medium: return min(360, max(240, maxHeight * 0.42))
            case .expanded: return max(320, maxHeight * 0.78)
            }
        }()

        TextbookCompanionSheet(
            currentPageLabel: controller.currentPageLabel,
            answers: answers,
            drawerHeight: $drawerHeight,
            onJumpToPageLabel: { label in
                controller.goToPageLabel(label)
            }
        )
        .frame(maxWidth: .infinity)
        .frame(height: targetHeight)
        .background(.regularMaterial)
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous))
        .shadow(color: Color.black.opacity(0.14), radius: 10, y: -2)
    }

    @ToolbarContentBuilder
    private var toolbarContent: some ToolbarContent {
        if case .ready(let fileURL) = downloader.state {
            if ref.isPDF {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    if hasAnswers {
                        Button {
                            withAnimation(Motion.quick) {
                                if showCompanion {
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
                        showSearchBar.toggle()
                        if !showSearchBar { controller.clearSearch() }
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
                        Button {
                            togglePin()
                        } label: {
                            Label(
                                isPinned ? "オフラインピンを解除" : "オフラインにピン留め",
                                systemImage: isPinned ? "pin.slash" : "pin"
                            )
                        }
                        Button {
                            activeSheet = .quickLook(fileURL)
                        } label: {
                            Label("QuickLook（マークアップ）", systemImage: "pencil.tip.crop.circle")
                        }
                        Button {
                            activeSheet = .share(fileURL)
                        } label: {
                            Label("共有・ファイルに保存", systemImage: "square.and.arrow.up")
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
                    Button {
                        activeSheet = .share(fileURL)
                    } label: {
                        Image(systemName: "square.and.arrow.up")
                    }
                }
            }
        }
    }

    private func togglePin() {
        let next = !isPinned
        do {
            try model.services.materialCache.setPinned(next, for: ref)
            isPinned = next
        } catch {
            // キャッシュ未保存時は無視
        }
    }

    private func loadTextbookAnswers() async {
        if let cached = model.services.materialCache.loadAnswers(for: ref) {
            answers = cached
        }
        guard let api = model.services.api() else { return }
        if let fresh = try? await api.fetchTextbookAnswers(name: ref.name) {
            answers = fresh
            if !fresh.isEmpty {
                try? model.services.materialCache.saveAnswers(fresh, for: ref)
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
