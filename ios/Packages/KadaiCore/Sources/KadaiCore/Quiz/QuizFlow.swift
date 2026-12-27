import Foundation

/// 小テストの、取り消せない操作の前後の判断（画面に依存しない分）。
public enum QuizFlow {
    /// 開き直した時に、どの回答で始めるか
    public struct Resume: Equatable, Sendable {
        public var values: [Int: JSONValue]
        /// Canvas の保存済み回答と端末の下書きが違うので、本人に選んでもらう
        public var hasConflict: Bool
    }

    public static func resume(canvas: [Int: JSONValue], draft: [Int: JSONValue]) -> Resume {
        let clashes = draft.contains { position, value in
            canvas[position].map { QuizIdentity.canonical($0) != QuizIdentity.canonical(value) } ?? false
        }
        return Resume(values: clashes ? canvas : withDraft(canvas: canvas, draft: draft), hasConflict: clashes)
    }

    /// 端末の下書きを使う時の回答（下書きに無い問題は Canvas の分）
    public static func withDraft(canvas: [Int: JSONValue], draft: [Int: JSONValue]) -> [Int: JSONValue] {
        canvas.merging(draft) { _, mine in mine }
    }

    /// Canvas の回答を使うと消える、下書きの回答の数
    public static func discardedDraftCount(canvas: [Int: JSONValue], draft: [Int: JSONValue]) -> Int {
        draft.filter { position, value in
            canvas[position].map { QuizIdentity.canonical($0) != QuizIdentity.canonical(value) } ?? true
        }.count
    }

    /// 提出の直前に取り直した問題が、画面で解いたものと同じか（取得漏れ・重複・差し替えが無い）
    public static func matchesForSubmit(
        screen: [QuizQuestion], current: [QuizQuestion], expected: Int?, values: [Int: JSONValue]
    ) -> Bool {
        QuizIdentity.isComplete(current, expected: expected)
            && QuizIdentity.fingerprint(screen, values) == QuizIdentity.fingerprint(current, values)
    }
}
