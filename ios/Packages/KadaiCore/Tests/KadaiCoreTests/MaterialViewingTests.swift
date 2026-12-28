import Foundation
import XCTest
@testable import KadaiCore

final class MaterialViewingTests: XCTestCase {
    func testLessonCandidates() {
        XCTAssertTrue(MaterialFile(id: 1, name: "Handout.PDF").isLessonCandidate)
        XCTAssertTrue(MaterialFile(id: 2, name: "Unit 1.PPTX").isLessonCandidate)
        XCTAssertTrue(MaterialFile(id: 3, name: "講義資料").isLessonCandidate)
        XCTAssertFalse(MaterialFile(id: 4, name: "report.docx").isLessonCandidate)
        let pdf = MaterialFile(id: 5, name: "Unit 2", contentType: "application/pdf", backupId: 10)
        XCTAssertTrue(pdf.isPDF)
        XCTAssertEqual(pdf.toDocumentRef().remoteId, 10)
    }

    private let fm = FileManager.default
    private var root: URL!
    private var cacheDir: URL!
    private var keepDir: URL!

    override func setUpWithError() throws {
        root = fm.temporaryDirectory.appendingPathComponent("kadai-viewing-\(UUID().uuidString)", isDirectory: true)
        cacheDir = root.appendingPathComponent("caches", isDirectory: true)
        keepDir = root.appendingPathComponent("support", isDirectory: true)
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws {
        try? fm.removeItem(at: root)
    }

    private func makeStore() -> MaterialCacheStore {
        MaterialCacheStore(directory: cacheDir, pinnedDirectory: keepDir)
    }

    func testLessonStorage() throws {
        let store = makeStore()
        let data = Data("資料".utf8)
        let file = MaterialFile(id: 7, name: "講義.pptx", size: 12, updatedAt: Date())
        try store.saveLesson(data, file: file, user: 1)
        let restored = try JSONDecoder().decode(MaterialFile.self, from: JSONEncoder().encode(file))
        XCTAssertEqual(makeStore().lessonData(restored, user: 1), data)
        XCTAssertNil(store.lessonData(file, user: 2))
        var changed = file
        changed.size = 13
        XCTAssertNil(store.lessonData(changed, user: 1))
        changed = file
        changed.updatedAt = Date.distantPast
        XCTAssertNil(store.lessonData(changed, user: 1))
        changed = file
        changed.locked = true
        changed.backupId = 3
        XCTAssertFalse(changed.canOpenLesson)
        XCTAssertNil(store.lessonData(changed, user: 1))
        changed.name = "講義.pdf"
        XCTAssertTrue(changed.canOpenLesson)
        try store.saveLesson(data, file: changed, user: 1)
        XCTAssertNil(store.lessonData(file, user: 1))
        XCTAssertEqual(store.lessonData(changed, user: 1), data)
        changed.backupId = 4
        XCTAssertNil(store.lessonData(changed, user: 1))
        changed.backupId = nil
        XCTAssertFalse(changed.canOpenLesson)
    }

    func testLessonLimitAndLogout() throws {
        let store = makeStore()
        let first = MaterialFile(id: 1, name: "前.pdf")
        let second = MaterialFile(id: 2, name: "次.pptx")
        try store.saveLesson(Data([1, 2]), file: first, user: 1, limit: 3)
        try store.saveLesson(Data([3, 4]), file: second, user: 1, limit: 3)
        XCTAssertNil(store.lessonData(first, user: 1))
        try store.saveLesson(Data([1, 2, 3, 4]), file: first, user: 1, limit: 3)
        XCTAssertNil(store.lessonData(first, user: 1))
        XCTAssertEqual(store.lessonData(second, user: 1), Data([3, 4]))
        store.removeEverything()
        try store.saveLesson(Data([3, 4]), file: second, user: 1, generation: 0)
        XCTAssertNil(store.lessonData(second, user: 1))
    }

    private func source(_ text: String = "%PDF-1.4\nhello") throws -> URL {
        let url = root.appendingPathComponent("src-\(UUID().uuidString)")
        try Data(text.utf8).write(to: url)
        return url
    }

    private let material = MaterialDocumentRef(
        kind: .material, remoteId: 5, name: "講義.pdf", size: 14, contentType: "application/pdf"
    )

    func testDownloadRestorationRequiresSameLoginAndActiveTask() throws {
        let token = "sample-private-token"
        let info = MaterialDownloadInfo(ref: material, token: token)
        let description = try XCTUnwrap(info.taskDescription)
        let data = try XCTUnwrap(Data(base64Encoded: description))
        XCTAssertFalse(String(decoding: data, as: UTF8.self).contains(token))
        let restored = try XCTUnwrap(MaterialDownloadInfo.decode(description))
        let id = info.id.uuidString
        XCTAssertEqual(restored.ref, material)
        XCTAssertTrue(restored.matches(token: token, activeID: id))
        XCTAssertFalse(restored.matches(token: nil, activeID: id))
        XCTAssertFalse(restored.matches(token: "another", activeID: id))
        XCTAssertFalse(restored.matches(token: token, activeID: nil))
        XCTAssertFalse(restored.matches(token: token, activeID: UUID().uuidString))
        XCTAssertNil(MaterialDownloadInfo.decode("invalid"))
    }

    func testMoveDownloadPreservesPin() throws {
        let store = makeStore()
        try store.storeFile(from: source(), for: material, pinned: true)
        let file = try source("new")
        let saved = try store.storeFile(from: file, for: material, moveSource: true)
        XCTAssertFalse(fm.fileExists(atPath: file.path))
        XCTAssertTrue(saved.path.hasPrefix(keepDir.path))
        XCTAssertEqual(try Data(contentsOf: saved), Data("new".utf8))
    }

    func testFailedReplacementPreservesFileAndIndex() throws {
        let store = makeStore()
        let old = try store.storeFile(from: source("old"), for: material)
        let entry = try XCTUnwrap(store.entry(for: material))
        let missing = root.appendingPathComponent("missing")
        XCTAssertThrowsError(try store.storeFile(from: missing, for: material, moveSource: true))
        XCTAssertEqual(try Data(contentsOf: old), Data("old".utf8))

        // ファイル差し替え後、索引保存時のディレクトリ作成だけを失敗させる。
        let answers = keepDir.appendingPathComponent("answers")
        try fm.removeItem(at: answers)
        try Data().write(to: answers)
        let replacement = try source("new")
        XCTAssertThrowsError(try store.storeFile(from: replacement, for: material, moveSource: true))
        XCTAssertFalse(fm.fileExists(atPath: replacement.path))
        XCTAssertEqual(store.entry(for: material), entry)
        XCTAssertEqual(try Data(contentsOf: old), Data("old".utf8))
    }

    func testPinMovesFileAndAnswersToKeepDirectory() throws {
        let store = makeStore()
        let cached = try store.storeFile(from: try source(), for: material)
        try store.saveAnswers(["1": ["a": ["b"]]], for: material)
        XCTAssertTrue(cached.path.hasPrefix(cacheDir.path))

        try store.setPinned(true, for: material)
        let pinned = try XCTUnwrap(store.cachedFileURL(for: material))
        XCTAssertTrue(pinned.path.hasPrefix(keepDir.path))
        XCTAssertFalse(fm.fileExists(atPath: cached.path))

        // iOS が Caches を消しても、ピン留めした分は残る
        try? fm.removeItem(at: cacheDir)
        XCTAssertNotNil(makeStore().cachedFileURL(for: material))
        XCTAssertNotNil(makeStore().loadAnswers(for: material))

        try store.setPinned(false, for: material)
        let back = try XCTUnwrap(store.cachedFileURL(for: material))
        XCTAssertTrue(back.path.hasPrefix(cacheDir.path))
    }

    func testMigratesPinnedFilesFromOldLayout() throws {
        // 以前の版：索引もファイルも Caches の下
        let book = MaterialDocumentRef(kind: .backup, remoteId: 9, name: "資料.pdf")
        let folder = cacheDir.appendingPathComponent("files/\(book.cacheKey)", isDirectory: true)
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        try Data("%PDF-1.4".utf8).write(to: folder.appendingPathComponent("資料.pdf"))
        let entry = CachedMaterialEntry(
            key: book.cacheKey, ref: book, fileName: "資料.pdf", byteSize: 8,
            savedAt: Date(timeIntervalSince1970: 1_700_000_000), isPinned: true
        )
        try KadaiJSON.encoder.encode([entry]).write(to: cacheDir.appendingPathComponent("index.json"))

        let store = makeStore()
        let url = try XCTUnwrap(store.cachedFileURL(for: book))
        XCTAssertTrue(url.path.hasPrefix(keepDir.path))
        XCTAssertFalse(fm.fileExists(atPath: cacheDir.appendingPathComponent("index.json").path))
    }

    func testBrokenIndexIsRebuiltFromFiles() throws {
        let store = makeStore()
        let book = MaterialDocumentRef(kind: .textbook, name: "基礎英語", size: 14)
        _ = try store.storeFile(from: try source(), for: material, pinned: true)
        _ = try store.storeFile(from: try source(), for: book)
        try Data("こわれた".utf8).write(to: keepDir.appendingPathComponent("index.json"))

        let entries = store.allEntries()
        XCTAssertEqual(Set(entries.map(\.key)), [material.cacheKey, book.cacheKey])
        XCTAssertEqual(entries.first?.isPinned, true)
        XCTAssertTrue(fm.fileExists(atPath: keepDir.appendingPathComponent("index.broken.json").path))
    }

    func testOutdatedBySizeOrDate() throws {
        let store = makeStore()
        _ = try store.storeFile(from: try source(), for: material)
        XCTAssertFalse(store.isOutdated(for: material))

        var bigger = material
        bigger.size = 99
        XCTAssertTrue(store.isOutdated(for: bigger))

        var newer = material
        newer.updatedAt = Date().addingTimeInterval(60)
        XCTAssertTrue(store.isOutdated(for: newer))

        var older = material
        older.updatedAt = Date().addingTimeInterval(-3600)
        XCTAssertFalse(store.isOutdated(for: older))
    }

    func testUpdatePolicy() {
        typealias P = MaterialUpdatePolicy
        XCTAssertEqual(P.action(hasCopy: false, outdated: false, force: false, holdsLargeDownloads: true), .download)
        XCTAssertEqual(P.action(hasCopy: true, outdated: false, force: false, holdsLargeDownloads: false), .useCopy)
        XCTAssertEqual(P.action(hasCopy: true, outdated: true, force: false, holdsLargeDownloads: false), .showCopyAndUpdate)
        XCTAssertEqual(P.action(hasCopy: true, outdated: true, force: false, holdsLargeDownloads: true), .showCopyAndOffer)
        XCTAssertEqual(P.action(hasCopy: true, outdated: false, force: true, holdsLargeDownloads: true), .showCopyAndUpdate)
    }

    func testFileCheck() throws {
        XCTAssertTrue(MaterialFileCheck.isAcceptable(fileAt: try source(), isPDF: true))
        XCTAssertTrue(MaterialFileCheck.isAcceptable(fileAt: try source(), isPDF: true, expectedBytes: 14))
        XCTAssertFalse(MaterialFileCheck.isAcceptable(fileAt: try source(), isPDF: true, expectedBytes: 100))
        XCTAssertFalse(MaterialFileCheck.isAcceptable(fileAt: try source("<html>"), isPDF: true))
        XCTAssertTrue(MaterialFileCheck.isAcceptable(fileAt: try source("zip"), isPDF: false))
        XCTAssertFalse(MaterialFileCheck.isAcceptable(fileAt: try source(""), isPDF: false))
    }

    func testListCacheAndRemoveEverything() throws {
        let store = makeStore()
        _ = try store.storeFile(from: try source(), for: material, pinned: true)
        store.saveList([TextbookInfo(name: "本", size: 1)], named: "textbooks")
        XCTAssertEqual(store.loadList([TextbookInfo].self, named: "textbooks")?.value.first?.name, "本")

        store.removeEverything()
        XCTAssertNil(store.loadList([TextbookInfo].self, named: "textbooks"))
        XCTAssertNil(store.cachedFileURL(for: material))
        XCTAssertTrue(store.allEntries().isEmpty)
    }

    func testReadingPosition() throws {
        let suite = "kadai-reading-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = ReadingPositionStore(defaults: defaults)

        XCTAssertNil(store.page(for: "a"))
        store.save(100, for: "a")
        XCTAssertEqual(store.page(for: "a"), 100)
        store.save(1, for: "a")
        XCTAssertNil(store.page(for: "a"))
        store.save(3, for: "b")
        store.removeAll()
        XCTAssertNil(store.page(for: "b"))
    }

    func testSearchPlan() {
        XCTAssertEqual(PDFSearchPlan.startIndex(matchPages: [1, 5, 9], currentPage: 5), 1)
        XCTAssertEqual(PDFSearchPlan.startIndex(matchPages: [1, 5, 9], currentPage: 10), 0)
        XCTAssertEqual(PDFSearchPlan.startIndex(matchPages: [], currentPage: 0), 0)
        XCTAssertEqual(PDFSearchPlan.countText(active: 0, total: 3, truncated: false), "1/3")
        XCTAssertEqual(PDFSearchPlan.countText(active: 0, total: 500, truncated: true), "1/500件以上")
    }

    func testOpensByPages() {
        let big = 200 * 1024 * 1024
        let backup = MaterialDocumentRef(kind: .backup, remoteId: 1, name: "本.pdf", size: big)
        let live = MaterialDocumentRef(kind: .material, remoteId: 2, name: "本.pdf", size: big)
        let slides = MaterialDocumentRef(kind: .backup, remoteId: 3, name: "講義.pptx", size: 100)
        XCTAssertTrue(backup.opensByPages)
        XCTAssertTrue(MaterialDocumentRef(kind: .unblocked, remoteId: 4, name: "解答").opensByPages)
        XCTAssertFalse(live.opensByPages)
        XCTAssertFalse(slides.opensByPages)
        XCTAssertFalse(backup.savesOnOpen(unmetered: false))
        XCTAssertTrue(backup.savesOnOpen(unmetered: true))
        XCTAssertTrue(MaterialDocumentRef(kind: .backup, remoteId: 5, name: "小.pdf", size: 1024).savesOnOpen(unmetered: false))
        XCTAssertFalse(MaterialDocumentRef(kind: .textbook, name: "本", size: 1024).savesOnOpen(unmetered: false))
        XCTAssertEqual(MaterialDocumentRef.totalSize(contentRange: "bytes 0-0/12345"), 12345)
        XCTAssertNil(MaterialDocumentRef.totalSize(contentRange: "bytes 0-0/*"))
        XCTAssertNil(MaterialDocumentRef.totalSize(contentRange: nil))
    }

    func testSubmissionRules() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        XCTAssertEqual(SubmissionRules.sanitizeStudentNumber("3１3a5 6789"), "33567")
        XCTAssertTrue(SubmissionRules.isLocked(unlockAt: now.addingTimeInterval(1), now: now))
        XCTAssertFalse(SubmissionRules.isLocked(unlockAt: nil, now: now))
        XCTAssertTrue(SubmissionRules.isOverdue(dueAt: now, now: now))
        XCTAssertFalse(SubmissionRules.isOverdue(dueAt: nil, now: now))
        XCTAssertEqual(SubmissionRules.scheduledTimeText(unlockAt: nil), "公開時刻")
    }
}
