#if DEBUG
import SwiftUI

/// 案 D「指先」。画面をまたぐ状態と、指で押した時・自動再生の両方が通る操作。
@Observable
final class PDModel {
    struct Undo: Equatable {
        let serial: Int
        let id: String
        let previous: ProtoStatus
        let message: String
    }

    /// 0 = 課題、1 = カレンダー。指に付いて途中の値もとる
    var page: CGFloat = 0
    var filter: ProtoFilter = .pending

    /// 詳細を出している課題
    var openID: String?
    /// 詳細が全画面まで広がっているか
    var expanded = false
    /// 開いた元（"list" か "cal"）
    var origin = "list"
    /// 開閉のたびに増やす。閉じ終わりの片付けが、開き直した画面を消さないため
    var openSerial = 0
    /// 詳細を下へ引いている量
    var pull: CGFloat = 0

    var undo: Undo?
    var undoSerial = 0
    /// 完了の演出の回数
    var burst = 0
    /// しきい値を越えた回数（触覚）
    var armTick = 0

    /// カレンダーで選んでいる日（今日からの日数）
    var day = 0
    /// 0 = 週、1 = 月
    var monthExpand: CGFloat = 0

    /// 自動再生で「払う」課題
    var autoSwipe: String?
    var scrollTick = 0
    var scrollToBottom = false

    var onCalendar: Bool { page > 0.5 }

    func apply(_ status: ProtoStatus, to id: String, store: ProtoStore) {
        guard let task = store.task(id), task.status != status else { return }
        let previous = task.status
        withAnimation(.spring(duration: 0.42, bounce: 0.2)) {
            store.setStatus(status, for: id)
            undoSerial += 1
            undo = Undo(serial: undoSerial, id: id, previous: previous, message: PDModel.message(status))
        }
        if status == .done { burst += 1 }
    }

    func revert(store: ProtoStore) {
        guard let last = undo else { return }
        withAnimation(.spring(duration: 0.45, bounce: 0.28)) {
            store.setStatus(last.previous, for: last.id)
            undo = nil
        }
    }

    func setFilter(_ value: ProtoFilter) {
        guard value != filter else { return }
        withAnimation(.spring(duration: 0.38, bounce: 0.22)) { filter = value }
    }

    func goPage(_ target: CGFloat, velocity: CGFloat = 0) {
        let distance = target - page
        let v = pdRelativeVelocity(velocity, distance: distance)
        withAnimation(.interpolatingSpring(duration: 0.45, bounce: 0.14, initialVelocity: v)) {
            page = target
        }
    }

    func selectDay(_ value: Int) {
        withAnimation(.spring(duration: 0.42, bounce: 0.16)) { day = value }
    }

    func setMonth(_ target: CGFloat, velocity: CGFloat = 0) {
        let v = pdRelativeVelocity(velocity, distance: target - monthExpand)
        withAnimation(.interpolatingSpring(duration: 0.45, bounce: 0.18, initialVelocity: v)) {
            monthExpand = target
        }
    }

    private static func message(_ status: ProtoStatus) -> String {
        switch status {
        case .done: return "提出済みにしました"
        case .muted: return "ミュートしました"
        case .pending: return "未提出に戻しました"
        }
    }
}

/// interpolatingSpring の初速は「残りの距離に対する割合」
func pdRelativeVelocity(_ velocity: CGFloat, distance: CGFloat) -> Double {
    if abs(distance) < 0.001 { return 0 }
    let v = Double(velocity / distance)
    return min(30, max(-30, v))
}

/// 端から先は、引くほど重くなる
func pdRubber(_ value: CGFloat, limit: CGFloat) -> CGFloat {
    let x = abs(value)
    let y = (1 - 1 / (x * 0.55 / limit + 1)) * limit
    return value < 0 ? -y : y
}
#endif
