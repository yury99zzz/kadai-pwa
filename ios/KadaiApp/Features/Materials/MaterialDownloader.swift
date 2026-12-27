import Foundation
import KadaiCore

/// URLSessionDownloadTask でディスクへ直接ストリーミングし、180MB 超の教科書も省メモリで保存・表示する。
@MainActor
final class MaterialDownloader: ObservableObject {
    enum State: Equatable {
        case idle
        case downloading(fraction: Double?, receivedBytes: Int64, expectedBytes: Int64)
        case ready(URL)
        case failed(String)
    }

    @Published private(set) var state: State = .idle

    private let holder = SessionHolder()
    private var activeRef: MaterialDocumentRef?

    private final class SessionHolder {
        var session: URLSession?
        var task: URLSessionDownloadTask?

        func cancel() {
            task?.cancel()
            task = nil
            session?.invalidateAndCancel()
            session = nil
        }

        func finish() {
            session?.finishTasksAndInvalidate()
            session = nil
            task = nil
        }

        deinit {
            cancel()
        }
    }

    func start(ref: MaterialDocumentRef, api: URLSessionKadaiAPI?, cache: MaterialCacheStore, forceRefresh: Bool = false) {
        if !forceRefresh, let cached = cache.cachedFileURL(for: ref) {
            state = .ready(cached)
            return
        }
        guard let api else {
            state = .failed("サーバー設定が見つかりません。いったんログアウトして入り直してください。")
            return
        }

        cancel(resetState: false)
        activeRef = ref
        state = .downloading(fraction: nil, receivedBytes: 0, expectedBytes: Int64(ref.size ?? -1))

        let delegate = DownloadDelegate(ref: ref, cache: cache) { [weak self] event in
            Task { @MainActor [weak self] in
                self?.handle(event: event)
            }
        }
        let s = URLSession(configuration: .default, delegate: delegate, delegateQueue: nil)
        let req = api.materialDownloadRequest(for: ref)
        let t = s.downloadTask(with: req)
        holder.session = s
        holder.task = t
        t.resume()
    }

    func cancel(resetState: Bool = true) {
        holder.cancel()
        if resetState {
            state = .idle
        }
    }

    private enum Event: Sendable {
        case progress(received: Int64, expected: Int64)
        case ready(URL)
        case unauthorized
        case failed(String)
    }

    private func handle(event: Event) {
        switch event {
        case .progress(let received, let expected):
            let effectiveExpected = expected > 0 ? expected : Int64(activeRef?.size ?? -1)
            let fraction = effectiveExpected > 0 ? min(1.0, Double(received) / Double(effectiveExpected)) : nil
            state = .downloading(fraction: fraction, receivedBytes: received, expectedBytes: effectiveExpected)
        case .ready(let url):
            holder.finish()
            state = .ready(url)
        case .unauthorized:
            holder.finish()
            state = .failed("認証が切れました。ログインし直してください。")
            AppModel.shared.handleUnauthorized()
        case .failed(let message):
            holder.finish()
            state = .failed(message)
        }
    }

    private final class DownloadDelegate: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
        private struct ErrorBody: Decodable {
            var detail: String?
        }

        let ref: MaterialDocumentRef
        let cache: MaterialCacheStore
        let onEvent: @Sendable (Event) -> Void
        private let lock = NSLock()
        private var finishedDownloading = false

        init(ref: MaterialDocumentRef, cache: MaterialCacheStore, onEvent: @escaping @Sendable (Event) -> Void) {
            self.ref = ref
            self.cache = cache
            self.onEvent = onEvent
        }

        func urlSession(
            _ session: URLSession,
            downloadTask: URLSessionDownloadTask,
            didWriteData bytesWritten: Int64,
            totalBytesWritten: Int64,
            totalBytesExpectedToWrite: Int64
        ) {
            onEvent(.progress(received: totalBytesWritten, expected: totalBytesExpectedToWrite))
        }

        func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
            lock.lock()
            finishedDownloading = true
            lock.unlock()

            let status = (downloadTask.response as? HTTPURLResponse)?.statusCode ?? 0
            if status == 401 {
                onEvent(.unauthorized)
                return
            }
            guard (200..<300).contains(status) else {
                let message = Self.parseErrorMessage(from: location, status: status)
                onEvent(.failed(message))
                return
            }
            do {
                let savedURL = try cache.storeFile(from: location, for: ref)
                onEvent(.ready(savedURL))
            } catch {
                onEvent(.failed("ファイルを端末へ保存できませんでした（空き容量を確認してください）。"))
            }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
            guard let error else { return }
            let nsErr = error as NSError
            if nsErr.domain == NSURLErrorDomain && nsErr.code == NSURLErrorCancelled {
                return
            }
            lock.lock()
            let alreadyHandled = finishedDownloading
            lock.unlock()
            if !alreadyHandled {
                onEvent(.failed("ダウンロードできませんでした（\(UserMessage.text(for: error))）"))
            }
        }

        private static func parseErrorMessage(from fileURL: URL, status: Int) -> String {
            if let handle = try? FileHandle(forReadingFrom: fileURL) {
                defer { try? handle.close() }
                if let snippet = try? handle.read(upToCount: 16_384),
                   let body = try? JSONDecoder().decode(ErrorBody.self, from: snippet),
                   let detail = body.detail?.trimmingCharacters(in: .whitespacesAndNewlines),
                   !detail.isEmpty {
                    return detail
                }
            }
            return "ダウンロードできませんでした（HTTP \(status)）"
        }
    }
}
