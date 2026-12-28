import Foundation
import GRDB
import XCTest
@testable import KadaiCore

private final class MockMaterialsURLProtocol: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var handler: ((URLRequest) throws -> (HTTPURLResponse, Data))?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let handler = Self.handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
            return
        }
        do {
            let (resp, data) = try handler(request)
            client?.urlProtocol(self, didReceive: resp, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

final class MaterialsAndSyllabusTests: XCTestCase {
    private func makeMockAPI() -> URLSessionKadaiAPI {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.protocolClasses = [MockMaterialsURLProtocol.self]
        let session = URLSession(configuration: cfg)
        return URLSessionKadaiAPI(
            baseURL: URL(string: "https://kadai.example.com")!,
            session: session,
            tokenProvider: { "bearer-materials-token" }
        )
    }

    private func requestBodyBytes(_ req: URLRequest) -> Data {
        if let body = req.httpBody { return body }
        guard let stream = req.httpBodyStream else { return Data() }
        stream.open()
        defer { stream.close() }
        var out = Data()
        let buf = UnsafeMutablePointer<UInt8>.allocate(capacity: 4096)
        defer { buf.deallocate() }
        while stream.hasBytesAvailable {
            let n = stream.read(buf, maxLength: 4096)
            if n > 0 { out.append(buf, count: n) } else { break }
        }
        return out
    }

    func testDecodeCourseMaterialsAndBackupPreference() throws {
        let json = """
        {
          "available": true,
          "reason": null,
          "groups": [
            {
              "name": "第1回",
              "files": [
                {
                  "id": 101,
                  "name": "講義資料.pdf",
                  "size": 204800,
                  "content_type": "application/pdf",
                  "updated_at": "2026-12-10T01:00:00Z",
                  "locked": false,
                  "backup_id": 501
                },
                {
                  "id": 102,
                  "name": "解説スライド",
                  "size": 1024,
                  "content_type": "application/pdf",
                  "updated_at": null,
                  "locked": true,
                  "backup_id": null
                }
              ]
            }
          ],
          "unblocked": [
            {
              "id": 201,
              "name": "第1回解答.pdf",
              "size": 51200,
              "updated_at": "2026-12-11T02:00:00Z"
            }
          ],
          "backups": [
            {
              "id": 501,
              "name": "講義資料.pdf",
              "size": 204800,
              "backed_up_at": "2026-12-10T01:30:00Z"
            }
          ]
        }
        """
        let res = try KadaiJSON.decoder.decode(CourseMaterialsResponse.self, from: Data(json.utf8))
        XCTAssertTrue(res.available)
        XCTAssertEqual(res.groups.count, 1)

        let f1 = res.groups[0].files[0]
        XCTAssertTrue(f1.isPDF)
        XCTAssertTrue(f1.isAccessible)
        let ref1 = f1.toDocumentRef()
        XCTAssertEqual(ref1.kind, .backup)
        XCTAssertEqual(ref1.remoteId, 501)

        let f2 = res.groups[0].files[1]
        XCTAssertTrue(f2.isPDF)
        XCTAssertFalse(f2.isAccessible)
        XCTAssertEqual(f2.toDocumentRef().kind, .material)

        XCTAssertEqual(res.unblocked.first?.toDocumentRef().kind, .unblocked)
        XCTAssertEqual(res.backups.first?.toDocumentRef().kind, .backup)
    }

    func testDecodeSyllabusDetailPreservesJapaneseKeysAndBuildsOfflineDetail() throws {
        let json = """
        {
          "year": 2026,
          "code": "c101",
          "name": "構造力学Ⅱ",
          "name_en": "Structural Mechanics II",
          "teachers": "山田太郎",
          "dept": "生産工学部 土木工学科",
          "grade": "2",
          "credits": "2",
          "term_text": "後学期(4Q)",
          "slots_text": "第４クォーター 木曜日 ３時限",
          "purpose": "応力解析を学ぶ。",
          "position": "専門必修",
          "goals": "不静定構造物を解ける。",
          "grading": "試験70%",
          "notes": "電卓持参",
          "plan": [
            {"no": "第1回", "teacher": "山田太郎", "body": "静定と不静定"}
          ],
          "textbooks": [
            {"タイトル": "建築・土木構造力学", "著者名": "山田", "出版社": "共立出版", "ISBN": "978-4-00000-0"}
          ],
          "references": [
            {"タイトル": "構造力学演習"}
          ],
          "contact": "yamada@example.jp",
          "extra": {
            "オフィスアワー": "木曜5限",
            "実務経験のある教員による授業科目": "該当"
          },
          "classrooms": [
            {"slot": "木3", "rooms": "39号館302", "certain": true}
          ]
        }
        """
        let detail = try JSONDecoder().decode(SyllabusDetail.self, from: Data(json.utf8))
        XCTAssertEqual(detail.nameEn, "Structural Mechanics II")
        XCTAssertEqual(detail.termText, "後学期(4Q)")
        XCTAssertEqual(detail.textbooks.first?["タイトル"], "建築・土木構造力学")
        XCTAssertEqual(detail.extra["オフィスアワー"], "木曜5限")
        XCTAssertEqual(detail.classrooms.first?.rooms, "39号館302")

        let item = SyllabusItem(
            year: 2026, code: "c101", name: "構造力学Ⅱ", nameEn: "Structural Mechanics II",
            teachers: "山田太郎", dept: "生産工学部 土木工学科", grade: "2", credits: "2",
            termText: "後学期(4Q)", slotsText: "第４クォーター 木曜日 ３時限", quarters: "4",
            purpose: "応力解析を学ぶ。", goals: "不静定構造物を解ける。", grading: "試験70%",
            notes: "電卓持参",
            planJson: "[{\"no\":\"第1回\",\"teacher\":\"山田\",\"body\":\"導入\"}]",
            textbooksJson: "[{\"タイトル\":\"基礎テキスト\"}]"
        )
        let offline = SyllabusDetail(offline: item, classrooms: [CourseTimetableSlot(slot: "木3", rooms: "39202", certain: true)])
        XCTAssertEqual(offline.plan.count, 1)
        XCTAssertEqual(offline.plan[0].body, "導入")
        XCTAssertEqual(offline.textbooks.first?["タイトル"], "基礎テキスト")
        XCTAssertEqual(offline.classrooms.first?.rooms, "39202")
    }

    func testExportHeader() throws {
        let header = Data("STROKE01".utf8) + Data([0, 0, 1, 47, 0, 0, 0, 0, 11, 64, 0, 0])
        let decoded = try XCTUnwrap(StrokeBookHeader(header))
        XCTAssertEqual(decoded.templateId, 303)
        XCTAssertEqual(decoded.size, 180 * 1024 * 1024)
        XCTAssertNil(StrokeBookHeader(header.dropLast()))
        XCTAssertNil(StrokeBookHeader(Data(repeating: 0, count: 20)))
    }

    func testStrokeBookAnswers() throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: url) }
        func read(_ version: String, _ section: Data, extra: Int = 0) throws -> StrokeBookHeader.Answers {
            let prefix = Data(version.utf8) + Data([0, 0, 1, 144, 0, 0, 0, 0, 0, 0, 0, 5])
            let pdf = Data("%PDF-".utf8)
            let file = prefix + section + pdf
            try file.write(to: url)
            let input = try FileHandle(forReadingFrom: url)
            defer { try? input.close() }
            let bytes = try XCTUnwrap(try input.read(upToCount: StrokeBookHeader.length))
            let header = try XCTUnwrap(StrokeBookHeader(bytes))
            let answers = try header.readAnswers(from: input, fileSize: file.count + extra)
            XCTAssertEqual(try input.readToEnd(), pdf)
            return answers
        }
        func section(_ json: String) -> Data {
            Data([0, 0, 0, UInt8(json.utf8.count)]) + Data(json.utf8)
        }
        let data = section(#"{"60":{"単語":["橋"],"解答":["3"]}}"#)
        XCTAssertEqual(try read("STROKE02", data), ["60": ["単語": ["橋"], "解答": ["3"]]])
        XCTAssertTrue(try read("STROKE01", Data()).isEmpty)
        XCTAssertTrue(try read("STROKE02", section("{}")).isEmpty)
        XCTAssertThrowsError(try read("STROKE01", data))
        XCTAssertThrowsError(try read("STROKE02", data, extra: -1))
        XCTAssertThrowsError(try read("STROKE02", data, extra: 1))
        XCTAssertThrowsError(try read("STROKE02", section("{!")))
        XCTAssertThrowsError(try read("STROKE02", section(#"{"60":{"解答":[1]}}"#)))
        XCTAssertThrowsError(try read("STROKE02", Data([0, 16, 0, 1]), extra: 1_048_577))
        XCTAssertNil(StrokeBookHeader(Data("STROKE02".utf8) + Data([0,0,0,1,0,0,0,0,32,0,0,1])))
    }

    func testImportedPaperPages() {
        let map = PaperPages(anchors: [14: 10, 18: 16])
        XCTAssertEqual(map.label(1, original: nil), "1")
        XCTAssertEqual(map.label(2, original: " 60 "), "60")
        XCTAssertEqual(map.label(14, original: "64"), "10")
        XCTAssertEqual(map.label(17, original: nil), "13")
        XCTAssertEqual(map.label(19, original: "65"), "17")
        XCTAssertTrue(TextbookAnswerHelper.isBiologyLesson("やさしい基礎生物学 第03回"))
        let ref = MaterialDocumentRef(kind: .textbook, remoteId: 400, name: "本")
        XCTAssertFalse(ref.opensByPages)
        XCTAssertFalse(ref.savesOnOpen(unmetered: true))
    }

    func testTextbookAnswerHelperParsingAndGrouping() {
        let v1 = TextbookAnswerHelper.parseVocabLine("ampere (amps)［アンピア（アンプス）］（名）：アンペア（電流の単位）")
        XCTAssertEqual(v1.english, "ampere (amps)")
        XCTAssertEqual(v1.katakana, "アンピア（アンプス）")
        XCTAssertEqual(v1.rest, "（名）：アンペア（電流の単位）")
        XCTAssertEqual(
            TextbookAnswerHelper.speechText(for: "ampere (amps)［アンピア（アンプス）］（名）：アンペア", isVocab: true),
            "ampere"
        )
        XCTAssertEqual(
            TextbookAnswerHelper.speechText(for: "electric［イレクトリック］（形）：電気の", isVocab: true),
            "electric"
        )
        XCTAssertEqual(
            TextbookAnswerHelper.speechText(for: "Voltage（空欄1） / current", isVocab: false),
            "Voltage, current"
        )
        XCTAssertNil(TextbookAnswerHelper.speechText(for: "(d) → (a) → (c) → (b)", isVocab: false))
        XCTAssertNil(TextbookAnswerHelper.speechText(for: "(c)", isVocab: false))

        let books = [
            TextbookInfo(name: "理工系学生のための基礎英語Ⅰ", size: 180_000_000),
            TextbookInfo(name: "やさしい基礎生物学 第10回（6月1日）", size: 2_000_000),
            TextbookInfo(name: "やさしい基礎生物学 第2回（4月20日）", size: 1_500_000),
            TextbookInfo(name: "構造力学資料", size: 500_000),
        ]
        let grouped = TextbookAnswerHelper.groupTextbooks(books)
        XCTAssertEqual(grouped.count, 3)
        if case .biologyGroup(let title, let lessons) = grouped[1] {
            XCTAssertEqual(title, "やさしい基礎生物学")
            XCTAssertEqual(lessons.map(\.label), ["第2回（4月20日）", "第10回（6月1日）"])
        } else {
            XCTFail("expected biologyGroup at index 1")
        }

        XCTAssertEqual(TextbookAnswerHelper.sortedPageLabels(["100", "61", "60", "iv"]), ["60", "61", "100", "iv"])
        XCTAssertEqual(TextbookAnswerHelper.formatByteSize(512 * 1024), "512KB")
        XCTAssertEqual(TextbookAnswerHelper.formatByteSize(188_743_680), "180.0MB")
    }

    func testSyllabusHelperFormatting() {
        let slotsText = "第２クォーター 火曜日 １時限 / 第２クォーター 金曜日 ２時限"
        XCTAssertEqual(SyllabusHelper.computeSlotKeys(slotsText: slotsText), "|2火1||2金2|")
        XCTAssertEqual(SyllabusHelper.compactSlots(slotsText: slotsText, termText: ""), "2Q 火1・金2")
        XCTAssertEqual(
            SyllabusHelper.computeSlotKeys(slotsText: "前学期 水曜日 3時限"),
            "|0水3|"
        )
        XCTAssertEqual(
            SyllabusHelper.compactSlots(slotsText: "前学期 水曜日 3時限", termText: ""),
            "前学期 水3"
        )
        XCTAssertEqual(SyllabusHelper.shortDept("生産工学部 土木工学科"), "土木工学科")

        let grouped = SyllabusHelper.groupTimetableSlots([
            CourseTimetableSlot(slot: "月3", rooms: "39号館302", certain: true),
            CourseTimetableSlot(slot: "木3", rooms: "39号館302", certain: true),
            CourseTimetableSlot(slot: "月4", rooms: "39号館302", certain: true),
            CourseTimetableSlot(slot: "金2", rooms: "1201または1202", certain: false),
        ])
        XCTAssertEqual(grouped.count, 2)
        XCTAssertEqual(grouped[0].slots, ["月3", "木3", "月4"])
        XCTAssertEqual(grouped[0].rooms, "39号館302")
    }

    func testMaterialCacheStoreLifecycleAndPinning() throws {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("kadai-cache-test-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: dir) }

        let store = MaterialCacheStore(directory: dir)
        let tmp = fm.temporaryDirectory.appendingPathComponent("src-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        try Data("%PDF-1.4\nhello".utf8).write(to: tmp)

        let pdfRefNoExt = MaterialDocumentRef(
            kind: .unblocked,
            remoteId: 77,
            name: "第1回/解答:テスト",
            size: 14,
            contentType: "application/pdf"
        )
        let saved = try store.storeFile(from: tmp, for: pdfRefNoExt, pinned: true)
        XCTAssertTrue(saved.lastPathComponent.hasSuffix(".pdf"))
        XCTAssertFalse(saved.lastPathComponent.contains("/"))
        XCTAssertEqual(store.cachedFileURL(for: pdfRefNoExt), saved)

        let bookRef = MaterialDocumentRef(kind: .textbook, remoteId: nil, name: "理工系学生のための基礎英語Ⅰ", size: 14)
        _ = try store.storeFile(from: tmp, for: bookRef, pinned: false)
        try store.saveAnswers(["60": [TextbookAnswerHelper.vocabSectionLabel: ["electric［イレクトリック］（形）：電気の"]]], for: bookRef)
        XCTAssertEqual(store.loadAnswers(for: bookRef)?["60"]?[TextbookAnswerHelper.vocabSectionLabel]?.count, 1)
        XCTAssertEqual(store.totalBytes(), 28)

        try store.clearAll(keepPinned: true)
        XCTAssertNotNil(store.cachedFileURL(for: pdfRefNoExt))
        XCTAssertNil(store.cachedFileURL(for: bookRef))
        XCTAssertNil(store.loadAnswers(for: bookRef))

        try store.clearAll(keepPinned: false)
        XCTAssertNil(store.cachedFileURL(for: pdfRefNoExt))
        XCTAssertEqual(store.totalBytes(), 0)
    }

    private func migratedSyllabusDatabase() throws -> LocalDatabase {
        // v1 スキーマのみの DB を作ってデータを入れたあと、LocalDatabase を開いて v2 マイグレーションを検証する
        let queue = try DatabaseQueue()
        var v1 = DatabaseMigrator()
        v1.registerMigration("v1") { db in
            try db.execute(sql: """
            CREATE TABLE sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE assignments (id TEXT PRIMARY KEY, course_id INTEGER NOT NULL, course_name TEXT NOT NULL, type TEXT NOT NULL, quiz_kind TEXT, title TEXT NOT NULL, description_html TEXT, due_at TEXT, unlock_at TEXT, html_url TEXT, form_urls_json TEXT NOT NULL, status TEXT NOT NULL, done_source TEXT, mismatch INTEGER NOT NULL, is_past INTEGER NOT NULL, scheduled_status TEXT, updated_at TEXT);
            CREATE TABLE courses (id INTEGER PRIMARY KEY, name TEXT NOT NULL, selected INTEGER NOT NULL, term_label TEXT NOT NULL, is_current INTEGER NOT NULL, is_past INTEGER NOT NULL, timetable_json TEXT NOT NULL, syllabus_year INTEGER, syllabus_code TEXT);
            CREATE TABLE calendar_days (date TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
            CREATE TABLE portal_messages (id INTEGER PRIMARY KEY, title TEXT NOT NULL, sender TEXT NOT NULL, received_at TEXT, body TEXT, attachments_json TEXT, urls_json TEXT);
            CREATE TABLE syllabus_courses (year INTEGER NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, teachers TEXT NOT NULL, dept TEXT NOT NULL, grade TEXT NOT NULL, term_text TEXT NOT NULL, slots_text TEXT NOT NULL, grading TEXT NOT NULL, payload_json TEXT NOT NULL, PRIMARY KEY (year, code));
            CREATE VIRTUAL TABLE syllabus_fts USING fts5(code, name, teachers, grading, search_body, tokenize='trigram');
            CREATE TABLE pending_mutations (id INTEGER PRIMARY KEY AUTOINCREMENT, assignment_id TEXT NOT NULL, action TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE quiz_drafts (assignment_id TEXT NOT NULL, quiz_kind TEXT NOT NULL, attempt_key TEXT NOT NULL, item_key TEXT NOT NULL, identity_hash TEXT NOT NULL, response_json TEXT NOT NULL, saved_at TEXT NOT NULL, PRIMARY KEY (assignment_id, attempt_key, item_key));
            """)
            try db.execute(sql: "INSERT INTO sync_meta VALUES ('syllabus_etag', 'old')")
            let item = SyllabusItem(
                year: 2026, code: "c200", name: "水理学演習Ⅱ（建築）", nameEn: "", teachers: "ＡＢ先生",
                dept: "ＣＤ学科", grade: "１年", credits: "2",
                termText: "第２クォーター", slotsText: "第２クォーター 火曜日 １時限", quarters: "2",
                purpose: "ＥＦ法で流れの基礎", goals: "", grading: "", notes: "",
                planJson: "[]", textbooksJson: "[]"
            )
            let payload = String(decoding: try KadaiJSON.encoder.encode(item), as: UTF8.self)
            try db.execute(
                sql: "INSERT INTO syllabus_courses (year, code, name, teachers, dept, grade, term_text, slots_text, grading, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                arguments: [item.year, item.code, item.name, item.teachers, item.dept, item.grade, item.termText, item.slotsText, item.grading, payload]
            )
            try db.execute(
                sql: "INSERT INTO syllabus_fts (rowid, code, name, teachers, grading, search_body) VALUES (1, ?, ?, ?, ?, ?)",
                arguments: [item.code, item.name, item.teachers, item.grading, item.name]
            )
        }
        try v1.migrate(queue)

        return try LocalDatabase(writer: queue)
    }

    func testLocalDatabaseMigrationAndFilteredSyllabusSearch() async throws {
        let db = try migratedSyllabusDatabase()
        let migrated = try db.searchSyllabus(
            query: "",
            filter: SyllabusSearchFilter(quarter: 2, weekday: "火", period: 1)
        )
        XCTAssertEqual(migrated.total, 1)
        XCTAssertEqual(migrated.items.first?.code, "c200")

        XCTAssertNil(try db.syllabusEtag())
        let item = try XCTUnwrap(migrated.items.first)
        let api = FakeAPI(syncResponse: makeSync([], etag: "old"))
        api.bundle = SyllabusBundle(etag: "old", count: 1, items: [item])
        let engine = SyncEngine(api: api, db: db)
        for pass in 0...1 {
            if pass == 1 {
                _ = try await engine.sync()
                XCTAssertEqual(api.bundleFetches, 1)
                XCTAssertEqual(try db.syllabusEtag(), "old")
                _ = try await engine.sync()
                XCTAssertEqual(api.bundleFetches, 1)
            }
            for term in ["", "演習II", "(建築)", "Ⅱ", "II", "AB先", "AB", "CD学", "CD", "EF法", "EF", "演習Ⅱ EF"] {
                let result = try db.searchSyllabus(query: term, filter: .init(grade: "1年", dept: "CD"))
                XCTAssertEqual(result.items.first?.name, "水理学演習Ⅱ（建築）", term)
                XCTAssertEqual(result.items.first?.grade, "１年")
            }
        }

        // 新規登録とページネーション・複合検索
        try db.replaceSyllabus(SyllabusBundle(etag: "e2", count: 3, items: [
            SyllabusItem(year: 2026, code: "c101", name: "構造力学及び演習Ⅱ", nameEn: "", teachers: "山田", dept: "生産工学部 土木工学科", grade: "2", credits: "2", termText: "4Q", slotsText: "第４クォーター 木曜日 ３時限", quarters: "4", purpose: "不静定構造解析", goals: "", grading: "試験70%", notes: "", planJson: "[{\"no\":\"第1回\",\"teacher\":\"山田\",\"body\":\"仮想仕事法\"}]", textbooksJson: "[]"),
            SyllabusItem(year: 2026, code: "c102", name: "交通計画", nameEn: "", teachers: "高橋", dept: "生産工学部 土木工学科", grade: "3", credits: "2", termText: "4Q", slotsText: "第４クォーター 金曜日 ２時限", quarters: "4", purpose: "需要予測", goals: "", grading: "レポート", notes: "", planJson: "[]", textbooksJson: "[]"),
            SyllabusItem(year: 2026, code: "c103", name: "情報処理基礎", nameEn: "", teachers: "伊藤", dept: "生産工学部 数理情報工学科", grade: "1", credits: "2", termText: "1Q", slotsText: "第１クォーター 月曜日 １時限", quarters: "1", purpose: "Python", goals: "", grading: "課題", notes: "", planJson: "[]", textbooksJson: "[]"),
        ]))

        let opts = try db.syllabusFilterOptions()
        XCTAssertEqual(opts.count, 3)
        XCTAssertEqual(opts.depts, ["生産工学部 土木工学科", "生産工学部 数理情報工学科"])
        XCTAssertEqual(opts.grades, ["1", "2", "3"])

        // 授業計画（planJson）も FTS 対象に入る
        let planHit = try db.searchSyllabus(query: "仮想仕事法", filter: SyllabusSearchFilter(quarter: 4, weekday: "木", period: 3))
        XCTAssertEqual(planHit.items.map(\.code), ["c101"])

        // 3文字以上の語 + 3文字未満の語（混合検索）
        let mixedSlot = try db.searchSyllabus(query: "構造力学 木3")
        XCTAssertEqual(mixedSlot.items.map(\.code), ["c101"])
        let mixedTeacher = try db.searchSyllabus(query: "構造力学 山田")
        XCTAssertEqual(mixedTeacher.items.map(\.code), ["c101"])

        // ページネーション + 大文字小文字無視の単体取得
        let page1 = try db.searchSyllabus(query: "", filter: SyllabusSearchFilter(dept: "土木工学科"), limit: 1, offset: 0)
        let page2 = try db.searchSyllabus(query: "", filter: SyllabusSearchFilter(dept: "土木工学科"), limit: 1, offset: 1)
        XCTAssertEqual(page1.total, 2)
        XCTAssertEqual(page1.items.count, 1)
        XCTAssertEqual(page2.items.count, 1)
        XCTAssertNotEqual(page1.items[0].code, page2.items[0].code)
        XCTAssertEqual(try db.syllabusItem(year: 2026, code: "C101")?.name, "構造力学及び演習Ⅱ")

        // updateCourses
        try db.updateCourses([
            CourseInfo(id: 55, name: "土木計測", selected: true, termLabel: "4Q", isCurrent: true, isPast: false, timetable: [], syllabusYear: 2026, syllabusCode: "c101")
        ])
        XCTAssertEqual(try db.courses().map(\.id), [55])
    }

    func testMaterialsAPIsViaMockURLProtocol() async throws {
        let api = makeMockAPI()

        MockMaterialsURLProtocol.handler = { req in
            XCTAssertEqual(req.value(forHTTPHeaderField: "Authorization"), "Bearer bearer-materials-token")
            let path = req.url?.path.removingPercentEncoding ?? req.url?.path ?? ""
            if path == "/api/courses/10/materials" {
                let resp = HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (resp, Data("{\"available\":true,\"groups\":[],\"unblocked\":[],\"backups\":[]}".utf8))
            }
            if path == "/api/textbooks" {
                let resp = HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (resp, Data("[{\"name\":\"理工系学生のための基礎英語Ⅰ\",\"size\":188743680}]".utf8))
            }
            if path == "/api/syllabus/2026/c101" {
                let resp = HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
                return (resp, Data("{\"year\":2026,\"code\":\"c101\",\"name\":\"構造力学\",\"extra\":{\"場所\":\"実籾\"},\"textbooks\":[],\"references\":[],\"plan\":[],\"classrooms\":[]}".utf8))
            }
            let resp = HTTPURLResponse(url: req.url!, statusCode: 404, httpVersion: nil, headerFields: nil)!
            return (resp, Data())
        }

        let mats = try await api.fetchCourseMaterials(courseId: 10)
        XCTAssertTrue(mats.available)

        let books = try await api.fetchTextbooks()
        XCTAssertEqual(books.count, 1)

        let syl = try await api.fetchSyllabusDetail(year: 2026, code: "c101")
        XCTAssertEqual(syl.extra["場所"], "実籾")

        XCTAssertThrowsError(try api.materialDownloadRequest(for: books[0].toDocumentRef()))
    }
}
