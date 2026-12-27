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

    /// 保存してある版を出している時の、新しい版の扱い
    enum Refresh: Equatable {
        case none
        /// 新しい版があるが、まだ取っていない
        case available
        case updating(Double?)
        case failed(String)
    }

    /// 画面を移っても保存が続くように、資料ごとの保存係は画面の外で持つ
    private static var kept: [String: MaterialDownloader] = [:]

    static func shared(for ref: MaterialDocumentRef) -> MaterialDownloader {
        if let found = kept[ref.cacheKey] { return found }
        // 終わったものは手放す（開いている画面は自分で持っている）
        kept = kept.filter { $0.value.isBusy }
        let new = MaterialDownloader()
        kept[ref.cacheKey] = new
        return new
    }

    static func isDownloading(_ ref: MaterialDocumentRef) -> Bool {
        kept[ref.cacheKey]?.isBusy ?? false
    }

    /// ログアウトや保存の消去の時は、途中の保存も止める
    static func cancelAll() {
        kept.values.forEach { $0.cancel() }
        kept = [:]
    }

    @Published private(set) var state: State = .idle
    @Published private(set) var refresh: Refresh = .none
    /// 同じ URL の中身が差し替わったことを表示へ伝える
    @Published private(set) var revision = 0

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

    private var isUpdating: Bool {
        if case .updating = refresh { return true }
        return false
    }

    var isBusy: Bool {
        if case .downloading = state { return true }
        return isUpdating
    }

    func start(
        ref: MaterialDocumentRef,
        api: URLSessionKadaiAPI?,
        cache: MaterialCacheStore,
        forceRefresh: Bool = false,
        holdsLargeDownloads: Bool = false
    ) {
        // 保存や取り直しの途中で画面が出直しても、やり直さない
        if isBusy, !forceRefresh, activeRef?.cacheKey == ref.cacheKey { return }
        let copy = cache.cachedFileURL(for: ref)
        let action = MaterialUpdatePolicy.action(
            hasCopy: copy != nil,
            outdated: cache.isOutdated(for: ref),
            force: forceRefresh,
            holdsLargeDownloads: holdsLargeDownloads
        )
        if let copy {
            // 保存してある版は、取り直すかどうかに関係なく先に出す
            state = .ready(copy)
            if action == .useCopy {
                refresh = .none
                return
            }
            if action == .showCopyAndOffer {
                refresh = .available
                return
            }
        }
        guard let api else {
            let message = "サーバー設定が見つかりません。いったんログアウトして入り直してください。"
            if copy == nil { state = .failed(message) } else { refresh = .failed(message) }
            return
        }

        holder.cancel()
        activeRef = ref
        if copy == nil {
            refresh = .none
            state = .downloading(fraction: nil, receivedBytes: 0, expectedBytes: Int64(ref.size ?? -1))
        } else {
            refresh = .updating(nil)
        }

        let session = AppServices.shared.session
        let token = session.token
        let delegate = DownloadDelegate(ref: ref, cache: cache, stillValid: { session.token == token }) { [weak self] event in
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

    /// ピン留めで置き場が変わった時に、表示が指す場所を合わせる
    func relocated(to url: URL) {
        if case .ready = state { state = .ready(url) }
    }

    func cancel() {
        holder.cancel()
        refresh = .none
        state = .idle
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
            if isUpdating {
                refresh = .updating(fraction)
            } else {
                state = .downloading(fraction: fraction, receivedBytes: received, expectedBytes: effectiveExpected)
            }
        case .ready(let url):
            holder.finish()
            if isUpdating { revision += 1 }
            refresh = .none
            state = .ready(url)
        case .unauthorized:
            holder.finish()
            fail("認証が切れました。ログインし直してください。")
            AppModel.shared.handleUnauthorized()
        case .failed(let message):
            holder.finish()
            fail(message)
        }
    }

    private func fail(_ message: String) {
        // 取り直しに失敗しても、保存してある版は出したままにする
        if isUpdating { refresh = .failed(message) } else { state = .failed(message) }
    }

    private final class DownloadDelegate: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
        private struct ErrorBody: Decodable {
            var detail: String?
        }

        let ref: MaterialDocumentRef
        let cache: MaterialCacheStore
        /// ログアウトした後に、前の人の資料を書き戻さない
        let stillValid: @Sendable () -> Bool
        let onEvent: @Sendable (Event) -> Void
        private let lock = NSLock()
        private var finishedDownloading = false

        init(
            ref: MaterialDocumentRef,
            cache: MaterialCacheStore,
            stillValid: @escaping @Sendable () -> Bool,
            onEvent: @escaping @Sendable (Event) -> Void
        ) {
            self.ref = ref
            self.cache = cache
            self.stillValid = stillValid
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

            let http = downloadTask.response as? HTTPURLResponse
            let status = http?.statusCode ?? 0
            if status == 401 {
                onEvent(.unauthorized)
                return
            }
            guard (200..<300).contains(status) else {
                let message = Self.parseErrorMessage(from: location, status: status)
                onEvent(.failed(message))
                return
            }
            // 圧縮して送られた時は、届いた長さと中身の長さが合わないので比べない
            let expected = http?.value(forHTTPHeaderField: "Content-Encoding") == nil ? http?.expectedContentLength : nil
            guard MaterialFileCheck.isAcceptable(fileAt: location, isPDF: ref.isPDF, expectedBytes: expected) else {
                onEvent(.failed("受け取ったファイルが壊れていました。もう一度取り直してください。"))
                return
            }
            guard stillValid() else { return }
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
