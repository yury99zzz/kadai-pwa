import Foundation

/// 通信開始からの経過秒数を単調時計で判定する。
public struct CanvasRefreshGate: Sendable {
    private var next: TimeInterval?
    private var pending = false

    public init() {}

    public mutating func requestFollowUp() { pending = true }

    public mutating func takeFollowUp(at now: TimeInterval) -> TimeInterval? {
        guard pending else { return nil }
        pending = false
        return max(0, (next ?? now) - now)
    }

    public mutating func reserve(at now: TimeInterval) -> TimeInterval {
        if let next, now < next { return next - now }
        next = now + 60
        return 0
    }
}
