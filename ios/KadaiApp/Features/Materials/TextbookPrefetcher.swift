import Foundation
import KadaiCore
import Network

/// 教科書を、Wi-Fi（従量制でない回線）の時だけ裏で端末に保存しておく。
@MainActor
final class TextbookPrefetcher {
    static let shared = TextbookPrefetcher()
    static let key = "materials.autoSaveTextbooks"

    static var isEnabled: Bool { UserDefaults.standard.object(forKey: key) as? Bool ?? true }

    private var task: Task<Void, Never>?
    private var run = 0
    private(set) var activeId: String?

    /// `books` は画面が取ったばかりの一覧（あれば取り直さない）
    func start(model: AppModel, books: [TextbookInfo]? = nil) {
        guard model.canViewTextbooks else { stop(); return }
        let services = model.services
        guard !services.isDemo else { return }
        guard task == nil, Self.isEnabled, services.api() != nil else { return }
        run += 1
        let mine = run
        task = Task {
            await download(services: services, known: books)
            if run == mine {
                task = nil
                activeId = nil
            }
        }
    }

    func stop() {
        task?.cancel()
        task = nil
        activeId = nil
    }

    private func download(services: AppServices, known: [TextbookInfo]?) async {
        guard await Self.onUnmeteredNetwork(), let api = services.api() else { return }
        var books = known ?? []
        if books.isEmpty {
            guard let fetched = try? await api.fetchTextbooks() else { return }
            books = fetched
        }
        let config = URLSessionConfiguration.default
        // 途中で Wi-Fi が切れたら、そこで止める
        config.allowsExpensiveNetworkAccess = false
        config.allowsConstrainedNetworkAccess = false
        let session = URLSession(configuration: config)
        defer { session.finishTasksAndInvalidate() }
        let token = services.session.token
        let cache = services.materialCache
        for book in books {
            if Task.isCancelled || !Self.isEnabled { return }
            let ref = book.toDocumentRef()
            // 開いた画面から保存中の本は、二重に取らない
            if MaterialDownloader.isDownloading(ref) { continue }
            var replaced = false
            if cache.cachedFileURL(for: ref) == nil || cache.isOutdated(for: ref) {
                activeId = ref.id
                guard let (file, response) = try? await session.download(for: api.materialDownloadRequest(for: ref)),
                      (response as? HTTPURLResponse)?.statusCode == 200 else { return }
                defer { try? FileManager.default.removeItem(at: file) }
                // 取っている間にログアウトした時は残さない
                guard !Task.isCancelled, services.session.token == token else { return }
                guard MaterialFileCheck.isAcceptable(fileAt: file, isPDF: ref.isPDF) else { continue }
                replaced = (try? cache.storeFile(from: file, for: ref)) != nil
            }
            // 圏外でも単語と解答が出るように、一緒に保存しておく
            if replaced || cache.loadAnswers(for: ref) == nil,
               let answers = try? await api.fetchTextbookAnswers(name: ref.name),
               !Task.isCancelled, services.session.token == token {
                try? cache.saveAnswers(answers, for: ref)
            }
        }
    }

    nonisolated static func onUnmeteredNetwork() async -> Bool {
        await withCheckedContinuation { done in
            let monitor = NWPathMonitor()
            monitor.pathUpdateHandler = { @Sendable path in
                monitor.pathUpdateHandler = nil
                monitor.cancel()
                done.resume(returning: path.status == .satisfied && !path.isExpensive && !path.isConstrained)
            }
            monitor.start(queue: DispatchQueue(label: "kadai.network"))
        }
    }
}
