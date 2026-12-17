import Foundation

public struct IosAuth: Codable, Sendable, Equatable {
    public var sessionToken: String
    public var me: MeInfo
}

public struct IosDeviceInfo: Codable, Sendable, Equatable {
    public var registered: Bool
    public var deviceName: String
    public var notifMode: NotifMode
    public var barkEnabled: Bool
    public var hasBarkKeys: Bool
    public var muteWebPush: Bool
    public var barkServerUrl: String
    public var appVersion: String?
}

/// PUT /api/ios/devices/me の本文。入れた項目だけがサーバーに送られる（nil の項目は送らない）。
public struct DeviceUpdate: Encodable, Sendable, Equatable {
    public var deviceName: String?
    public var notifMode: NotifMode?
    public var muteWebPush: Bool?
    public var barkDeviceKey: String?
    public var barkCipherKey: String?
    public var barkEnabled: Bool?
    public var appVersion: String?
    /// 端末が予約したローカル通知が、サーバーの未提出状態（pending_state_hash）のどの時点までを覆っているか。
    /// hybrid の時、サーバーはこの 2 つが現在の状態と合っていれば、締切前の通知（24h/3h/1h）の送信を止めて二重通知を避ける。
    public var localStateHash: String?
    /// ISO 8601（UTC）。この時刻までに締切が来る課題の通知は端末が受け持つ。
    public var localHorizonAt: String?

    public init(
        deviceName: String? = nil, notifMode: NotifMode? = nil, muteWebPush: Bool? = nil,
        barkDeviceKey: String? = nil, barkCipherKey: String? = nil, barkEnabled: Bool? = nil, appVersion: String? = nil,
        localStateHash: String? = nil, localHorizonAt: String? = nil
    ) {
        self.localStateHash = localStateHash
        self.localHorizonAt = localHorizonAt
        self.deviceName = deviceName
        self.notifMode = notifMode
        self.muteWebPush = muteWebPush
        self.barkDeviceKey = barkDeviceKey
        self.barkCipherKey = barkCipherKey
        self.barkEnabled = barkEnabled
        self.appVersion = appVersion
    }

    enum CodingKeys: String, CodingKey {
        case deviceName = "device_name"
        case notifMode = "notif_mode"
        case muteWebPush = "mute_web_push"
        case barkDeviceKey = "bark_device_key"
        case barkCipherKey = "bark_cipher_key"
        case barkEnabled = "bark_enabled"
        case appVersion = "app_version"
        case localStateHash = "local_state_hash"
        case localHorizonAt = "local_horizon_at"
    }
}

public struct SubmittedFile: Codable, Sendable, Equatable {
    public var name: String
    public var size: Int?
}

public struct SubmissionComment: Codable, Sendable, Equatable {
    public var author: String
    public var comment: String
    public var createdAt: Date?
}

/// Canvas での自分の提出（本人の分だけ）。見られない時は available が false。
public struct MySubmission: Codable, Sendable, Equatable {
    public var available: Bool
    public var submittedAt: Date?
    public var attempt: Int?
    public var files: [SubmittedFile]
    public var grade: String?
    public var score: Double?
    public var comments: [SubmissionComment]
}

struct CanvasOpenResponse: Codable { var url: String }
struct CanvasRefreshResponse: Codable { var refreshed: Bool }
