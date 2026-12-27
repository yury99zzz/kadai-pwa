import Foundation

/// 登録とコードでのログインの決まり（入力の上限と、失敗した時に画面に出す言葉）。
public enum LoginRules {
    /// backend/app/schemas.py の display_name の上限
    public static let displayNameMax = 32

    public static let serverBusy = "サーバーが混み合っています。少し待ってから、もう一度試してください"

    /// サーバーと同じく、文字の数はコードポイントで数える（絵文字は 2 文字以上になることがある）
    public static func isDisplayNameTooLong(_ name: String) -> Bool {
        name.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.count > displayNameMax
    }

    /// 失敗の言葉。「何が・次に何をするか」を出す
    public static func message(for error: Error, registering: Bool) -> String {
        if let e = error as? ServerMessage {
            if e.status >= 500 { return serverBusy }
            // 422 の理由はサーバーの仕組みの英語なので、出さない
            if e.status == 422 {
                return registering
                    ? "入力した内容を確かめてください。表示名は\(displayNameMax)文字までです"
                    : "入力した内容を確かめてください"
            }
            if e.status == 429 { return e.text }
            if registering, e.text.contains("期限") || e.text.contains("上限") {
                return "\(e.text)。運用者に新しい招待コードをもらってください"
            }
            if !registering, e.text.contains("期限") {
                return "\(e.text)。使えている端末か運用者に、新しいコードを出してもらってください"
            }
            return e.text
        }
        if let e = error as? KadaiAPIError {
            switch e {
            case .network: return "サーバーに接続できません。電波の状態を確認してください"
            case .http(429): return "試行が多すぎます。しばらくしてからやり直してください"
            case .http(let code) where code >= 500: return serverBusy
            case .http(let code): return "できませんでした（サーバー \(code)）"
            case .unauthorized: return "コードが正しくないか、期限が切れています"
            case .decoding: return "サーバーの応答を読めませんでした。アプリが古いかもしれません"
            }
        }
        return "ログインに失敗しました。もう一度試してください"
    }
}
