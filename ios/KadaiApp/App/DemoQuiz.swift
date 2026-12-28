import Foundation
import KadaiCore

/// 二種類の受験で共通の架空の設問と端末内の提出処理を使う。
extension DemoServer {
    static func resetQuiz() { quizStates = [:] }
    nonisolated(unsafe) private static var quizStates: [String: String] = [:]

    static func simulateAutoSubmit() {
        let id = "assignment:14"
        guard quizStates[id] == nil else { return }
        quizStates[id] = "done"
        statuses[id] = "done"
    }

    static func quizRespond(method: String, path: String) -> Any? {
        let question = "標高の基準となる面はどれですか。"
        if path.hasSuffix("/quiz-responses") {
            let answers: [[String: Any]] = [
                ["text": "ジオイド", "count": 1, "percent": 50, "correct": true],
                ["text": "地表面", "count": 1, "percent": 50, "correct": false],
            ]
            return ["respondents": 2, "questions": [
                ["body": question, "label": "", "long_count": 0, "answers": answers] as [String: Any]
            ]] as [String: Any]
        }
        if path.hasSuffix("/quiz-responses/detail") {
            let members: [[String: Any]] = [true, false].map { right in
                let answer: [String: Any] = ["body": question, "label": "", "values": [right ? "ジオイド" : "地表面"], "correct": right]
                return ["name": right ? "見本 花子" : "例 次郎", "score": right ? 10 : 8,
                        "points_possible": 10, "submitted_at": iso(days: -1, 10, 0), "answers": [answer]]
            }
            return ["members": members]
        }
        let id = String(path.split(separator: "/").dropLast().last ?? "")
        let quizState = quizStates[id] ?? "none"
        let sample = id == "assignment:14"
        let final = id == "assignment:13" || (sample && quizState == "done")
        let locked = id == "assignment:10" || id == "assignment:11"
        if path.hasSuffix("/my-submission"), locked || final || sample || id == "assignment:12" || id == "assignment:2" {
            var sub: [String: Any] = ["available": true, "graded": final, "files": [Any](), "comments": [Any]()]
            if final || quizState == "done" {
                sub["graded"] = true
                sub["submitted_at"] = iso(days: -1, 12, 0)
                sub["attempt"] = 1
                sub["score"] = 8
                sub["grade"] = "8"
            }
            return sub
        }
        if path.hasSuffix("/quiz-info") {
            if locked { return ["kind": "new", "available": false, "reason": "locked", "in_app": false] as [String: Any] }
            if final {
                return ["kind": "new", "available": true, "in_app": false, "points_possible": 10,
                        "attempts": ["unlimited": false, "max": 1, "completed": 1, "remaining": 0] as [String: Any]] as [String: Any]
            }
            return [
                "kind": sample ? "new" : "classic", "available": true, "in_app": true, "question_count": 5, "points_possible": 10,
                "attempts": ["unlimited": false, "max": 2, "completed": quizState == "done" ? 1 : 0,
                             "remaining": quizState == "done" ? 1 : 2] as [String: Any],
                "time_limit_seconds": NSNull(), "one_at_a_time": false,
            ] as [String: Any]
        }
        if path.hasSuffix("/classic-session") { return quizState == "none" ? empty : session(done: quizState == "done") }
        if path.hasSuffix("/classic-start") {
            quizStates[id] = "taking"
            return session(done: false)
        }
        if path.hasSuffix("/classic-submit") {
            quizStates[id] = "done"
            statuses[id] = "done"
            return session(done: true)
        }
        return nil
    }

    private static var empty: [String: Any] {
        ["submission": NSNull(), "items": [Any](), "responses": [String: Any](), "fingerprint": ""]
    }

    private static func session(done: Bool) -> [String: Any] {
        return [
            "submission": ["id": 1, "attempt": 1, "workflow_state": done ? "complete" : "untaken"] as [String: Any],
            "items": done ? [Any]() : [
                question(0, "multiple_choice_question", "choice",
                         "<p>測量で、標高の基準となる面はどれですか。</p>",
                         ["choices": [choice("11", "ジオイド"), choice("12", "地表面"), choice("13", "準拠楕円体")]]),
                question(1, "multiple_answers_question", "multi-answer",
                         "<p>水準測量の<strong>誤差</strong>を小さくする方法を、すべて選んでください。</p>",
                         ["choices": [choice("21", "視準距離を等しくする"), choice("22", "標尺を前後に傾ける"), choice("23", "往復して測る")]]),
                question(2, "numerical_question", "numeric",
                         "<p>後視 1.524 m、前視 0.982 m の時、高低差は何 m ですか。面積は m<sup>2</sup> ではありません。</p>", [:]),
                question(3, "multiple_dropdowns_question", "rich-fill-blank",
                         "<p>トラバース測量では、<span id=\"blank_a\"></span>と<span id=\"blank_b\"></span>を測ります。</p>",
                         ["blanks": [
                            ["id": "a", "answer_type": "dropdown", "choices": [choice("31", "角"), choice("32", "温度")]],
                            ["id": "b", "answer_type": "dropdown", "choices": [choice("41", "距離"), choice("42", "質量")]],
                         ]]),
                question(4, "essay_question", "essay", "<p>閉合誤差とは何か、簡単に説明してください。</p>", [:]),
            ],
            "responses": [String: Any](), "fingerprint": "demo",
        ]
    }

    private static func choice(_ id: String, _ body: String) -> [String: Any] { ["id": id, "item_body": body] }

    private static func question(_ position: Int, _ classic: String, _ slug: String, _ body: String, _ data: [String: Any]) -> [String: Any] {
        [
            "position": position, "question_number": position + 1, "points_possible": 2,
            "item": [
                "id": "\(101 + position)", "item_body": body, "interaction_type": ["slug": slug], "interaction_data": data,
                "properties": ["classic_type": classic],
            ] as [String: Any],
        ]
    }
}
