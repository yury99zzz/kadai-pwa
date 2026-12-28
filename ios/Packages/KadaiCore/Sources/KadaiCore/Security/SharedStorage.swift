import Foundation
#if canImport(Security)
import Security
#endif

/// Main App・WidgetKit Extension・Share Extension 間で認証トークンや軽量スナップショットを共有するストレージ。
///
/// 購入署名（Wildcard プロファイルを含む）ではカスタム App Group が拒否される場合があるため、
/// 実行時に署名証明書の 10 桁 Team ID プレフィックスを動的解決する Shared Keychain (`<TeamID>.kadai.shared`) を主軸とし、
/// App Group コンテナが書き込み可能な署名環境では自動的に併用する。
public final class SharedStorage: @unchecked Sendable {
    public static let shared = SharedStorage()

    public enum Keys {
        public static let sessionToken = "session_token"
        public static let serverBaseURL = "server_base_url"
        public static let studentNumberV2 = "student_number_v2"
    }

    private let useKeychain: Bool
    private let service: String
    public let resolvedTeamPrefix: String?
    public let resolvedAccessGroup: String?
    public let appGroupContainerURL: URL?
    private let lock = NSLock()
    private var memoryFallback: [String: Data] = [:]

    public init(service: String = "jp.ac.nu.cit.kadai.shared", useKeychain: Bool = true) {
        self.service = service
        self.useKeychain = useKeychain
        if useKeychain {
            let prefix = Self.detectTeamPrefix()
            self.resolvedTeamPrefix = prefix
            self.resolvedAccessGroup = prefix.map { "\($0)kadai.shared" }
        } else {
            self.resolvedTeamPrefix = nil
            self.resolvedAccessGroup = nil
        }

        let mainBundle = Self.mainAppBundleIdentifier()
        let candidateGroup = "group.\(mainBundle)"
        if useKeychain,
           let url = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: candidateGroup),
           Self.verifyWritable(url: url) {
            self.appGroupContainerURL = url
        } else {
            self.appGroupContainerURL = nil
        }
    }

    /// Extension (.appex) から呼ばれた場合でも親アプリの Bundle Identifier を返す。
    public static func mainAppBundleIdentifier(
        bundleID: String? = Bundle.main.bundleIdentifier,
        bundlePathExtension: String = Bundle.main.bundleURL.pathExtension
    ) -> String {
        let id = bundleID ?? "com.yury99zzz.kadai"
        if bundlePathExtension == "appex", let lastDot = id.lastIndex(of: ".") {
            return String(id[..<lastDot])
        }
        return id
    }

    /// Zlib 圧縮フォーマット（先頭 1 バイト: 0x01 = Zlib 圧縮, 0x00 = 非圧縮 JSON）
    public static func compress(_ raw: Data) -> Data {
        #if os(iOS) || os(macOS)
        if !raw.isEmpty, let compressed = try? (raw as NSData).compressed(using: .zlib) as Data {
            var out = Data([0x01])
            out.append(compressed)
            return out
        }
        #endif
        var out = Data([0x00])
        out.append(raw)
        return out
    }

    public static func decompress(_ payload: Data) throws -> Data {
        guard let header = payload.first else {
            return Data()
        }
        let body = payload.dropFirst()
        if header == 0x00 {
            return Data(body)
        }
        #if os(iOS) || os(macOS)
        if header == 0x01 {
            return try (Data(body) as NSData).decompressed(using: .zlib) as Data
        }
        #endif
        throw CocoaError(.coderReadCorrupt)
    }

    public func setCompressedCodable<T: Encodable>(_ value: T, forKey key: String) throws {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        let raw = try encoder.encode(value)
        let packed = Self.compress(raw)
        try setData(packed, forKey: key)
    }

    public func getCompressedCodable<T: Decodable>(_ type: T.Type, forKey key: String) -> T? {
        guard let packed = getData(forKey: key),
              let raw = try? Self.decompress(packed) else {
            return nil
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try? decoder.decode(T.self, from: raw)
    }

    public func setString(_ value: String, forKey key: String) throws {
        try setData(Data(value.utf8), forKey: key)
    }

    public func getString(forKey key: String) -> String? {
        guard let data = getData(forKey: key) else { return nil }
        return String(data: data, encoding: .utf8)
    }

    public func setData(_ data: Data, forKey key: String) throws {
        #if canImport(Security)
        if useKeychain {
            var baseQuery: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: service,
                kSecAttrAccount as String: key
            ]
            if let group = resolvedAccessGroup {
                baseQuery[kSecAttrAccessGroup as String] = group
            }
            SecItemDelete(baseQuery as CFDictionary)

            var addQuery = baseQuery
            addQuery[kSecValueData as String] = data
            addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
            var status = SecItemAdd(addQuery as CFDictionary, nil)

            // -34018 (errSecMissingEntitlement) またはテスト実行環境で Keychain が拒否された場合のフォールバック
            if status == -34018 && resolvedAccessGroup != nil {
                baseQuery.removeValue(forKey: kSecAttrAccessGroup as String)
                SecItemDelete(baseQuery as CFDictionary)
                var fallback = baseQuery
                fallback[kSecValueData as String] = data
                fallback[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
                status = SecItemAdd(fallback as CFDictionary, nil)
            }
            if status == errSecSuccess {
                return
            }
        }
        #endif
        lock.lock()
        memoryFallback[key] = data
        lock.unlock()
    }

    public func getData(forKey key: String) -> Data? {
        #if canImport(Security)
        if useKeychain {
            var query: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: service,
                kSecAttrAccount as String: key,
                kSecReturnData as String: true,
                kSecMatchLimit as String: kSecMatchLimitOne
            ]
            if let group = resolvedAccessGroup {
                query[kSecAttrAccessGroup as String] = group
            }
            var item: CFTypeRef?
            let status = SecItemCopyMatching(query as CFDictionary, &item)
            if status == errSecSuccess, let data = item as? Data {
                return data
            }
            if status == -34018 && resolvedAccessGroup != nil {
                query.removeValue(forKey: kSecAttrAccessGroup as String)
                if SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
                   let data = item as? Data {
                    return data
                }
            }
        }
        #endif
        lock.lock()
        defer { lock.unlock() }
        return memoryFallback[key]
    }

    public func removeValue(forKey key: String) {
        #if canImport(Security)
        if useKeychain {
            var query: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: service,
                kSecAttrAccount as String: key
            ]
            if let group = resolvedAccessGroup {
                query[kSecAttrAccessGroup as String] = group
            }
            SecItemDelete(query as CFDictionary)
            query.removeValue(forKey: kSecAttrAccessGroup as String)
            SecItemDelete(query as CFDictionary)
        }
        #endif
        lock.lock()
        memoryFallback.removeValue(forKey: key)
        lock.unlock()
    }

    private static func detectTeamPrefix() -> String? {
        #if canImport(Security)
        let probeAccount = "__team_id_probe__"
        let baseQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.yury99zzz.kadai.probe",
            kSecAttrAccount as String: probeAccount
        ]
        var matchQuery = baseQuery
        matchQuery[kSecReturnAttributes as String] = true
        matchQuery[kSecMatchLimit as String] = kSecMatchLimitOne

        var result: CFTypeRef?
        var status = SecItemCopyMatching(matchQuery as CFDictionary, &result)
        if status == errSecItemNotFound {
            var addQuery = baseQuery
            addQuery[kSecValueData as String] = Data([0x01])
            addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
            addQuery[kSecReturnAttributes as String] = true
            status = SecItemAdd(addQuery as CFDictionary, &result)
        }
        guard status == errSecSuccess,
              let attrs = result as? [String: Any],
              let group = attrs[kSecAttrAccessGroup as String] as? String,
              let dotIndex = group.firstIndex(of: ".") else {
            return nil
        }
        return String(group[...dotIndex])
        #else
        return nil
        #endif
    }

    private static func verifyWritable(url: URL) -> Bool {
        let probe = url.appendingPathComponent(".kadai_probe")
        do {
            try Data([0x01]).write(to: probe, options: .atomic)
            try? FileManager.default.removeItem(at: probe)
            return true
        } catch {
            return false
        }
    }
}
