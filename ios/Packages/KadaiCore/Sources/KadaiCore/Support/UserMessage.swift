import Foundation

/// 失敗を画面に出す言葉にする。英語の文や内部の詳細は出さない。
public enum UserMessage {
    public static let network = "通信できませんでした。電波の良い所で、もう一度試してください"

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
}
