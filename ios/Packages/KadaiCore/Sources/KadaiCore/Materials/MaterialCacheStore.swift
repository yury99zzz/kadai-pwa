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

/// 180MB超の教科書や授業資料をディスク上に保存し、圏外即時表示とピン留め管理を行うキャッシュストア。
public final class MaterialCacheStore: @unchecked Sendable {
    public let baseDirectory: URL
    private let fm = FileManager.default
    private let lock = NSLock()

    public init(directory: URL? = nil) {
        if let directory {
            self.baseDirectory = directory
        } else {
            let caches = fm.urls(for: .cachesDirectory, in: .userDomainMask).first ?? fm.temporaryDirectory
            self.baseDirectory = caches.appendingPathComponent("OfflineMaterials", isDirectory: true)
        }
    }

    private var filesDirectory: URL {
        baseDirectory.appendingPathComponent("files", isDirectory: true)
    }

    private var answersDirectory: URL {
        baseDirectory.appendingPathComponent("answers", isDirectory: true)
    }

    private var indexURL: URL {
        baseDirectory.appendingPathComponent("index.json", isDirectory: false)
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

    public func cachedFileURL(for ref: MaterialDocumentRef) -> URL? {
        lock.lock()
        defer { lock.unlock() }
        let entries = loadIndexLocked()
        guard let entry = entries[ref.cacheKey] else { return nil }
        let url = filesDirectory
            .appendingPathComponent(entry.key, isDirectory: true)
            .appendingPathComponent(entry.fileName, isDirectory: false)
        guard fm.fileExists(atPath: url.path) else { return nil }
        return url
    }

    public func entry(for ref: MaterialDocumentRef) -> CachedMaterialEntry? {
        lock.lock()
        defer { lock.unlock() }
        return loadIndexLocked()[ref.cacheKey]
    }

    public func allEntries() -> [CachedMaterialEntry] {
        lock.lock()
        defer { lock.unlock() }
        let entries = loadIndexLocked()
        var valid: [CachedMaterialEntry] = []
        for entry in entries.values {
            let url = filesDirectory
                .appendingPathComponent(entry.key, isDirectory: true)
                .appendingPathComponent(entry.fileName, isDirectory: false)
            if fm.fileExists(atPath: url.path) {
                valid.append(entry)
            }
        }
        return valid.sorted {
            if $0.isPinned != $1.isPinned { return $0.isPinned && !$1.isPinned }
            return $0.savedAt > $1.savedAt
        }
    }

    @discardableResult
    public func storeFile(from sourceURL: URL, for ref: MaterialDocumentRef, pinned: Bool? = nil) throws -> URL {
        lock.lock()
        defer { lock.unlock() }
        try ensureDirectoriesLocked()

        var entries = loadIndexLocked()
        let key = ref.cacheKey
        let cleanName = Self.sanitizeFileName(ref.name, isPDF: ref.isPDF)
        let folder = filesDirectory.appendingPathComponent(key, isDirectory: true)
        if fm.fileExists(atPath: folder.path) {
            try fm.removeItem(at: folder)
        }
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)

        let destination = folder.appendingPathComponent(cleanName, isDirectory: false)
        try fm.copyItem(at: sourceURL, to: destination)

        let attrs = try fm.attributesOfItem(atPath: destination.path)
        let byteSize = (attrs[.size] as? NSNumber)?.int64Value ?? 0
        let existing = entries[key]
        let answersExist = fm.fileExists(atPath: answerFileURL(forKey: key).path)

        let updated = CachedMaterialEntry(
            key: key,
            ref: ref,
            fileName: cleanName,
            byteSize: byteSize,
            savedAt: Date(),
            isPinned: pinned ?? existing?.isPinned ?? false,
            hasAnswers: answersExist
        )
        entries[key] = updated
        try saveIndexLocked(entries)
        return destination
    }

    public func setPinned(_ pinned: Bool, for ref: MaterialDocumentRef) throws {
        lock.lock()
        defer { lock.unlock() }
        var entries = loadIndexLocked()
        guard var entry = entries[ref.cacheKey] else { return }
        entry.isPinned = pinned
        entries[ref.cacheKey] = entry
        try saveIndexLocked(entries)
    }

    public func remove(for ref: MaterialDocumentRef) throws {
        lock.lock()
        defer { lock.unlock() }
        var entries = loadIndexLocked()
        let key = ref.cacheKey
        entries.removeValue(forKey: key)
        try? fm.removeItem(at: filesDirectory.appendingPathComponent(key, isDirectory: true))
        try? fm.removeItem(at: answerFileURL(forKey: key))
        try saveIndexLocked(entries)
    }

    public func saveAnswers(_ answers: [String: [String: [String]]], for ref: MaterialDocumentRef) throws {
        lock.lock()
        defer { lock.unlock() }
        try ensureDirectoriesLocked()
        let key = ref.cacheKey
        let data = try JSONEncoder().encode(answers)
        try data.write(to: answerFileURL(forKey: key), options: .atomic)
        var entries = loadIndexLocked()
        if var existing = entries[key] {
            existing.hasAnswers = !answers.isEmpty
            entries[key] = existing
            try saveIndexLocked(entries)
        }
    }

    public func loadAnswers(for ref: MaterialDocumentRef) -> [String: [String: [String]]]? {
        lock.lock()
        defer { lock.unlock() }
        let url = answerFileURL(forKey: ref.cacheKey)
        guard let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode([String: [String: [String]]].self, from: data)
    }

    public func totalBytes() -> Int64 {
        allEntries().reduce(0) { $0 + $1.byteSize }
    }

    public func clearAll(keepPinned: Bool) throws {
        lock.lock()
        defer { lock.unlock() }
        var entries = loadIndexLocked()
        for (key, entry) in entries {
            if keepPinned && entry.isPinned { continue }
            try? fm.removeItem(at: filesDirectory.appendingPathComponent(key, isDirectory: true))
            try? fm.removeItem(at: answerFileURL(forKey: key))
            entries.removeValue(forKey: key)
        }
        try saveIndexLocked(entries)
    }

    // MARK: - Internal helpers

    private func answerFileURL(forKey key: String) -> URL {
        answersDirectory.appendingPathComponent("\(key).json", isDirectory: false)
    }

    private func ensureDirectoriesLocked() throws {
        try fm.createDirectory(at: baseDirectory, withIntermediateDirectories: true)
        try fm.createDirectory(at: filesDirectory, withIntermediateDirectories: true)
        try fm.createDirectory(at: answersDirectory, withIntermediateDirectories: true)
    }

    private func loadIndexLocked() -> [String: CachedMaterialEntry] {
        guard let data = try? Data(contentsOf: indexURL),
              let list = try? KadaiJSON.decoder.decode([CachedMaterialEntry].self, from: data) else {
            return [:]
        }
        return Dictionary(uniqueKeysWithValues: list.map { ($0.key, $0) })
    }

    private func saveIndexLocked(_ entries: [String: CachedMaterialEntry]) throws {
        try ensureDirectoriesLocked()
        let list = Array(entries.values).sorted { $0.key < $1.key }
        let data = try KadaiJSON.encoder.encode(list)
        try data.write(to: indexURL, options: .atomic)
    }
}
