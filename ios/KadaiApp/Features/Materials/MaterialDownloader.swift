import Combine
import Foundation
import KadaiCore
import UIKit

/// URLSessionDownloadTask でディスクへ直接ストリーミングし、大きな授業資料も省メモリで保存・表示する。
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
    private struct WeakReference {
        weak var value: MaterialDownloader?
    }

    private static var kept: [String: WeakReference] = [:]
    private static var active: [String: MaterialDownloader] = [:]
    private static let delegate = DownloadDelegate()
    private static let identifier = "jp.ac.nu.cit.kadai.materials.v1"
    private static let session: URLSession = {
        let configuration: URLSessionConfiguration
        #if DEBUG
        if DemoMode.isOn {
            configuration = .default
            var protocols = configuration.protocolClasses ?? []
            protocols.insert(DemoServer.self, at: 0)
            configuration.protocolClasses = protocols
        } else {
            configuration = backgroundConfiguration()
        }
        #else
        configuration = backgroundConfiguration()
        #endif
        return URLSession(configuration: configuration, delegate: delegate, delegateQueue: .main)
    }()

    private static func backgroundConfiguration() -> URLSessionConfiguration {
        let configuration = URLSessionConfiguration.background(withIdentifier: identifier)
        configuration.isDiscretionary = false
        configuration.sessionSendsLaunchEvents = true
        return configuration
    }

    private static var defaultsKey: String {
        #if DEBUG
        if DemoMode.isOn { return "materials.demo.downloads" }
        #endif
        return "materials.downloads"
    }

    // 消去・中止・取り直し後に、以前のタスクの通知が届いても採用しない。
    private static var available: Bool { UIApplication.shared.isProtectedDataAvailable }
    private static var ids: [String: String] {
        get {
            guard available else { return [:] }
            return UserDefaults.standard.dictionary(forKey: defaultsKey) as? [String: String] ?? [:]
        }
        set {
            guard available else { return }
            UserDefaults.standard.set(newValue, forKey: defaultsKey)
        }
    }

    private static var invalidated = Set<String>()
    private static var invalidateAll = false
    private static var deferredErrors: [@MainActor () -> Void] = []

    private static func invalidate(_ key: String) {
        if available { ids[key] = nil } else { invalidated.insert(key) }
    }

    static func protectedDataAvailable() {
        guard available else { return }
        if invalidateAll { ids = [:] }
        for key in invalidated { ids[key] = nil }
        invalidateAll = false
        invalidated.removeAll()
        DownloadDelegate.drainInbox()
        let errors = deferredErrors
        deferredErrors.removeAll()
        for report in errors { report() }
        restoreDownloads()
        if !restoring { startWaiting() }
    }

    private static func startWaiting() {
        for key in Array(pending.keys) where active[key] == nil {
            pending.removeValue(forKey: key)?()
        }
    }

    static func shared(for ref: MaterialDocumentRef) -> MaterialDownloader {
        let key = ref.cacheKey
        if let found = kept[key]?.value { return found }
        kept = kept.filter { $0.value.value != nil }
        let new = MaterialDownloader(key: ref.cacheKey)
        kept[key] = WeakReference(value: new)
        return new
    }

    static func isDownloading(_ ref: MaterialDocumentRef) -> Bool {
        active[ref.cacheKey] != nil || (restoring && ids[ref.cacheKey] != nil)
    }

    private static var restorationStarted = false
    private static var restoring = true
    private static var pending: [String: @MainActor () -> Void] = [:]
    private static var completions: [() -> Void] = []

    static func restoreDownloads() {
        guard !restorationStarted else { return }
        guard available else {
            _ = session
            return
        }
        restorationStarted = true
        DownloadDelegate.drainInbox()
        session.getAllTasks { tasks in
            Task { @MainActor in
                guard available else {
                    restorationStarted = false
                    return
                }
                for task in tasks where task.state == .running || task.state == .suspended {
                    guard let download = task as? URLSessionDownloadTask,
                          let downloader = attach(download) else {
                        task.cancel()
                        continue
                    }
                    downloader.handle(event: .progress(received: task.countOfBytesReceived,
                                                       expected: task.countOfBytesExpectedToReceive))
                    if task.state == .suspended { task.resume() }
                }
                restoring = false
                startWaiting()
            }
        }
    }

    static func handleEvents(identifier: String, completion: @escaping () -> Void) {
        #if DEBUG
        if DemoMode.isOn {
            completion()
            return
        }
        #endif
        guard identifier == Self.identifier else {
            completion()
            return
        }
        // バックグラウンド起動ではセッションへ再接続する前に完了通知を預かる。
        completions.append(completion)
        restoreDownloads()
    }

    static func cancelAll() {
        // 明示的な全取消は辞書を読み出さず、復元用のキー自体を消す。
        UserDefaults.standard.removeObject(forKey: defaultsKey)
        invalidateAll = !available
        deferredErrors.removeAll()
        pending.removeAll()
        for downloader in Array(active.values) { downloader.cancel() }
        for downloader in kept.values.compactMap(\.value) {
            downloader.state = .idle
            downloader.refresh = .none
        }
        // 復元の照合前のタスクも止める。直後に始まった新しい保存は残す。
        session.getAllTasks { tasks in
            Task { @MainActor in
                guard available else { return }
                for task in tasks where validInfo(task) == nil { task.cancel() }
            }
        }
    }

    private static func valid(_ info: MaterialDownloadInfo) -> Bool {
        info.ref.kind != .textbook && available && !invalidateAll && !invalidated.contains(info.ref.cacheKey)
            && info.matches(token: AppServices.shared.session.token, activeID: ids[info.ref.cacheKey])
    }

    private static func validInfo(_ task: URLSessionTask) -> MaterialDownloadInfo? {
        guard let info = MaterialDownloadInfo.decode(task.taskDescription), valid(info) else { return nil }
        return info
    }

    // 復元一覧よりデリゲート通知が先に来る場合も、同じ画面の状態へ結び付ける。
    private static func attach(_ task: URLSessionDownloadTask) -> MaterialDownloader? {
        guard let info = MaterialDownloadInfo.decode(task.taskDescription) else { return nil }
        return attach(info, task: task)
    }

    private static func attach(_ info: MaterialDownloadInfo, task: URLSessionDownloadTask?) -> MaterialDownloader? {
        guard valid(info) else { return nil }
        let ref = info.ref
        let key = ref.cacheKey
        if let current = active[key] {
            if let task, current.task?.taskIdentifier != task.taskIdentifier { return nil }
            return current
        }
        let downloader = shared(for: ref)
        downloader.begin(task, ref: ref, copy: AppServices.shared.materialCache.cachedFileURL(for: ref))
        return downloader
    }

    @Published private(set) var state: State = .idle
    @Published private(set) var refresh: Refresh = .none
    /// 同じ URL の中身が差し替わったことを表示へ伝える
    @Published private(set) var revision = 0

    private let key: String

    private init(key: String) {
        self.key = key
    }

    private var task: URLSessionDownloadTask?
    private var activeRef: MaterialDocumentRef?

    private func begin(_ task: URLSessionDownloadTask?, ref: MaterialDocumentRef, copy: URL?) {
        Self.active[ref.cacheKey] = self
        self.task = task
        activeRef = ref
        if let copy {
            state = .ready(copy)
            refresh = .updating(nil)
        } else {
            refresh = .none
            state = .downloading(fraction: nil, receivedBytes: 0, expectedBytes: Int64(ref.size ?? -1))
        }
    }

    private func finish() {
        if let key = activeRef?.cacheKey, Self.active[key] === self {
            Self.invalidate(key)
            Self.active[key] = nil
        }
        task = nil
        activeRef = nil
    }

    private var isUpdating: Bool {
        if case .updating = refresh { return true }
        return false
    }

    var isBusy: Bool {
        if case .downloading = state { return true }
        return isUpdating
    }

    func openLocal(_ url: URL?) {
        refresh = .none
        revision += 1
        if let url { state = .ready(url) }
        else { state = .failed("教科書一覧からPDFを取り込んでください。") }
    }

    func start(
        ref: MaterialDocumentRef,
        api: URLSessionKadaiAPI?,
        cache: MaterialCacheStore,
        forceRefresh: Bool = false,
        holdsLargeDownloads: Bool = false
    ) {
        if api?.baseURL.host == DemoServer.host {
            let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            defer { try? FileManager.default.removeItem(at: file) }
            do {
                let data = ref.kind == .textbook ? DemoServer.textbookPDF : DemoServer.lessonPDF
                try data.write(to: file)
                state = .ready(try cache.storeFile(from: file, for: ref))
                refresh = .none
            } catch {
                state = .failed("見本の PDF を開けませんでした。")
            }
            return
        }
        Self.restoreDownloads()
        // 保存や取り直しの途中で画面が出直しても、やり直さない
        if isBusy, !forceRefresh, activeRef?.cacheKey == ref.cacheKey { return }
        if !Self.available || (Self.restoring && Self.ids[ref.cacheKey] != nil && task == nil) {
            Self.pending[ref.cacheKey] = { [self] in
                start(ref: ref, api: api, cache: cache, forceRefresh: forceRefresh,
                      holdsLargeDownloads: holdsLargeDownloads)
            }
            return
        }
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
        guard let api, let token = AppServices.shared.session.token else {
            let message = "サーバー設定が見つかりません。いったんログアウトして入り直してください。"
            if copy == nil { state = .failed(message) } else { refresh = .failed(message) }
            return
        }

        cancel()
        let info = MaterialDownloadInfo(ref: ref, token: token)
        guard let description = info.taskDescription else {
            state = .failed("保存の準備ができませんでした。")
            return
        }
        guard let request = try? api.materialDownloadRequest(for: ref) else { return }
        let download = Self.session.downloadTask(with: request)
        download.taskDescription = description
        Self.ids[ref.cacheKey] = info.id.uuidString
        begin(download, ref: ref, copy: copy)
        download.resume()
    }

    /// ピン留めで置き場が変わった時に、表示が指す場所を合わせる
    func relocated(to url: URL) {
        if case .ready = state { state = .ready(url) }
    }

    func cancel() {
        if Self.pending.removeValue(forKey: key) != nil { Self.invalidate(key) }
        task?.cancel()
        finish()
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
            Self.pending[key] = nil
            finish()
            if isUpdating { revision += 1 }
            refresh = .none
            state = .ready(url)
        case .unauthorized:
            Self.pending[key] = nil
            finish()
            fail("認証が切れました。ログインし直してください。")
            AppModel.shared.handleUnauthorized()
        case .failed(let message):
            finish()
            fail(message)
            Self.pending.removeValue(forKey: key)?()
        }
    }

    private func fail(_ message: String) {
        // 取り直しに失敗しても、保存してある版は出したままにする
        if isUpdating { refresh = .failed(message) } else { state = .failed(message) }
    }

    // delegateQueue は常に .main。保存・取消・完了通知をこの順序のまま処理する。
    private final class DownloadDelegate: NSObject, URLSessionDownloadDelegate {
        private struct ErrorBody: Decodable {
            var detail: String?
        }

        func urlSession(
            _ session: URLSession,
            downloadTask: URLSessionDownloadTask,
            didWriteData bytesWritten: Int64,
            totalBytesWritten: Int64,
            totalBytesExpectedToWrite: Int64
        ) {
            MainActor.assumeIsolated {
                guard MaterialDownloader.available else { return }
                guard let downloader = MaterialDownloader.attach(downloadTask) else {
                    downloadTask.cancel()
                    return
                }
                downloader.handle(event: .progress(received: totalBytesWritten, expected: totalBytesExpectedToWrite))
            }
        }

        func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
            // コールバックから戻ると一時ファイルは消えるので、同期的に移動する。
            MainActor.assumeIsolated {
                guard let info = MaterialDownloadInfo.decode(downloadTask.taskDescription) else { return }
                let http = downloadTask.response as? HTTPURLResponse
                let receipt = Receipt(info: info, status: http?.statusCode ?? 0,
                                      expected: http?.value(forHTTPHeaderField: "Content-Encoding") == nil
                                          ? http?.expectedContentLength : nil)
                if MaterialDownloader.available {
                    Self.save(receipt, task: downloadTask, from: location)
                } else {
                    Self.stage(receipt, from: location)
                }
            }
        }

        private struct Receipt: Codable {
            let info: MaterialDownloadInfo
            let status: Int
            let expected: Int64?
        }

        @MainActor private static var inbox: URL {
            FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
                .appendingPathComponent(MaterialDownloader.defaultsKey + ".inbox", isDirectory: true)
        }

        @MainActor
        private static func stage(_ receipt: Receipt, from location: URL) {
            let fm = FileManager.default
            let folder = inbox.appendingPathComponent(UUID().uuidString, isDirectory: true)
            let file = folder.appendingPathComponent("file")
            do {
                try fm.createDirectory(at: folder, withIntermediateDirectories: true,
                                       attributes: [.protectionKey: FileProtectionType.completeUnlessOpen])
                try JSONEncoder().encode(receipt).write(to: folder.appendingPathComponent("receipt"),
                                                       options: .completeFileProtectionUnlessOpen)
                do { try fm.moveItem(at: location, to: file) }
                catch { try fm.copyItem(at: location, to: file) }
            } catch {
                try? fm.removeItem(at: folder)
                MaterialDownloader.deferredErrors.append {
                    MaterialDownloader.attach(receipt.info, task: nil)?.handle(event: .failed("端末に保存できませんでした。"))
                }
            }
        }

        @MainActor
        static func drainInbox() {
            let fm = FileManager.default
            let folders = (try? fm.contentsOfDirectory(at: inbox, includingPropertiesForKeys: nil)) ?? []
            for folder in folders {
                guard MaterialDownloader.available else { return }
                defer { try? fm.removeItem(at: folder) }
                guard let data = try? Data(contentsOf: folder.appendingPathComponent("receipt")),
                      let receipt = try? JSONDecoder().decode(Receipt.self, from: data) else { continue }
                save(receipt, task: nil, from: folder.appendingPathComponent("file"))
            }
        }

        @MainActor
        private static func save(_ receipt: Receipt, task: URLSessionDownloadTask?, from location: URL) {
            guard let downloader = MaterialDownloader.attach(receipt.info, task: task),
                  let ref = downloader.activeRef else { return }
            let status = receipt.status
            if status == 401 {
                downloader.handle(event: .unauthorized)
                return
            }
            guard (200..<300).contains(status) else {
                let message = Self.parseErrorMessage(from: location, status: status)
                downloader.handle(event: .failed(message))
                return
            }
            // 圧縮して送られた時は、届いた長さと中身の長さが合わないので比べない
            let expected = receipt.expected
            guard MaterialFileCheck.isAcceptable(fileAt: location, isPDF: ref.isPDF, expectedBytes: expected) else {
                downloader.handle(event: .failed("受け取ったファイルが壊れていました。もう一度取り直してください。"))
                return
            }
            do {
                let savedURL = try AppServices.shared.materialCache.storeFile(from: location, for: ref, moveSource: true)
                downloader.handle(event: .ready(savedURL))
            } catch {
                downloader.handle(event: .failed("ファイルを端末へ保存できませんでした（空き容量を確認してください）。"))
            }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
            guard let error, let download = task as? URLSessionDownloadTask else { return }
            MainActor.assumeIsolated {
                let report: @MainActor () -> Void = {
                    guard let downloader = MaterialDownloader.attach(download) else { return }
                    let nsError = error as NSError
                    if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled {
                        let retry = MaterialDownloader.pending.removeValue(forKey: downloader.key)
                        downloader.cancel()
                        retry?()
                    } else {
                        downloader.handle(event: .failed("ダウンロードできませんでした（\(UserMessage.text(for: error))）"))
                    }
                }
                if MaterialDownloader.available { report() }
                else { MaterialDownloader.deferredErrors.append(report) }
            }
        }

        func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
            MainActor.assumeIsolated {
                let handlers = MaterialDownloader.completions
                MaterialDownloader.completions.removeAll()
                for handler in handlers { handler() }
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
