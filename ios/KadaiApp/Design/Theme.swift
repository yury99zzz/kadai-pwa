import SwiftUI
import KadaiCore
import UIKit

/// 現行 PWA（frontend/src/styles.css）の配色・余白・角丸を SwiftUI へ移したもの。Light / Dark は自動で切り替わる。
extension Color {
    init(light: UInt32, dark: UInt32) {
        self.init(UIColor { trait in
            let hex = trait.userInterfaceStyle == .dark ? dark : light
            return UIColor(
                red: CGFloat((hex >> 16) & 0xFF) / 255,
                green: CGFloat((hex >> 8) & 0xFF) / 255,
                blue: CGFloat(hex & 0xFF) / 255,
                alpha: 1
            )
        })
    }
}

enum Theme {
    static let bg = Color(light: 0xF6F7F9, dark: 0x14171A)
    static let card = Color(light: 0xFFFFFF, dark: 0x1D2125)
    static let line = Color(light: 0xE3E6EA, dark: 0x2C3238)
    static let accent = Color(light: 0x1558C7, dark: 0x5A9BFF)
    static let dangerRed = Color(light: 0xD93025, dark: 0xFF6B5E)
    static let warningAmber = Color(light: 0xB26A00, dark: 0xF0B429)

    static let cardRadius: CGFloat = 14
    static let controlRadius: CGFloat = 10
    static let tagRadius: CGFloat = 6

    /// 残り時間の色（24 時間以内＝赤、3 日以内＝黄）。
    static func color(for urgency: Urgency) -> Color {
        switch urgency {
        case .overdue, .soon: return dangerRed
        case .near: return warningAmber
        case .normal, .none: return .secondary
        }
    }
}

/// カード（影を付けず、細い枠線で区切る）。
struct CardModifier: ViewModifier {
    func body(content: Content) -> some View {
        content
            .padding(16)
            .background(Theme.card)
            .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                    .stroke(Theme.line, lineWidth: 1 / UIScreen.main.scale)
            )
    }
}

extension View {
    func card() -> some View { modifier(CardModifier()) }
}

/// 「時刻の柱」。日付・時刻・残り時間を固定幅の左端カラムに置いて、視線が縦に真っ直ぐ通るようにする。
struct WhenColumn: View {
    let due: Date?
    let now: Date

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if let due {
                let p = JSTFormat.dueParts(due)
                let urgency = Urgency.of(dueAt: due, now: now)
                Text("\(p.date)(\(p.weekday))")
                    .font(.caption.weight(.semibold))
                Text(p.time)
                    .font(.subheadline.weight(.bold))
                Text(JSTFormat.daysLeftText(due, now: now))
                    .font(.caption2)
                    .foregroundStyle(Theme.color(for: urgency))
            } else {
                Text("締切なし")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
        .monospacedDigit()
        .frame(width: 76, alignment: .leading)
    }
}
