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

/// 「時刻の柱」。日付と時刻を固定幅の左端カラムに置いて、視線が縦に真っ直ぐ通るようにする。
/// 日ごとの一覧では見出しに日付があるので、`timeOnly` で時刻だけにする。
struct WhenColumn: View {
    let date: String?
    let time: String
    var urgency: Urgency = .normal
    var isBold = true

    // 文字を大きくしている人でも、時刻が途中で折れないようにする
    @ScaledMetric(relativeTo: .subheadline) private var timeWidth: CGFloat = 48
    @ScaledMetric(relativeTo: .subheadline) private var dateWidth: CGFloat = 76

    init(due: Date?, urgency: Urgency, timeOnly: Bool) {
        self.urgency = urgency
        if let due {
            let p = JSTFormat.dueParts(due)
            date = timeOnly ? nil : "\(p.date)(\(p.weekday))"
            time = p.time
        } else {
            date = nil
            time = timeOnly ? "" : "締切なし"
        }
    }

    /// 授業・予定用（「13:25」の形の文字列）
    init(time: String) {
        date = nil
        self.time = time
        isBold = false
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            if let date {
                Text(date).font(.subheadline.weight(.semibold))
                Text(time).font(.caption)
            } else {
                Text(time).font(.subheadline.weight(isBold ? .semibold : .regular))
            }
        }
        .monospacedDigit()
        .foregroundStyle(color)
        .frame(width: isWide ? dateWidth : timeWidth, alignment: .leading)
    }

    /// 日付が付く時と「締切なし」は、時刻だけの幅に入らない
    private var isWide: Bool { date != nil || time == "締切なし" }

    private var color: Color {
        switch urgency {
        case .soon: return Theme.dangerRed
        case .near: return Theme.warningAmber
        case .overdue, .normal, .none: return .primary
        }
    }
}

/// 小さな札（小テスト・教室変更など）。色は、注意（黄）・済み（緑）・取りやめ（赤）だけに使う。
struct TagLabel: View {
    let text: String
    var color: Color = .secondary

    init(_ text: String, color: Color = .secondary) {
        self.text = text
        self.color = color
    }

    var body: some View {
        Text(text)
            .font(.caption2.weight(.semibold))
            .lineLimit(1)
            .foregroundStyle(color)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(color.opacity(0.12))
            .clipShape(RoundedRectangle(cornerRadius: Theme.tagRadius, style: .continuous))
    }
}

/// コース名の下に出す、曜日時限と教室（「月3・木3  39号館302」）。
struct ClassroomLines: View {
    let slots: [CourseTimetableSlot]

    var body: some View {
        let groups = SyllabusHelper.groupTimetableSlots(slots)
        VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(groups.enumerated()), id: \.offset) { _, g in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(g.slots.joined(separator: "・")).foregroundStyle(.secondary)
                    Text(roomText(g)).foregroundStyle(.primary)
                }
            }
        }
        .font(.subheadline)
        .monospacedDigit()
    }

    private func roomText(_ g: GroupedCourseSlot) -> String {
        !g.certain && g.rooms.contains("または") ? "\(g.rooms)（班などで分かれます）" : g.rooms
    }
}

/// 1 画面に主ボタン（塗り）は 1 つ。どれを主にするかが場合で変わるボタンに使う。
private struct ProminentModifier: ViewModifier {
    let isOn: Bool

    func body(content: Content) -> some View {
        if isOn {
            content.buttonStyle(.borderedProminent)
        } else {
            content.buttonStyle(.bordered)
        }
    }
}

extension View {
    func prominent(_ isOn: Bool) -> some View { modifier(ProminentModifier(isOn: isOn)) }
}
