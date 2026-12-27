import XCTest
@testable import KadaiCore

final class QuizDetailCacheTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    private struct Scenario: Decodable {
        let state: String
        let cache: String
        let unlockAt: Date?
        let info: QuizInfo
        let submission: MySubmission?
    }

    func testCanvasScenarios() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "quiz-states", withExtension: "json", subdirectory: "Fixtures"))
        let rows = try KadaiJSON.decoder.decode([Scenario].self, from: Data(contentsOf: url))
        XCTAssertEqual(rows.count, 26)
        for row in rows {
            let label = "\(row.info.kind) \(row.state)"
            var a = LocalAssignment(id: "1", quizKind: row.info.kind, title: "仮", unlockAt: row.unlockAt)
            a.quizVersion = 0
            XCTAssertEqual(QuizDetailCache.unpublished(a, now: now), row.state == "future", label)
            var entry: SavedQuizDetail?
            var infoCalls = 0
            var submissionCalls = 0
            func fetchInfo() -> QuizInfo { infoCalls += 1; return row.info }
            func fetchSubmission() -> MySubmission? { submissionCalls += 1; return row.submission }
            func open() {
                let saved = entry?.cached(for: a, now: now)
                let info = saved?.info ?? fetchInfo()
                let sub: MySubmission? = saved?.submission ?? fetchSubmission()
                let result = QuizDetailCache.result(info: info, fetchedAt: now, submission: sub, now: now, unlockAt: a.unlockAt)
                entry = result.map { SavedQuizDetail($0, for: a) }
            }
            open()
            let expected: QuizDetailCache?
            switch row.cache {
            case "beforeUnlock":
                expected = .beforeUnlock(info: row.info, submission: try XCTUnwrap(row.submission),
                                         unlockAt: try XCTUnwrap(row.unlockAt))
            case "locked": expected = .locked(info: row.info, fetchedAt: now)
            case "finalScore": expected = .finalScore(info: row.info, submission: try XCTUnwrap(row.submission))
            default: expected = nil
            }
            XCTAssertEqual(entry?.value, expected, label)
            open()
            let counts = [row.cache == "none" ? 2 : 1, ["none", "locked"].contains(row.cache) ? 2 : 1]
            XCTAssertEqual([infoCalls, submissionCalls], counts, label)
            a.quizVersion = 1
            XCTAssertNil(entry?.cached(for: a, now: now), label)
            open()
            XCTAssertEqual([infoCalls, submissionCalls], counts.map { $0 + 1 }, label)
        }
    }

    func testPublicationAppliesOnlyToQuizzes() {
        var a = LocalAssignment(id: "1", title: "課題", unlockAt: now.addingTimeInterval(1))
        XCTAssertFalse(QuizDetailCache.unpublished(a, now: now))
        a.quizKind = "new"
        XCTAssertTrue(QuizDetailCache.unpublished(a, now: now))
        a.quizKind = nil
        a.type = "quiz"
        XCTAssertTrue(QuizDetailCache.unpublished(a, now: now))
        a.unlockAt = now
        XCTAssertFalse(QuizDetailCache.unpublished(a, now: now))
    }

    func testSyncWithAndWithoutCanvasTimestamp() throws {
        let db = try LocalDatabase.inMemory()
        let legacy = try KadaiJSON.encoder.encode(sample("1"))
        var item = try KadaiJSON.decoder.decode(AssignmentItem.self, from: legacy)
        XCTAssertNil(item.canvasUpdatedAt)
        var json = try XCTUnwrap(JSONSerialization.jsonObject(with: legacy) as? [String: Any])
        json["quiz_version"] = 4
        json["canvas_updated_at"] = "2026-12-01T01:02:03.125Z"
        item = try KadaiJSON.decoder.decode(AssignmentItem.self, from: JSONSerialization.data(withJSONObject: json))
        try db.apply(sync: makeSync([item]))
        var assignment = try XCTUnwrap(db.assignments().first)
        XCTAssertEqual(assignment.quizVersion, 4)
        let revision = QuizRevision(assignment)
        assignment.quizVersion = 5
        XCTAssertNotEqual(revision, QuizRevision(assignment))
        XCTAssertEqual(try db.assignments().first?.canvasUpdatedAt, KadaiDate.parse("2026-12-01T01:02:03.125Z"))
        try db.apply(sync: makeSync([sample("1")]))
        XCTAssertNil(try db.assignments().first?.canvasUpdatedAt)
        XCTAssertNil(try db.assignments().first?.quizVersion)
    }

    func testBeforeUnlockAndRevisionChanges() throws {
        let unlock = now.addingTimeInterval(7200)
        var a = LocalAssignment(id: "1", quizKind: "new", title: "課題", unlockAt: unlock)
        let info = QuizInfo(kind: "new", available: true, reason: "locked", attempts: .init(remaining: 0))
        let sub = MySubmission(available: true, submittedAt: now, attempt: 1,
                               files: [.init(name: "答案.pdf", size: 123)], grade: "A", score: 90, graded: true,
                               comments: [.init(author: "先生", comment: "確認済み", createdAt: now)])
        let value = try XCTUnwrap(QuizDetailCache.result(info: info, fetchedAt: now, submission: sub,
                                                        now: now, unlockAt: unlock))
        XCTAssertEqual(value, .beforeUnlock(info: info, submission: sub, unlockAt: unlock))
        XCTAssertTrue(value.reusable(now: unlock.addingTimeInterval(-1)))
        XCTAssertFalse(value.reusable(now: unlock))
        XCTAssertNil(QuizDetailCache.result(info: info, fetchedAt: now, submission: sub, now: unlock, unlockAt: unlock))
        XCTAssertNil(QuizDetailCache.result(info: info, fetchedAt: now, submission: nil, now: now, unlockAt: unlock))
        for state in [value, .locked(info: info, fetchedAt: now), .finalScore(info: info, submission: sub)] {
            if state != value { a.unlockAt = nil }
            let data = try JSONEncoder().encode(SavedQuizDetail(state, for: a))
            let saved = try JSONDecoder().decode(SavedQuizDetail.self, from: data)
            var changed = a
            changed.updatedAt = now
            XCTAssertEqual(saved.cached(for: changed, now: now), state)
            let changes: [(inout LocalAssignment) -> Void] = [
                { $0.title += "2" }, { $0.descriptionHtml = "説明" }, { $0.dueAt = self.now },
                { $0.unlockAt = self.now }, { $0.canvasUpdatedAt = self.now }
            ]
            for change in changes {
                changed = a
                change(&changed)
                XCTAssertNil(saved.cached(for: changed, now: now))
            }
        }
    }

    func testLockExpiresAtOneHourOrEarlierUnlock() throws {
        var info = QuizInfo(kind: "new", available: false, reason: "locked")
        let saved = try XCTUnwrap(QuizDetailCache.result(info: info, fetchedAt: now, submission: nil, now: now))
        XCTAssertTrue(saved.reusable(now: now.addingTimeInterval(3599)))
        XCTAssertFalse(saved.reusable(now: now.addingTimeInterval(3600)))
        info.unlockAt = now.addingTimeInterval(60)
        let lock = QuizDetailCache.locked(info: info, fetchedAt: now)
        XCTAssertTrue(lock.reusable(now: now.addingTimeInterval(59)))
        XCTAssertFalse(lock.reusable(now: now.addingTimeInterval(60)))
        info.unlockAt = now.addingTimeInterval(-60)
        XCTAssertTrue(QuizDetailCache.locked(info: info, fetchedAt: now).reusable(now: now))
    }

    func testRegradedScoreReplacesStoredResult() throws {
        let db = try LocalDatabase.inMemory()
        let a = LocalAssignment(id: "1", quizKind: "classic", title: "課題")
        let info = QuizInfo(kind: "classic", available: true, attempts: .init(remaining: 0))
        var sub = MySubmission(available: true, files: [], score: 10, graded: true, comments: [])
        func refresh() throws {
            let value = QuizDetailCache.result(info: info, fetchedAt: now, submission: sub, now: now)
            try db.saveQuizDetail(value, for: a)
        }
        try refresh()
        sub.score = 20
        try refresh()
        let raw = try XCTUnwrap(db.meta("quiz_detail:1"))
        let saved = try JSONDecoder().decode(SavedQuizDetail.self, from: Data(raw.utf8))
        XCTAssertEqual(saved.cached(for: a, now: now)?.submission, sub)
        sub.graded = false
        try refresh()
        XCTAssertNil(try db.meta("quiz_detail:1"))
    }

    func testFinalScoreRequiresGradingAndNoMoreAttempts() throws {
        let json = #"{"available":true,"score":0,"files":[],"comments":[]}"#
        var sub = try KadaiJSON.decoder.decode(MySubmission.self, from: Data(json.utf8))
        var info = QuizInfo(kind: "classic", available: true, attempts: .init(remaining: 0))
        func result() -> QuizDetailCache? {
            QuizDetailCache.result(info: info, fetchedAt: now, submission: sub, now: now)
        }
        XCTAssertNil(result()) // 旧サーバー
        sub.graded = false
        XCTAssertNil(result())
        sub.graded = true
        XCTAssertEqual(result(), .finalScore(info: info, submission: sub))
        info.attempts?.unlimited = true
        XCTAssertNil(result())
        info.attempts = .init(unlimited: false, remaining: 1)
        XCTAssertNil(result())
        info.reason = "locked"
        XCTAssertEqual(result(), .locked(info: info, fetchedAt: now))
        XCTAssertFalse(QuizDetailCache.finalScore(info: info, submission: sub).reusable(now: now))
        info.lockAt = now
        XCTAssertEqual(result(), .locked(info: info, fetchedAt: now))
        info.reason = nil
        info.lockAt = now.addingTimeInterval(-1)
        info.unlockAt = now.addingTimeInterval(-600)
        let saved = try XCTUnwrap(result())
        XCTAssertEqual(saved, .finalScore(info: info, submission: sub))
        XCTAssertTrue(saved.reusable(now: now.addingTimeInterval(86400)))
        let data = try KadaiJSON.encoder.encode(saved)
        XCTAssertEqual(try KadaiJSON.decoder.decode(QuizDetailCache.self, from: data), saved)
        sub.available = false
        XCTAssertNil(result())
        sub.available = true
        sub.score = nil
        XCTAssertNil(result())
    }
}
