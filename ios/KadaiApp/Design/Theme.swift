import SwiftUI
import KadaiCore
import UIKit

/// 余白・角丸は、新しいデザインにする前の PWA（git の目印 `old-design`）から移したもの。色は青をやめて、X.com のような白黒を基調にする
/// （Light は白地に黒、Dark は黒地に白）。色を使うのは、締切の赤と黄だけ。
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
    static let bg = Color(light: 0xF7F7F8, dark: 0x000000)
    static let card = Color(light: 0xFFFFFF, dark: 0x16181C)
    static let line = Color(light: 0xE4E5E7, dark: 0x2F3336)
    static let accent = Color(light: 0x0F1419, dark: 0xE7E9EA)
    static let muted = Color(light: 0x5E6267, dark: 0x8E9296)
    static let lineStrong = Color(light: 0xC6C8CB, dark: 0x4A4D52)
    static let fieldBorder = Color(light: 0x86898E, dark: 0x71767B)
    static let onAccent = Color(light: 0xFFFFFF, dark: 0x0F1419)
    static let accentSoft = accent.opacity(0.10)
    /// スイッチの色。暗い画面で白にすると、つまみ（白）が見えなくなるので緑にする
    static let switchOn = Color(light: 0x0F1419, dark: 0x30D158)
    /// 一覧を横に払って出るボタンの地の色（上に白い文字が乗る）
    static let swipe = Color(light: 0x0F1419, dark: 0x3A3D41)
    static let dangerRed = Color(light: 0xC4261C, dark: 0xFF6B5E)
    static let dangerSoft = Color(light: 0xFDECEB, dark: 0x3A1F1D)
    static let warningAmber = Color(light: 0x945500, dark: 0xF0B429)
    static let warningSoft = Color(light: 0xFFF6E0, dark: 0x3A2F14)
    /// 切り替え（未提出・提出済み…）の溝と、選ばれた所
    static let track = Color.gray.opacity(0.14)

    static let cardRadius: CGFloat = 14
    static let controlRadius: CGFloat = 10
    static let tagRadius: CGFloat = 6

    /// 残り時間の色（24 時間以内＝赤、3 日以内＝黄）。
    static func color(for urgency: Urgency) -> Color {
        switch urgency {
        case .overdue, .soon: return dangerRed
        case .near: return warningAmber
        case .normal, .none: return muted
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
        case .overdue, .normal, .none: return isBold ? .primary : Theme.muted
        }
    }
}

/// 小さな札。形は 1 つで、色が意味を持つ（休講・Canvasでは未提出＝赤、補講・提出済み＝黒（暗い画面では白）、教室変更＝黄）。
struct TagLabel: View {
    enum Tone { case plain, blue, red, yellow }

    let text: String
    let tone: Tone

    init(_ text: String, _ tone: Tone = .plain) {
        self.text = text
        self.tone = tone
    }

    private var foreground: Color {
        switch tone {
        case .plain: return Theme.muted
        case .blue: return Theme.accent
        case .red: return Theme.dangerRed
        case .yellow: return Theme.warningAmber
        }
    }

    private var background: Color {
        switch tone {
        case .plain: return Theme.track
        case .blue: return Theme.accentSoft
        case .red: return Theme.dangerSoft
        case .yellow: return Theme.warningSoft
        }
    }

    var body: some View {
        Text(text)
            .font(.caption.weight(.bold))
            .lineLimit(1)
            .fixedSize()
            .foregroundStyle(foreground)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(background)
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

/// ボタンの形。主（黒（暗い画面では白）で塗る・1 画面に 1 つ）／副（白地に線）／危険（赤い線）。高さ 44、小さいものは 36。
struct KadaiButtonStyle: ButtonStyle {
    enum Kind { case primary, secondary, danger }

    let kind: Kind
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.controlSize) private var controlSize

    private var isSmall: Bool { controlSize == .small || controlSize == .mini }

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: Theme.controlRadius, style: .continuous)
        configuration.label
            .font(isSmall ? .footnote : .subheadline.weight(kind == .primary ? .semibold : .regular))
            .foregroundStyle(foreground)
            .padding(.horizontal, isSmall ? 12 : 16)
            .padding(.vertical, isSmall ? 4 : 8)
            .frame(minHeight: isSmall ? 36 : 44)
            .background(background, in: shape)
            .overlay(shape.strokeBorder(border, lineWidth: 1))
            .contentShape(shape)
            .opacity(configuration.isPressed ? 0.7 : 1)
    }

    private var foreground: Color {
        guard isEnabled else { return Theme.muted }
        switch kind {
        case .primary: return Theme.onAccent
        case .secondary: return .primary
        case .danger: return Theme.dangerRed
        }
    }

    private var background: Color {
        guard isEnabled else { return Theme.line }
        switch kind {
        case .primary: return Theme.accent
        case .secondary: return Theme.card
        case .danger: return .clear
        }
    }

    private var border: Color {
        guard isEnabled else { return Theme.line }
        switch kind {
        case .primary: return Theme.accent
        case .secondary: return Theme.lineStrong
        case .danger: return Theme.dangerRed
        }
    }
}

extension ButtonStyle where Self == KadaiButtonStyle {
    static var kadaiPrimary: KadaiButtonStyle { KadaiButtonStyle(kind: .primary) }
    static var kadaiSecondary: KadaiButtonStyle { KadaiButtonStyle(kind: .secondary) }
    static var kadaiDanger: KadaiButtonStyle { KadaiButtonStyle(kind: .danger) }
}

extension View {
    /// 1 画面に主ボタン（塗り）は 1 つ。どれを主にするかが場合で変わるボタンに使う。
    func prominent(_ isOn: Bool) -> some View { buttonStyle(KadaiButtonStyle(kind: isOn ? .primary : .secondary)) }

    /// 画面の下地・一覧の背景をそろえる
    func kadaiList() -> some View {
        listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(Theme.bg)
            .listSectionSpacing(12)
            .contentMargins(.top, 4, for: .scrollContent)
    }

    /// 一覧の行：カードの色と、区切りの線の色
    func kadaiRow() -> some View {
        listRowBackground(Theme.card).listRowSeparatorTint(Theme.line)
    }
}

/// 切り替え。透けるガラスの帯の中で、選ばれた所だけに薄く色がつく（濃く塗るのは、押すと何かが起きるボタンだけ）。
struct SegmentTabs<Value: Hashable>: View {
    let items: [(value: Value, label: String)]
    @Binding var selection: Value

    var body: some View {
        HStack(spacing: 2) {
            ForEach(items.indices, id: \.self) { i in
                let item = items[i]
                let isOn = item.value == selection
                Button {
                    selection = item.value
                } label: {
                    Text(item.label)
                        .font(.subheadline.weight(.semibold))
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .foregroundStyle(isOn ? Color.primary : Theme.muted)
                        .frame(maxWidth: .infinity, minHeight: 40)
                        .background(isOn ? Color.primary.opacity(0.10) : .clear, in: Capsule())
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(isOn ? .isSelected : [])
            }
        }
        .padding(4)
        .glassCapsule()
        // 横に並ぶので、拡大しすぎると文字が切れる
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }
}

/// 下のタブと同じ、透けるガラスの帯。iOS 26 より前では、ぼかした地で代える
private struct GlassCapsule: ViewModifier {
    func body(content: Content) -> some View {
        #if compiler(>=6.2)
        if #available(iOS 26.0, *) {
            content.glassEffect(.regular, in: Capsule())
        } else {
            blurred(content)
        }
        #else
        blurred(content)
        #endif
    }

    private func blurred(_ content: Content) -> some View {
        content
            .background(.ultraThinMaterial, in: Capsule())
            .overlay(Capsule().strokeBorder(Theme.line, lineWidth: 1))
    }
}

/// スイッチは、どこでも同じ色にする（画面全体の色の指定を引き継がせない）
struct KadaiToggleStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View {
        Toggle(configuration).toggleStyle(.switch).tint(Theme.switchOn)
    }
}

extension View {
    func glassCapsule() -> some View { modifier(GlassCapsule()) }
}

/// カードの外に置く、区切りの見出し（15px 太字）
struct SectionTitle: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text)
            .font(.subheadline.weight(.bold))
            // 一覧の見出しの中の .primary は灰色になるので、色を直に指定する
            .foregroundStyle(Color.primary)
            .textCase(nil)
    }
}
