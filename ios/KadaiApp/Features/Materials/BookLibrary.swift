import Foundation
import PDFKit
import SwiftUI
import KadaiCore

struct ImportedBook: Codable, Identifiable, Sendable {
    let id: Int
    let version: UUID
    let size: Int
    let pages: Int
    let cover: Data
    var ranges: [Int: ClosedRange<Int>] = [:]
    var anchors: [Int: Int] = [:]
    // 旧アプリがAPIから保存した answers と同梱データを区別する。
    let bundledAnswers: StrokeBookHeader.Answers?
    var answers: StrokeBookHeader.Answers { bundledAnswers ?? [:] }
}

/// Only the atomic JSON pointer makes a validated, immutable file visible.
struct BookLibrary: Sendable {
    static let whole = 300
    private let root: URL

    init(_ owner: String) {
        root = URL.applicationSupportDirectory.appending(path: "ImportedBooks")
            .appending(path: Data(owner.utf8).map { String(format: "%02x", $0) }.joined())
    }

    func file(_ book: ImportedBook) -> URL {
        root.appending(path: book.version.uuidString + ".pdf")
    }

    private func index(_ id: Int) -> URL { root.appending(path: "\(id).json") }

    func read(_ id: Int) -> ImportedBook? {
        guard let data = try? Data(contentsOf: index(id)),
              let book = try? JSONDecoder().decode(ImportedBook.self, from: data),
              FileManager.default.fileExists(atPath: file(book).path) else { return nil }
        return book
    }

    func resolve(_ id: Int) -> ImportedBook? {
        if let single = read(id) { return single }
        guard let full = read(Self.whole), full.ranges[id] != nil else { return nil }
        return full
    }

    @MainActor
    func save(_ book: ImportedBook, replacing: Bool = false) throws {
        let previous = read(book.id)
        guard replacing || previous?.version == book.version else { throw CocoaError(.fileNoSuchFile) }
        try JSONEncoder().encode(book).write(to: index(book.id), options: .atomic)
        if let previous, previous.version != book.version {
            try? FileManager.default.removeItem(at: file(previous))
        }
    }

    func delete(_ book: ImportedBook) throws {
        guard read(book.id)?.version == book.version else { return }
        try FileManager.default.removeItem(at: file(book))
        try FileManager.default.removeItem(at: index(book.id))
    }

    func clear() { try? FileManager.default.removeItem(at: root) }

    func prepare(_ source: URL, target: Int?, allowed: Set<Int>, progress: @escaping @Sendable (Double) -> Void) throws -> ImportedBook {
        let access = source.startAccessingSecurityScopedResource()
        defer { if access { source.stopAccessingSecurityScopedResource() } }
        var directory = root
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        var attributes = URLResourceValues()
        attributes.isExcludedFromBackup = true
        try directory.setResourceValues(attributes)
        let version = UUID()
        let destination = root.appending(path: version.uuidString + ".pdf")
        var error: NSError?
        var result: Result<ImportedBook, Error>?
        NSFileCoordinator(filePresenter: nil).coordinate(readingItemAt: source, options: [], error: &error) { url in
            result = Result {
                var expected = try url.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
                let input = try FileHandle(forReadingFrom: url)
                defer { try? input.close() }
                let id: Int
                let answers: StrokeBookHeader.Answers
                if let target {
                    answers = [:]
                    id = target
                } else {
                    guard let bytes = try input.read(upToCount: StrokeBookHeader.length),
                          let header = StrokeBookHeader(bytes), allowed.contains(header.templateId) else {
                        throw CocoaError(.fileReadCorruptFile)
                    }
                    id = header.templateId
                    answers = try header.readAnswers(from: input, fileSize: expected)
                    expected = header.size
                }
                guard expected <= StrokeBookHeader.maxPDFSize else { throw CocoaError(.fileReadTooLarge) }
                try Data().write(to: destination, options: .withoutOverwriting)
                let output = try FileHandle(forWritingTo: destination)
                defer { try? output.close() }
                var count = 0
                while let part = try input.read(upToCount: 1_048_576), !part.isEmpty {
                    try Task.checkCancellation()
                    guard count + part.count <= StrokeBookHeader.maxPDFSize else { throw CocoaError(.fileReadTooLarge) }
                    if count == 0, part.prefix(1024).range(of: Data("%PDF-".utf8)) == nil {
                        throw CocoaError(.fileReadCorruptFile)
                    }
                    try output.write(contentsOf: part)
                    count += part.count
                    progress(min(0.98, Double(count) / Double(max(expected, 1))))
                }
                try output.synchronize()
                let tail = try FileHandle(forReadingFrom: destination)
                defer { try? tail.close() }
                try tail.seek(toOffset: UInt64(max(0, count - 65536)))
                guard let end = try tail.read(upToCount: 65536),
                      end.range(of: Data("%%EOF".utf8)) != nil,
                      expected == 0 || expected == count,
                      let document = PDFDocument(url: destination), !document.isLocked,
                      document.pageCount > 0, let first = document.page(at: 0),
                      document.page(at: document.pageCount - 1) != nil,
                      let cover = first.thumbnail(of: CGSize(width: 126, height: 168), for: .mediaBox)
                        .jpegData(compressionQuality: 0.85) else { throw CocoaError(.fileReadCorruptFile) }
                return ImportedBook(id: id, version: version, size: count, pages: document.pageCount, cover: cover, bundledAnswers: answers)
            }
        }
        do {
            if let error { throw error }
            guard let result else { throw CocoaError(.fileReadUnknown) }
            return try result.get()
        } catch {
            try? FileManager.default.removeItem(at: destination)
            throw error
        }
    }
}

struct LessonRanges: View {
    let lessons: [TextbookInfo]
    let book: ImportedBook
    let save: ([Int: ClosedRange<Int>]) throws -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var starts: [Int: String] = [:]
    @State private var ends: [Int: String] = [:]
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    ForEach(lessons) { lesson in
                        if let id = lesson.templateId {
                            HStack {
                                Text(lesson.name.replacingOccurrences(of: "やさしい基礎生物学 ", with: ""))
                                Spacer()
                                TextField("開始", text: Binding(get: { starts[id] ?? "" }, set: { starts[id] = $0 })).frame(width: 60)
                                Text("〜")
                                TextField("終了", text: Binding(get: { ends[id] ?? "" }, set: { ends[id] = $0 })).frame(width: 60)
                            }.keyboardType(.numberPad)
                        }
                    }
                } footer: {
                    Text("PDFの先頭を1として、全\(book.pages)ページの範囲で指定してください。空欄の回は未設定です。分冊がある回は分冊を優先します。")
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("授業回のページ範囲")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("閉じる") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("保存") { submit() } }
            }
            .onAppear {
                starts = book.ranges.mapValues { String($0.lowerBound) }
                ends = book.ranges.mapValues { String($0.upperBound) }
            }
        }
    }

    private func submit() {
        var ranges: [Int: ClosedRange<Int>] = [:]
        for id in lessons.compactMap(\.templateId) {
            let a = starts[id] ?? "", b = ends[id] ?? ""
            if a.isEmpty && b.isEmpty { continue }
            guard let first = Int(a), let last = Int(b), first > 0, first <= last, last <= book.pages else {
                error = "第\(id - 300)回の開始・終了ページを確認してください。"
                return
            }
            ranges[id] = first...last
        }
        do { try save(ranges); dismiss() }
        catch { self.error = "保存できませんでした。空き容量を確認してください。" }
    }
}
