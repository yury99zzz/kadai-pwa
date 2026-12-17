import Foundation

/// Bark（通知アプリ）との連携。端末内で暗号鍵を作り、Bark が表示する URL からデバイスキーを取り出す。
/// 検証規則は backend/app/bark_push.py と backend/app/api/ios.py に合わせる。
public enum BarkPairing {
    static let alphabet = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")

    /// AES-256 用の 32 文字の鍵（英数字）。
    public static func generateCipherKey() -> String {
        var rng = SystemRandomNumberGenerator()
        return generateCipherKey(using: &rng)
    }

    public static func generateCipherKey<G: RandomNumberGenerator>(using rng: inout G) -> String {
        String((0..<32).map { _ in alphabet.randomElement(using: &rng)! })
    }

    /// 印字可能な ASCII（0x21〜0x7E）32 文字か。backend の is_valid_bark_cipher_key と同じ。
    public static func isValidCipherKey(_ key: String) -> Bool {
        let bytes = Array(key.utf8)
        return bytes.count == 32 && bytes.allSatisfy { $0 >= 0x21 && $0 <= 0x7E }
    }

    /// デバイスキーとして送れるか（前後の空白を除き 8〜128 文字・「/」を含まない）。backend の検証と同じ。
    public static func isValidDeviceKey(_ key: String) -> Bool {
        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
        return k.count >= 8 && k.count <= 128 && !k.contains("/")
    }

    /// Bark に表示される URL（https://<DOMAIN>/bark/<device_key>/ など）かキーそのものから、デバイスキーを取り出す。
    public static func parseDeviceKey(from text: String) -> String? {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty { return nil }
        if !t.contains("/") { return isValidDeviceKey(t) ? t : nil }
        // URL として厳密に読むと日本語入りの URL で失敗することがあるので、文字列で分ける
        var rest = t
        var hadScheme = false
        if let r = rest.range(of: "://") {
            rest = String(rest[r.upperBound...])
            hadScheme = true
        }
        if let q = rest.firstIndex(where: { $0 == "?" || $0 == "#" }) { rest = String(rest[..<q]) }
        var parts = rest.split(separator: "/").map(String.init)
        if hadScheme, !parts.isEmpty { parts.removeFirst() }   // ホスト名
        let candidate: String?
        if let i = parts.firstIndex(of: "bark"), i + 1 < parts.count {
            candidate = parts[i + 1]
        } else if parts.count == 1 {
            candidate = parts[0]
        } else {
            candidate = nil
        }
        guard let c = candidate, isValidDeviceKey(c) else { return nil }
        return c
    }
}
