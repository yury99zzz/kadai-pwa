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
    /// サーバーから APNs で通知を送れる状態か（古いサーバーは返さない）
    public var apnsActive: Bool?
    public var appVersion: String?
    /// サーバーがこの端末へ最後に通知を送れた日時
    public var lastPushAt: Date?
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
    /// APNs の端末トークン（16進）。空文字はサーバーの登録を消す。
    public var apnsToken: String?

    public init(
        deviceName: String? = nil, notifMode: NotifMode? = nil, muteWebPush: Bool? = nil,
        barkDeviceKey: String? = nil, barkCipherKey: String? = nil, barkEnabled: Bool? = nil, appVersion: String? = nil,
        localStateHash: String? = nil, localHorizonAt: String? = nil, apnsToken: String? = nil
    ) {
        self.apnsToken = apnsToken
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
        case apnsToken = "apns_token"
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
    public var graded: Bool?
    public var comments: [SubmissionComment]
}

/// 応答が返らなかった提出が、Canvas に届いていたか
public enum SubmissionCheck: Sendable, Equatable {
    case arrived, notArrived, unreadable
}

extension MySubmission {
    /// `sizes` は今送ったファイルの大きさ。直前の別の提出を「届いた」と取り違えないために比べる
    public func check(sentAt: Date, sizes: [Int] = []) -> SubmissionCheck {
        guard available else { return .unreadable }
        // 端末とサーバーの時計のずれを 2 分まで見込む
        guard let at = submittedAt, at >= sentAt.addingTimeInterval(-120) else { return .notArrived }
        if !sizes.isEmpty {
            if files.count != sizes.count { return .notArrived }
            let remote = files.compactMap(\.size)
            if remote.count == files.count, remote.sorted() != sizes.sorted() { return .notArrived }
        }
        return .arrived
    }
}

struct CanvasOpenResponse: Codable { var url: String }
struct CanvasRefreshResponse: Codable { var refreshed: Bool }

/// `PATCH /api/me` で送る設定（backend の MePatch）。nil の項目は送らない。
public struct MePatch: Encodable, Sendable, Equatable {
    public var displayName: String?
    public var notify24h: Bool?
    public var notify3h: Bool?
    public var notify1h: Bool?
    public var notifyNew: Bool?
    public var notifyFeedback: Bool?
    public var notifyPatch: Bool?
    public var notifyCalendar: Bool?
    public var quietStart: Int?
    public var quietEnd: Int?
    public var quizShareAnswers: Bool?
    public var quizDataConsent: Bool?
    private let quizConsentVersion: Int?
    public var quizAutoSubmit: Bool?

    enum CodingKeys: String, CodingKey {
        case displayName = "display_name"
        case notify24h = "notify_24h"
        case notify3h = "notify_3h"
        case notify1h = "notify_1h"
        case notifyNew = "notify_new"
        case notifyFeedback = "notify_feedback"
        case notifyPatch = "notify_patch"
        case notifyCalendar = "notify_calendar"
        case quietStart = "quiet_start"
        case quietEnd = "quiet_end"
        case quizShareAnswers = "quiz_share_answers"
        case quizDataConsent = "quiz_data_consent"
        case quizConsentVersion = "quiz_consent_version"
        case quizAutoSubmit = "quiz_auto_submit"
    }

    public init(
        notify24h: Bool? = nil, notify3h: Bool? = nil, notify1h: Bool? = nil, notifyNew: Bool? = nil,
        notifyFeedback: Bool? = nil, notifyPatch: Bool? = nil, notifyCalendar: Bool? = nil,
        quietStart: Int? = nil, quietEnd: Int? = nil, displayName: String? = nil,
        quizShareAnswers: Bool? = nil, quizAutoSubmit: Bool? = nil, quizDataConsent: Bool? = nil
    ) {
        self.displayName = displayName
        self.notify24h = notify24h
        self.notify3h = notify3h
        self.notify1h = notify1h
        self.notifyNew = notifyNew
        self.notifyFeedback = notifyFeedback
        self.notifyPatch = notifyPatch
        self.notifyCalendar = notifyCalendar
        self.quietStart = quietStart
        self.quietEnd = quietEnd
        self.quizShareAnswers = quizShareAnswers
        self.quizDataConsent = quizDataConsent
        self.quizConsentVersion = quizDataConsent == nil ? nil : 1
        self.quizAutoSubmit = quizAutoSubmit
    }
}
