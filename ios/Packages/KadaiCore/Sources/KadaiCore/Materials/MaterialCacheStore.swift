import Foundation

public struct CachedMaterialEntry: Codable, Sendable, Equatable, Identifiable {
    public var key: String
    public var ref: MaterialDocumentRef
    public var fileName: String
    public var byteSize: Int64
    public var savedAt: Date
    public var isPinned: Bool
    public var hasAnswers: Bool

    public var id: String { key }

    public init(
        key: String,
        ref: MaterialDocumentRef,
        fileName: String,
        byteSize: Int64,
        savedAt: Date,
        isPinned: Bool,
        hasAnswers: Bool = false
    ) {
        self.key = key
        self.ref = ref
        self.fileName = fileName
        self.byteSize = byteSize
        self.savedAt = savedAt
        self.isPinned = isPinned
        self.hasAnswers = hasAnswers
    }
}

extension Notification.Name {
    /// 保存した資料の一覧が変わった（どのスレッドからでも届く）
    public static let materialCacheDidChange = Notification.Name("kadai.materialCacheDidChange")
}

/// 180MB超の教科書や授業資料をディスク上に保存し、圏外即時表示とピン留め管理を行うキャッシュストア。
///
/// 置き場は 2 つ。自動で保存した分は `Library/Caches`（端末の空きが減ると iOS が消せる）、
/// ピン留めした分は `Library/Application Support`（消されない。iCloud バックアップには入れない）。
/// 索引と、圏外で使う一覧の控えは、消されない側に置く。
public final class MaterialCacheStore: @unchecked Sendable {
    /// 自動で保存した分の置き場（以前は全部ここにあった）
    public let baseDirectory: URL
    /// ピン留めした分・索引・一覧の控えの置き場
    public let pinnedDirectory: URL
    private let fm = FileManager.default
    private let lock = NSLock()

    public init(directory: URL? = nil, pinnedDirectory: URL? = nil) {
        let manager = FileManager.default
        if let directory {
            self.baseDirectory = directory
            self.pinnedDirectory = pinnedDirectory ?? directory.appendingPathComponent("keep", isDirectory: true)
        } else {
            let caches = manager.urls(for: .cachesDirectory, in: .userDomainMask).first ?? manager.temporaryDirectory
            let support = manager.urls(for: .applicationSupportDirectory, in: .userDomainMask).first ?? manager.temporaryDirectory
            self.baseDirectory = caches.appendingPathComponent("OfflineMaterials", isDirectory: true)
            self.pinnedDirectory = pinnedDirectory ?? support.appendingPathComponent("OfflineMaterials", isDirectory: true)
        }
        lock.lock()
        migrateLocked()
        lock.unlock()
    }

    private var indexURL: URL {
        pinnedDirectory.appendingPathComponent("index.json", isDirectory: false)
    }

    private var legacyIndexURL: URL {
        baseDirectory.appendingPathComponent("index.json", isDirectory: false)
    }

    private var listsDirectory: URL {
        pinnedDirectory.appendingPathComponent("lists", isDirectory: true)
    }

    private func root(pinned: Bool) -> URL {
        pinned ? pinnedDirectory : baseDirectory
    }

    private func folderURL(forKey key: String, pinned: Bool) -> URL {
        root(pinned: pinned)
            .appendingPathComponent("files", isDirectory: true)
            .appendingPathComponent(key, isDirectory: true)
    }

    private func answerURL(forKey key: String, pinned: Bool) -> URL {
        root(pinned: pinned)
            .appendingPathComponent("answers", isDirectory: true)
            .appendingPathComponent("\(key).json", isDirectory: false)
    }

    public static func sanitizeFileName(_ name: String, isPDF: Bool) -> String {
        let stripped = name
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "\\", with: "_")
            .replacingOccurrences(of: ":", with: "_")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        var clean = stripped.isEmpty || stripped == "." || stripped == ".." ? "material" : stripped
        if isPDF && !clean.lowercased().hasSuffix(".pdf") {
            clean += ".pdf"
        }
        return clean
    }

    /// 保存した版が、今の一覧が指す中身より古いか。
    /// バックアップは、授業の一覧（Canvas の大きさ）とバックアップの一覧で大きさが食い違うことがあるので、日時だけで見る。
    public static func isOutdated(_ entry: CachedMaterialEntry, comparedTo ref: MaterialDocumentRef) -> Bool {
        if ref.kind != .backup, let size = ref.size, size > 0, (entry.ref.size ?? Int(entry.byteSize)) != size {
            return true
        }
        if let updated = ref.updatedAt, updated > entry.savedAt, updated > (entry.ref.updatedAt ?? .distantPast) {
            return true
        }
        return false
    }

    public func isOutdated(for ref: MaterialDocumentRef) -> Bool {
        guard let entry = entry(for: ref), cachedFileURL(for: ref) != nil else { return false }
        return Self.isOutdated(entry, comparedTo: ref)
    }

    public func cachedFileURL(for ref: MaterialDocumentRef) -> URL? {
        lock.lock()
        defer { lock.unlock() }
        guard let entry = loadIndexLocked()[ref.cacheKey] else { return nil }
        return existingFileLocked(entry)
    }

    public func entry(for ref: MaterialDocumentRef) -> CachedMaterialEntry? {
        lock.lock()
        defer { lock.unlock() }
        return loadIndexLocked()[ref.cacheKey]
    }

    public func allEntries() -> [CachedMaterialEntry] {
        lock.lock()
        defer { lock.unlock() }
        let valid = loadIndexLocked().values.filter { existingFileLocked($0) != nil }
        return valid.sorted {
            if $0.isPinned != $1.isPinned { return $0.isPinned && !$1.isPinned }
            return $0.savedAt > $1.savedAt
        }
    }

    @discardableResult
    public func storeFile(from sourceURL: URL, for ref: MaterialDocumentRef, pinned: Bool? = nil, moveSource: Bool = false) throws -> URL {
        defer { notifyChange() }
        lock.lock()
        defer { lock.unlock() }

        var entries = loadIndexLocked()
        let key = ref.cacheKey
        let cleanName = Self.sanitizeFileName(ref.name, isPDF: ref.isPDF)
        let isPinned = pinned ?? entries[key]?.isPinned ?? false
        try ensureDirectoriesLocked(pinned: isPinned)

        // 先に横へ写してから差し替える。写せなかった時に、前の版を失わないため
        let folder = folderURL(forKey: key, pinned: isPinned)
        let staging = folder.deletingLastPathComponent().appendingPathComponent("\(key).new", isDirectory: true)
        try? fm.removeItem(at: staging)
        try fm.createDirectory(at: staging, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: staging) }
        let file = staging.appendingPathComponent(cleanName, isDirectory: false)
        if moveSource && sourceURL.standardizedFileURL != entries[key].flatMap({ existingFileLocked($0) })?.standardizedFileURL {
            do { try fm.moveItem(at: sourceURL, to: file) }
            catch { try fm.copyItem(at: sourceURL, to: file) }
        } else {
            try fm.copyItem(at: sourceURL, to: file)
        }

        let backup = folder.deletingLastPathComponent().appendingPathComponent(UUID().uuidString, isDirectory: true)
        let hadFolder = fm.fileExists(atPath: folder.path)
        if hadFolder { try fm.moveItem(at: folder, to: backup) }
        var committed = false
        defer {
            if committed {
                try? fm.removeItem(at: backup)
            } else {
                try? fm.removeItem(at: folder)
                if hadFolder { try? fm.moveItem(at: backup, to: folder) }
            }
        }
        try fm.moveItem(at: staging, to: folder)
        let oldAnswers = answerURL(forKey: key, pinned: !isPinned)
        let answers = answerURL(forKey: key, pinned: isPinned)
        let destination = folder.appendingPathComponent(cleanName, isDirectory: false)
        let attrs = try fm.attributesOfItem(atPath: destination.path)
        let byteSize = (attrs[.size] as? NSNumber)?.int64Value ?? 0

        entries[key] = CachedMaterialEntry(
            key: key,
            ref: ref,
            fileName: cleanName,
            byteSize: byteSize,
            savedAt: Date(),
            isPinned: isPinned,
            hasAnswers: fm.fileExists(atPath: answers.path) || fm.fileExists(atPath: oldAnswers.path)
        )
        try saveIndexLocked(entries)
        committed = true
        try? fm.removeItem(at: folderURL(forKey: key, pinned: !isPinned))
        try? moveLocked(from: oldAnswers, to: answers)
        return destination
    }

    /// ピン留めの切り替え。ファイルと解答を、置き場の間で移す（移すと URL が変わる）。
    public func setPinned(_ pinned: Bool, for ref: MaterialDocumentRef) throws {
        defer { notifyChange() }
        lock.lock()
        defer { lock.unlock() }
        var entries = loadIndexLocked()
        let key = ref.cacheKey
        guard var entry = entries[key] else { return }
        try ensureDirectoriesLocked(pinned: pinned)
        try moveLocked(from: folderURL(forKey: key, pinned: !pinned), to: folderURL(forKey: key, pinned: pinned))
        try moveLocked(from: answerURL(forKey: key, pinned: !pinned), to: answerURL(forKey: key, pinned: pinned))
        entry.isPinned = pinned
        entries[key] = entry
        try saveIndexLocked(entries)
    }

    public func remove(for ref: MaterialDocumentRef) throws {
        defer { notifyChange() }
        lock.lock()
        defer { lock.unlock() }
        var entries = loadIndexLocked()
        let key = ref.cacheKey
        entries.removeValue(forKey: key)
        removeFilesLocked(forKey: key)
        try saveIndexLocked(entries)
    }

    public func saveAnswers(_ answers: [String: [String: [String]]], for ref: MaterialDocumentRef) throws {
        lock.lock()
        defer { lock.unlock() }
        let key = ref.cacheKey
        var entries = loadIndexLocked()
        let pinned = entries[key]?.isPinned ?? false
        try ensureDirectoriesLocked(pinned: pinned)
        let data = try JSONEncoder().encode(answers)
        try data.write(to: answerURL(forKey: key, pinned: pinned), options: .atomic)
        if var existing = entries[key] {
            existing.hasAnswers = !answers.isEmpty
            entries[key] = existing
            try saveIndexLocked(entries)
        }
    }

    public func loadAnswers(for ref: MaterialDocumentRef) -> [String: [String: [String]]]? {
        lock.lock()
        defer { lock.unlock() }
        let key = ref.cacheKey
        let data = (try? Data(contentsOf: answerURL(forKey: key, pinned: true)))
            ?? (try? Data(contentsOf: answerURL(forKey: key, pinned: false)))
        guard let data else { return nil }
        return try? JSONDecoder().decode([String: [String: [String]]].self, from: data)
    }

    // 元の PowerPoint やピン留め済みの資料とは別に、表示用の PDF だけを保存する。
    private var lessonGeneration = 0
    private var lessons: URL { baseDirectory.appendingPathComponent("lessons", isDirectory: true) }

    private func lessonURL(_ file: MaterialFile, user: Int) -> URL {
        lessons.appendingPathComponent("\(user)-\(file.id)-\(file.lessonVersion).pdf")
    }

    public func lessonData(_ file: MaterialFile, user: Int) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        guard file.canOpenLesson else { return nil }
        return try? Data(contentsOf: lessonURL(file, user: user), options: .mappedIfSafe)
    }

    public func removeLesson(_ file: MaterialFile, user: Int) {
        lock.lock()
        defer { lock.unlock() }
        lessonGeneration += 1
        try? fm.removeItem(at: lessonURL(file, user: user))
    }

    // 大きな PDF の書き込みで画面を止めず、削除前に予約した保存も破棄する。
    public func saveLessonInBackground(_ data: Data, file: MaterialFile, user: Int) {
        let generation = lock.withLock { lessonGeneration }
        DispatchQueue.global(qos: .utility).async { [self] in
            try? saveLesson(data, file: file, user: user, generation: generation)
        }
    }

    func saveLesson(_ data: Data, file: MaterialFile, user: Int,
                    limit: Int = 200 * 1024 * 1024, generation: Int? = nil) throws {
        lock.lock()
        defer { lock.unlock() }
        if let generation, generation != lessonGeneration { return }
        guard file.canOpenLesson, data.count <= limit else { return }
        try fm.createDirectory(at: lessons, withIntermediateDirectories: true)
        let keys: Set<URLResourceKey> = [.fileSizeKey, .contentModificationDateKey]
        let urls = try fm.contentsOfDirectory(at: lessons, includingPropertiesForKeys: Array(keys))
        var total = data.count
        var old: [(url: URL, date: Date, size: Int)] = []
        for url in urls {
            if url.lastPathComponent.hasPrefix("\(user)-\(file.id)-") {
                try fm.removeItem(at: url)
                continue
            }
            let values = try url.resourceValues(forKeys: keys)
            let size = values.fileSize ?? 0
            total += size
            old.append((url, values.contentModificationDate ?? .distantPast, size))
        }
        for item in old.sorted(by: { $0.date < $1.date }) {
            if total <= limit { break }
            try fm.removeItem(at: item.url)
            total -= item.size
        }
        try data.write(to: lessonURL(file, user: user), options: .atomic)
    }

    public func totalBytes() -> Int64 {
        let materials = allEntries().reduce(Int64(0)) { $0 + $1.byteSize }
        lock.lock()
        defer { lock.unlock() }
        let urls = try? fm.contentsOfDirectory(at: lessons, includingPropertiesForKeys: [.fileSizeKey])
        return (urls ?? []).reduce(materials) { sum, url in
            let values = try? url.resourceValues(forKeys: [.fileSizeKey])
            return sum + Int64(values?.fileSize ?? 0)
        }
    }

    public func clearAll(keepPinned: Bool) throws {
        defer { notifyChange() }
        lock.lock()
        defer { lock.unlock() }
        lessonGeneration += 1
        try? fm.removeItem(at: lessons)
        var entries = loadIndexLocked()
        for (key, entry) in entries {
            if keepPinned && entry.isPinned { continue }
            removeFilesLocked(forKey: key)
            entries.removeValue(forKey: key)
        }
        try saveIndexLocked(entries)
    }

    /// ログアウトした時に、ピン留め・解答・一覧の控えも含めて全部消す。
    public func removeEverything() {
        defer { notifyChange() }
        lock.lock()
        defer { lock.unlock() }
        lessonGeneration += 1
        try? fm.removeItem(at: baseDirectory)
        try? fm.removeItem(at: pinnedDirectory)
    }

    // MARK: - 圏外で使う一覧の控え

    public func saveList<T: Encodable>(_ value: T, named name: String) {
        lock.lock()
        defer { lock.unlock() }
        guard let data = try? JSONEncoder().encode(value) else { return }
        try? ensureDirectoriesLocked(pinned: true)
        try? fm.createDirectory(at: listsDirectory, withIntermediateDirectories: true)
        try? data.write(to: listsDirectory.appendingPathComponent("\(name).json"), options: .atomic)
    }

    public func loadList<T: Decodable>(_ type: T.Type, named name: String) -> (value: T, savedAt: Date)? {
        lock.lock()
        defer { lock.unlock() }
        let url = listsDirectory.appendingPathComponent("\(name).json")
        guard let data = try? Data(contentsOf: url),
              let value = try? JSONDecoder().decode(type, from: data) else { return nil }
        let attrs = try? fm.attributesOfItem(atPath: url.path)
        return (value, (attrs?[.modificationDate] as? Date) ?? Date())
    }

    // MARK: - Internal helpers

    private func notifyChange() {
        NotificationCenter.default.post(name: .materialCacheDidChange, object: nil)
    }

    /// 索引に書いた置き場を先に見て、無ければもう一方を見る（移し切れなかった時のため）
    private func existingFileLocked(_ entry: CachedMaterialEntry) -> URL? {
        for pinned in [entry.isPinned, !entry.isPinned] {
            let url = folderURL(forKey: entry.key, pinned: pinned)
                .appendingPathComponent(entry.fileName, isDirectory: false)
            if fm.fileExists(atPath: url.path) { return url }
        }
        return nil
    }

    private func removeFilesLocked(forKey key: String) {
        for pinned in [true, false] {
            try? fm.removeItem(at: folderURL(forKey: key, pinned: pinned))
            try? fm.removeItem(at: answerURL(forKey: key, pinned: pinned))
        }
    }

    private func moveLocked(from source: URL, to destination: URL) throws {
        guard fm.fileExists(atPath: source.path) else { return }
        try fm.createDirectory(at: destination.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? fm.removeItem(at: destination)
        try fm.moveItem(at: source, to: destination)
    }

    private func ensureDirectoriesLocked(pinned: Bool) throws {
        let target = root(pinned: pinned)
        try fm.createDirectory(at: target.appendingPathComponent("files", isDirectory: true), withIntermediateDirectories: true)
        try fm.createDirectory(at: target.appendingPathComponent("answers", isDirectory: true), withIntermediateDirectories: true)
        if pinned {
            // 中身ごと iCloud バックアップから外す
            var url = target
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try? url.setResourceValues(values)
        }
    }

    /// 以前の版は索引もピン留めも Caches に置いていた。索引と、ピン留めした分を移す。
    private func migrateLocked() {
        if fm.fileExists(atPath: legacyIndexURL.path) {
            if !fm.fileExists(atPath: indexURL.path) {
                let old = readIndex(legacyIndexURL) ?? rebuildLocked()
                do { try saveIndexLocked(old) } catch { return }
            }
            try? fm.removeItem(at: legacyIndexURL)
        }
        // ピン留めなのに Caches 側に残っている分を移す（移行と、前回移し切れなかった分）
        for entry in loadIndexLocked().values where entry.isPinned {
            guard fm.fileExists(atPath: folderURL(forKey: entry.key, pinned: false).path)
                    || fm.fileExists(atPath: answerURL(forKey: entry.key, pinned: false).path) else { continue }
            try? ensureDirectoriesLocked(pinned: true)
            try? moveLocked(from: folderURL(forKey: entry.key, pinned: false), to: folderURL(forKey: entry.key, pinned: true))
            try? moveLocked(from: answerURL(forKey: entry.key, pinned: false), to: answerURL(forKey: entry.key, pinned: true))
        }
    }

    private func readIndex(_ url: URL) -> [String: CachedMaterialEntry]? {
        guard let data = try? Data(contentsOf: url),
              let list = try? KadaiJSON.decoder.decode([CachedMaterialEntry].self, from: data) else { return nil }
        return Dictionary(list.map { ($0.key, $0) }, uniquingKeysWith: { _, new in new })
    }

    private func loadIndexLocked() -> [String: CachedMaterialEntry] {
        guard fm.fileExists(atPath: indexURL.path) else { return [:] }
        if let entries = readIndex(indexURL) { return entries }
        // 読めない索引は、空として上書きしない。横に残して、置いてあるファイルから作り直す
        let broken = pinnedDirectory.appendingPathComponent("index.broken.json", isDirectory: false)
        try? fm.removeItem(at: broken)
        try? fm.moveItem(at: indexURL, to: broken)
        let rebuilt = rebuildLocked()
        try? saveIndexLocked(rebuilt)
        return rebuilt
    }

    private func rebuildLocked() -> [String: CachedMaterialEntry] {
        var out: [String: CachedMaterialEntry] = [:]
        for pinned in [false, true] {
            let filesRoot = root(pinned: pinned).appendingPathComponent("files", isDirectory: true)
            let keys = (try? fm.contentsOfDirectory(atPath: filesRoot.path)) ?? []
            for key in keys {
                let folder = folderURL(forKey: key, pinned: pinned)
                guard let fileName = (try? fm.contentsOfDirectory(atPath: folder.path))?.first,
                      let ref = Self.ref(forKey: key, fileName: fileName) else { continue }
                let path = folder.appendingPathComponent(fileName, isDirectory: false).path
                let attrs = try? fm.attributesOfItem(atPath: path)
                out[key] = CachedMaterialEntry(
                    key: key,
                    ref: ref,
                    fileName: fileName,
                    byteSize: (attrs?[.size] as? NSNumber)?.int64Value ?? 0,
                    savedAt: (attrs?[.modificationDate] as? Date) ?? Date(),
                    isPinned: pinned,
                    hasAnswers: fm.fileExists(atPath: answerURL(forKey: key, pinned: pinned).path)
                )
            }
        }
        return out
    }

    /// 置き場の名前とファイル名から、資料の指し方を組み直す。教科書は名前が合う時だけ
    private static func ref(forKey key: String, fileName: String) -> MaterialDocumentRef? {
        let isPDF = fileName.lowercased().hasSuffix(".pdf")
        if key.hasPrefix("textbook-") {
            let names = isPDF ? [String(fileName.dropLast(4)), fileName] : [fileName]
            return names
                .map { MaterialDocumentRef(kind: .textbook, name: $0, contentType: "application/pdf") }
                .first { $0.cacheKey == key }
        }
        let parts = key.split(separator: "-")
        guard parts.count == 2, let kind = MaterialDocumentKind(rawValue: String(parts[0])),
              let id = Int(parts[1]) else { return nil }
        return MaterialDocumentRef(
            kind: kind, remoteId: id, name: fileName, contentType: isPDF ? "application/pdf" : nil
        )
    }

    private func saveIndexLocked(_ entries: [String: CachedMaterialEntry]) throws {
        try ensureDirectoriesLocked(pinned: true)
        let list = Array(entries.values).sorted { $0.key < $1.key }
        let data = try KadaiJSON.encoder.encode(list)
        try data.write(to: indexURL, options: .atomic)
    }
}
