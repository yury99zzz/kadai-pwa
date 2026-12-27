import Foundation

/// 失敗を画面に出す言葉にする。英語の文や内部の詳細は出さない。
public enum UserMessage {
    public static let network = "通信できませんでした。電波の良い所で、もう一度試してください"

    /// ログインし直しが要る失敗か（通信層ごとのエラーの型が違うので、ここで 1 つにまとめる）
    public static func isUnauthorized(_ error: Error) -> Bool {
        if let e = error as? KadaiAPIError { return e == .unauthorized }
        if let e = error as? SubmissionAPIError { return e == .unauthorized }
        return false
    }

    public static func text(for error: Error) -> String {
        if let e = error as? ServerMessage { return e.text }
        if let e = error as? KadaiAPIError {
            switch e {
            case .unauthorized: return "ログインし直してください"
            case .network: return network
            case .http(let code): return "できませんでした（サーバー \(code)）"
            case .decoding: return "読み込めませんでした。アプリの更新が必要かもしれません"
            }
        }
        if error is URLError { return network }
        // このアプリで定めた失敗は、日本語の説明を持っている
        if let e = error as? LocalizedError, let text = e.errorDescription { return text }
        return "できませんでした。もう一度試してください"
    }

    // MARK: - 同期の案内（課題の一覧の上に出す）

    /// 同期が失敗した時の案内。認証切れはログイン画面へ戻るので、案内は出さない
    public static func syncFailure(_ error: KadaiAPIError) -> String? {
        switch error {
        case .unauthorized: return nil
        case .network: return "オフラインです（最後に取得した内容を表示しています）"
        case .decoding: return "同期に失敗しました（読み込み）。アプリの更新が必要かもしれません"
        case .http(let code): return "同期に失敗しました（サーバー \(code)）"
        }
    }

    public static func offlinePending(_ count: Int) -> String {
        "オフラインのため、\(count)件の操作はまだ送れていません"
    }

    public static func serverPending(_ count: Int) -> String {
        "サーバーの不調で、\(count)件の操作はまだ送れていません。あとで自動的に送ります"
    }
}
