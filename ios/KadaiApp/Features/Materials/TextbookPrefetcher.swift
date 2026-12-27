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
    func start(services: AppServices, books: [TextbookInfo]? = nil) {
        #if DEBUG
        if DemoMode.isOn { return }
        #endif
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
        for book in books {
            if Task.isCancelled || !Self.isEnabled { return }
            let ref = book.toDocumentRef()
            if services.materialCache.cachedFileURL(for: ref) != nil { continue }
            activeId = ref.id
            guard let (file, response) = try? await session.download(for: api.materialDownloadRequest(for: ref)),
                  (response as? HTTPURLResponse)?.statusCode == 200 else { return }
            // 取っている間にログアウトした時は残さない
            guard !Task.isCancelled, services.session.token == token else { return }
            _ = try? services.materialCache.storeFile(from: file, for: ref)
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
