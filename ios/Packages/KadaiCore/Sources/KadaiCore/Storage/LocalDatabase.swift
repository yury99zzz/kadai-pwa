import Foundation
import GRDB

/// 端末内の Local-First DB（設計書 4.2）。Application Support/kadai_local.sqlite に置く。
public struct LocalAssignment: Sendable, Equatable {
    public var id: String
    public var courseId: Int
    public var courseName: String
    public var type: String
    public var quizKind: String?
    public var title: String
    public var descriptionHtml: String?
    public var dueAt: Date?
    public var unlockAt: Date?
    public var htmlUrl: String?
    public var formUrls: [String]
    public var status: AssignmentStatus
    public var doneSource: String?
    public var mismatch: Bool
    public var isPast: Bool
    public var scheduledStatus: String?
    public var updatedAt: Date?

    public init(
        id: String, courseId: Int = 0, courseName: String = "", type: String = "assignment",
        quizKind: String? = nil, title: String, descriptionHtml: String? = nil,
        dueAt: Date? = nil, unlockAt: Date? = nil, htmlUrl: String? = nil, formUrls: [String] = [],
        status: AssignmentStatus = .pending, doneSource: String? = nil, mismatch: Bool = false,
        isPast: Bool = false, scheduledStatus: String? = nil, updatedAt: Date? = nil
    ) {
        self.id = id
        self.courseId = courseId
        self.courseName = courseName
        self.type = type
        self.quizKind = quizKind
        self.title = title
        self.descriptionHtml = descriptionHtml
        self.dueAt = dueAt
        self.unlockAt = unlockAt
        self.htmlUrl = htmlUrl
        self.formUrls = formUrls
        self.status = status
        self.doneSource = doneSource
        self.mismatch = mismatch
        self.isPast = isPast
        self.scheduledStatus = scheduledStatus
        self.updatedAt = updatedAt
    }
}

public final class LocalDatabase: @unchecked Sendable {
    let writer: any DatabaseWriter

    public init(writer: any DatabaseWriter) throws {
        self.writer = writer
        try Self.migrator.migrate(writer)
    }

    public static func inMemory() throws -> LocalDatabase {
        try LocalDatabase(writer: try DatabaseQueue())
    }

    /// ファイルに保存する DB（WAL）。初回ロック解除後はバックグラウンド同期からも読み書きできる保護属性にする。
    public static func open(path: String) throws -> LocalDatabase {
        let pool = try DatabasePool(path: path)
        #if os(iOS)
        try? FileManager.default.setAttributes(
            [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
            ofItemAtPath: path
        )
        #endif
        return try LocalDatabase(writer: pool)
    }

    static var migrator: DatabaseMigrator {
        var m = DatabaseMigrator()
        m.registerMigration("v1") { db in
            try db.execute(sql: """
            CREATE TABLE sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE assignments (
                id TEXT PRIMARY KEY,
                course_id INTEGER NOT NULL,
                course_name TEXT NOT NULL,
                type TEXT NOT NULL,
                quiz_kind TEXT,
                title TEXT NOT NULL,
                description_html TEXT,
                due_at TEXT,
                unlock_at TEXT,
                html_url TEXT,
                form_urls_json TEXT NOT NULL,
                status TEXT NOT NULL,
                done_source TEXT,
                mismatch INTEGER NOT NULL,
                is_past INTEGER NOT NULL,
                scheduled_status TEXT,
                updated_at TEXT
            );
            CREATE TABLE courses (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                selected INTEGER NOT NULL,
                term_label TEXT NOT NULL,
                is_current INTEGER NOT NULL,
                is_past INTEGER NOT NULL,
                timetable_json TEXT NOT NULL,
                syllabus_year INTEGER,
                syllabus_code TEXT
            );
            CREATE TABLE calendar_days (date TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
            CREATE TABLE portal_messages (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                sender TEXT NOT NULL,
                received_at TEXT,
                body TEXT,
                attachments_json TEXT,
                urls_json TEXT
            );
            CREATE TABLE syllabus_courses (
                year INTEGER NOT NULL,
                code TEXT NOT NULL,
                name TEXT NOT NULL,
                teachers TEXT NOT NULL,
                dept TEXT NOT NULL,
                grade TEXT NOT NULL,
                term_text TEXT NOT NULL,
                slots_text TEXT NOT NULL,
                grading TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (year, code)
            );
            CREATE VIRTUAL TABLE syllabus_fts USING fts5(
                code, name, teachers, grading, search_body,
                tokenize='trigram'
            );
            CREATE TABLE pending_mutations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignment_id TEXT NOT NULL,
                action TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE quiz_drafts (
                assignment_id TEXT NOT NULL,
                quiz_kind TEXT NOT NULL,
                attempt_key TEXT NOT NULL,
                item_key TEXT NOT NULL,
                identity_hash TEXT NOT NULL,
                response_json TEXT NOT NULL,
                saved_at TEXT NOT NULL,
                PRIMARY KEY (assignment_id, attempt_key, item_key)
            );
            """)
        }
        return m
    }

    // MARK: - メタ情報

    public func meta(_ key: String) throws -> String? {
        try writer.read { db in
            try String.fetchOne(db, sql: "SELECT value FROM sync_meta WHERE key = ?", arguments: [key])
        }
    }

    public func setMeta(_ key: String, _ value: String) throws {
        try writer.write { db in
            try db.execute(
                sql: "INSERT INTO sync_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                arguments: [key, value]
            )
        }
    }

    public func lastSyncedAt() throws -> Date? {
        try meta("last_synced_at").flatMap { KadaiDate.parse($0) }
    }

    // MARK: - 課題

    public func assignments() throws -> [LocalAssignment] {
        try writer.read { db in
            try Row.fetchAll(db, sql: "SELECT * FROM assignments ORDER BY due_at IS NULL, due_at, id").map(Self.assignment(from:))
        }
    }

    static func assignment(from row: Row) -> LocalAssignment {
        let dueStr: String? = row["due_at"]
        let unlockStr: String? = row["unlock_at"]
        let updatedStr: String? = row["updated_at"]
        let formJson: String = row["form_urls_json"]
        let forms = (try? JSONDecoder().decode([String].self, from: Data(formJson.utf8))) ?? []
        let statusStr: String = row["status"]
        let mismatch: Int = row["mismatch"]
        let isPast: Int = row["is_past"]
        return LocalAssignment(
            id: row["id"],
            courseId: row["course_id"],
            courseName: row["course_name"],
            type: row["type"],
            quizKind: row["quiz_kind"],
            title: row["title"],
            descriptionHtml: row["description_html"],
            dueAt: dueStr.flatMap { KadaiDate.parse($0) },
            unlockAt: unlockStr.flatMap { KadaiDate.parse($0) },
            htmlUrl: row["html_url"],
            formUrls: forms,
            status: AssignmentStatus(rawValue: statusStr) ?? .pending,
            doneSource: row["done_source"],
            mismatch: mismatch != 0,
            isPast: isPast != 0,
            scheduledStatus: row["scheduled_status"],
            updatedAt: updatedStr.flatMap { KadaiDate.parse($0) }
        )
    }

    // MARK: - 同期結果の反映

    /// サーバーの一括同期結果で端末内の表示用データを丸ごと置き換える（1 トランザクション）。
    /// 未送信の操作が残っている時に呼ぶと表示が巻き戻るので、SyncEngine は必ず先に溜めた操作を送ってから呼ぶ。
    public func apply(sync r: SyncResponse) throws {
        let now = KadaiDate.format(r.serverNow)
        try writer.write { db in
            try db.execute(sql: "DELETE FROM assignments")
            for a in r.assignments {
                let forms = String(decoding: try JSONEncoder().encode(a.formUrls), as: UTF8.self)
                let doneSource: String? = a.done ? (a.doneByCanvas ? "canvas" : "manual") : nil
                try db.execute(
                    sql: """
                    INSERT INTO assignments (id, course_id, course_name, type, quiz_kind, title, description_html,
                        due_at, unlock_at, html_url, form_urls_json, status, done_source, mismatch, is_past,
                        scheduled_status, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    arguments: [
                        a.id, a.courseId, a.courseName, a.type, a.quizKind, a.title, a.description,
                        a.dueAt.map(KadaiDate.format), a.unlockAt.map(KadaiDate.format), a.htmlUrl, forms,
                        a.status.rawValue, doneSource, a.canvasUnsubmitted ? 1 : 0, a.isPast ? 1 : 0,
                        a.scheduledStatus, now,
                    ]
                )
            }

            try db.execute(sql: "DELETE FROM courses")
            for c in r.courses {
                let tt = String(decoding: try JSONEncoder().encode(c.timetable), as: UTF8.self)
                try db.execute(
                    sql: """
                    INSERT INTO courses (id, name, selected, term_label, is_current, is_past, timetable_json,
                        syllabus_year, syllabus_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    arguments: [
                        c.id, c.name, c.selected ? 1 : 0, c.termLabel, c.isCurrent ? 1 : 0, c.isPast ? 1 : 0,
                        tt, c.syllabusYear, c.syllabusCode,
                    ]
                )
            }

            try db.execute(sql: "DELETE FROM calendar_days")
            for day in r.calendarDays {
                guard let date = day["date"]?.stringValue else { continue }
                try db.execute(
                    sql: "INSERT OR REPLACE INTO calendar_days (date, payload_json) VALUES (?, ?)",
                    arguments: [date, try day.jsonString()]
                )
            }

            // お知らせは本文のキャッシュを残したいので、消えたものだけ削除して他は一覧情報だけ更新する
            let ids = r.portalMessages.compactMap { $0["id"]?.intValue }
            if ids.isEmpty {
                try db.execute(sql: "DELETE FROM portal_messages")
            } else {
                let marks = ids.map { _ in "?" }.joined(separator: ",")
                try db.execute(
                    sql: "DELETE FROM portal_messages WHERE id NOT IN (\(marks))",
                    arguments: StatementArguments(ids)
                )
            }
            for m in r.portalMessages {
                guard let id = m["id"]?.intValue else { continue }
                try db.execute(
                    sql: """
                    INSERT INTO portal_messages (id, title, sender, received_at) VALUES (?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET title = excluded.title, sender = excluded.sender,
                        received_at = excluded.received_at
                    """,
                    arguments: [id, m["title"]?.stringValue ?? "", m["sender"]?.stringValue ?? "", m["received_at"]?.stringValue]
                )
            }

            let meJson = String(decoding: try KadaiJSON.encoder.encode(r.me), as: UTF8.self)
            let metas: [(String, String)] = [
                ("last_synced_at", now),
                ("me_json", meJson),
                ("timetable_json", try r.timetable.jsonString()),
                ("class_notices_json", try JSONValue.array(r.classNotices).jsonString()),
                ("patch_notes_json", try JSONValue.array(r.patchNotes).jsonString()),
                ("pending_state_hash", r.pendingStateHash),
                ("canvas_linked", r.canvasLinked ? "1" : "0"),
                ("canvas_status", r.canvasStatus ?? ""),
                ("server_syllabus_etag", r.syllabusEtag),
            ]
            for (k, v) in metas {
                try db.execute(
                    sql: "INSERT INTO sync_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    arguments: [k, v]
                )
            }
            // 取得している間に画面の操作が溜まっていたら、サーバーの古い状態で上書きして巻き戻さないよう、
            // まだ送っていない操作を作成順にかけ直す（同じトランザクション内）
            for row in try Row.fetchAll(db, sql: "SELECT assignment_id, action FROM pending_mutations ORDER BY id") {
                let id: String = row["assignment_id"]
                let actionStr: String = row["action"]
                if let action = MutationAction(rawValue: actionStr) {
                    try Self.applyOptimistic(db, action, id)
                }
            }
        }
    }

    public func calendarDays() throws -> [JSONValue] {
        try writer.read { db in
            try String.fetchAll(db, sql: "SELECT payload_json FROM calendar_days ORDER BY date")
                .compactMap { try? JSONValue.parse($0) }
        }
    }

    public func me() throws -> MeInfo? {
        guard let json = try meta("me_json") else { return nil }
        return try? KadaiJSON.decoder.decode(MeInfo.self, from: Data(json.utf8))
    }

    public func courses() throws -> [CourseInfo] {
        try writer.read { db in
            try Row.fetchAll(db, sql: "SELECT * FROM courses ORDER BY id").map { row in
                let tt: String = row["timetable_json"]
                let slots = (try? KadaiJSON.decoder.decode([CourseTimetableSlot].self, from: Data(tt.utf8))) ?? []
                let selected: Int = row["selected"]
                let isCurrent: Int = row["is_current"]
                let isPast: Int = row["is_past"]
                return CourseInfo(
                    id: row["id"], name: row["name"], selected: selected != 0, termLabel: row["term_label"],
                    isCurrent: isCurrent != 0, isPast: isPast != 0, timetable: slots,
                    syllabusYear: row["syllabus_year"], syllabusCode: row["syllabus_code"]
                )
            }
        }
    }

    // MARK: - オフライン操作キュー

    /// 画面の表示を即座に変え（Optimistic UI）、サーバーへ送る操作を溜める。
    @discardableResult
    public func enqueue(_ action: MutationAction, assignmentId: String, at now: Date) throws -> Int64 {
        try writer.write { db in
            try Self.applyOptimistic(db, action, assignmentId)
            try db.execute(
                sql: "INSERT INTO pending_mutations (assignment_id, action, created_at) VALUES (?, ?, ?)",
                arguments: [assignmentId, action.rawValue, KadaiDate.format(now)]
            )
            return db.lastInsertedRowID
        }
    }

    static func applyOptimistic(_ db: Database, _ action: MutationAction, _ assignmentId: String) throws {
        switch action {
        case .done:
            try db.execute(sql: "UPDATE assignments SET status = 'done', done_source = 'manual' WHERE id = ?", arguments: [assignmentId])
        case .undone, .unmute:
            try db.execute(sql: "UPDATE assignments SET status = 'pending', done_source = NULL WHERE id = ?", arguments: [assignmentId])
        case .mute:
            try db.execute(sql: "UPDATE assignments SET status = 'muted' WHERE id = ?", arguments: [assignmentId])
        }
    }

    public func pendingMutations() throws -> [PendingMutation] {
        try writer.read { db in
            try Row.fetchAll(db, sql: "SELECT * FROM pending_mutations ORDER BY id").compactMap { row in
                let actionStr: String = row["action"]
                let createdStr: String = row["created_at"]
                guard let action = MutationAction(rawValue: actionStr) else { return nil }
                return PendingMutation(
                    id: row["id"], assignmentId: row["assignment_id"], action: action,
                    createdAt: KadaiDate.parse(createdStr) ?? Date(timeIntervalSince1970: 0)
                )
            }
        }
    }

    public func deleteMutation(id: Int64) throws {
        try writer.write { db in
            try db.execute(sql: "DELETE FROM pending_mutations WHERE id = ?", arguments: [id])
        }
    }

    // MARK: - シラバス（FTS5 trigram）

    public func syllabusEtag() throws -> String? { try meta("syllabus_etag") }

    public func syllabusCount() throws -> Int {
        try writer.read { db in try Int.fetchOne(db, sql: "SELECT COUNT(*) FROM syllabus_courses") ?? 0 }
    }

    /// 一括バンドルで端末内のシラバスと全文検索インデックスを作り直す。
    public func replaceSyllabus(_ bundle: SyllabusBundle) throws {
        try writer.write { db in
            try db.execute(sql: "DELETE FROM syllabus_courses")
            try db.execute(sql: "DELETE FROM syllabus_fts")
            let encoder = KadaiJSON.encoder
            for it in bundle.items {
                let payload = String(decoding: try encoder.encode(it), as: UTF8.self)
                try db.execute(
                    sql: """
                    INSERT OR REPLACE INTO syllabus_courses (year, code, name, teachers, dept, grade, term_text,
                        slots_text, grading, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    arguments: [it.year, it.code, it.name, it.teachers, it.dept, it.grade, it.termText, it.slotsText, it.grading, payload]
                )
                let body = [it.name, it.nameEn, it.teachers, it.dept, it.termText, it.slotsText, it.purpose, it.goals, it.grading, it.notes]
                    .joined(separator: " ")
                try db.execute(
                    sql: """
                    INSERT INTO syllabus_fts (rowid, code, name, teachers, grading, search_body)
                    VALUES ((SELECT rowid FROM syllabus_courses WHERE year = ? AND code = ?), ?, ?, ?, ?, ?)
                    """,
                    arguments: [it.year, it.code, it.code, it.name, it.teachers, it.grading, body]
                )
            }
            try db.execute(
                sql: "INSERT INTO sync_meta (key, value) VALUES ('syllabus_etag', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                arguments: [bundle.etag]
            )
        }
    }

    /// 空白区切りの AND 検索。trigram は 3 文字未満の語ではヒットしないので、
    /// どれか 1 語でも 3 文字未満なら LIKE で探す（2,400 件なら十分速い）。
    public func searchSyllabus(_ query: String, limit: Int = 200) throws -> [SyllabusItem] {
        let tokens = query
            .precomposedStringWithCompatibilityMapping
            .split(whereSeparator: { $0.isWhitespace })
            .map(String.init)
        if tokens.isEmpty { return [] }
        let useFTS = tokens.allSatisfy { $0.unicodeScalars.count >= 3 }
        return try writer.read { db in
            let rows: [Row]
            if useFTS {
                let match = tokens.map { "\"" + $0.replacingOccurrences(of: "\"", with: "\"\"") + "\"" }.joined(separator: " ")
                rows = try Row.fetchAll(
                    db,
                    sql: """
                    SELECT c.payload_json FROM syllabus_fts f
                    JOIN syllabus_courses c ON c.rowid = f.rowid
                    WHERE syllabus_fts MATCH ?
                    ORDER BY c.year DESC, c.code LIMIT ?
                    """,
                    arguments: [match, limit]
                )
            } else {
                var clauses: [String] = []
                var args: [String] = []
                for t in tokens {
                    let escaped = t
                        .replacingOccurrences(of: "\\", with: "\\\\")
                        .replacingOccurrences(of: "%", with: "\\%")
                        .replacingOccurrences(of: "_", with: "\\_")
                    clauses.append("(name || ' ' || teachers || ' ' || code || ' ' || dept || ' ' || slots_text) LIKE ? ESCAPE '\\'")
                    args.append("%" + escaped + "%")
                }
                rows = try Row.fetchAll(
                    db,
                    sql: "SELECT payload_json FROM syllabus_courses WHERE \(clauses.joined(separator: " AND ")) ORDER BY year DESC, code LIMIT ?",
                    arguments: StatementArguments(args) + StatementArguments([limit])
                )
            }
            return rows.compactMap { row in
                let json: String = row["payload_json"]
                return try? KadaiJSON.decoder.decode(SyllabusItem.self, from: Data(json.utf8))
            }
        }
    }
}
