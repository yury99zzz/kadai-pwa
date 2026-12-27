#if DEBUG
import SwiftUI

/// 締切の近さを「空の色」で表す。色だけに頼らないよう、必ず言葉と記号を添える。
enum PASky {
    case overdue, soon, near, calm, undated, done, muted

    init(task: ProtoTask, urgency: ProtoUrgency) {
        if task.status == .done { self = .done; return }
        if task.status == .muted { self = .muted; return }
        switch urgency {
        case .overdue: self = .overdue
        case .soon: self = .soon
        case .near: self = .near
        case .normal: self = .calm
        case .none: self = .undated
        }
    }

    var word: String {
        switch self {
        case .overdue: return "期限切れ"
        case .soon: return "まもなく締切"
        case .near: return "3日以内"
        case .calm: return "余裕あり"
        case .undated: return "締切なし"
        case .done: return "提出済み"
        case .muted: return "ミュート中"
        }
    }

    var symbol: String {
        switch self {
        case .overdue: return "exclamationmark.triangle.fill"
        case .soon: return "flame.fill"
        case .near: return "clock.fill"
        case .calm: return "leaf.fill"
        case .undated: return "infinity"
        case .done: return "checkmark.seal.fill"
        case .muted: return "bell.slash.fill"
        }
    }

    /// 白い文字が読める濃さにする。ダークは夜の空
    func colors(_ scheme: ColorScheme) -> [Color] {
        let dark = scheme == .dark
        switch self {
        case .overdue: return dark ? [Self.rgb(62, 10, 28), Self.rgb(128, 30, 46)] : [Self.rgb(132, 24, 52), Self.rgb(190, 50, 60)]
        case .soon: return dark ? [Self.rgb(72, 24, 34), Self.rgb(142, 66, 18)] : [Self.rgb(164, 48, 46), Self.rgb(174, 86, 10)]
        case .near: return dark ? [Self.rgb(16, 24, 68), Self.rgb(44, 58, 128)] : [Self.rgb(52, 62, 152), Self.rgb(40, 110, 184)]
        case .calm: return dark ? [Self.rgb(6, 36, 50), Self.rgb(18, 84, 92)] : [Self.rgb(18, 88, 130), Self.rgb(26, 122, 120)]
        case .undated: return dark ? [Self.rgb(26, 28, 38), Self.rgb(62, 66, 82)] : [Self.rgb(70, 76, 96), Self.rgb(100, 108, 126)]
        case .done: return dark ? [Self.rgb(8, 42, 28), Self.rgb(30, 90, 52)] : [Self.rgb(24, 100, 66), Self.rgb(54, 126, 62)]
        case .muted: return dark ? [Self.rgb(30, 30, 32), Self.rgb(58, 58, 62)] : [Self.rgb(96, 96, 102), Self.rgb(116, 116, 122)]
        }
    }

    func gradient(_ scheme: ColorScheme) -> LinearGradient {
        LinearGradient(colors: colors(scheme), startPoint: .topLeading, endPoint: .bottomTrailing)
    }

    private static func rgb(_ r: Double, _ g: Double, _ b: Double) -> Color {
        Color(red: r / 255, green: g / 255, blue: b / 255)
    }
}

enum PACourseColor {
    static func color(_ id: Int) -> Color {
        switch id {
        case 101: return .blue
        case 102: return .green
        case 103: return .purple
        default: return .orange
        }
    }
}

/// 押すと少し沈む
struct PAPressStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        let pressed = configuration.isPressed
        let scale: CGFloat = pressed && !reduceMotion ? 0.95 : 1
        return configuration.label
            .scaleEffect(scale)
            .opacity(pressed ? 0.7 : 1)
            .animation(.spring(duration: 0.25, bounce: 0.3), value: pressed)
    }
}

/// 上へ抜けていくカードは、少し奥へ退く
struct PARecede: ViewModifier {
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    func body(content: Content) -> some View {
        let still = reduceMotion
        return content.scrollTransition(.interactive, axis: .vertical) { view, phase in
            let leaving = phase.value < 0 && !still
            return view
                .scaleEffect(leaving ? 0.92 : 1, anchor: .bottom)
                .opacity(leaving ? 0.55 : 1)
        }
    }
}

/// 一覧などから詳細へのズーム。動きを減らす設定では普通の切り替え
struct PAZoom: ViewModifier {
    let id: String
    let namespace: Namespace.ID
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    func body(content: Content) -> some View {
        if reduceMotion {
            content
        } else {
            content.navigationTransition(.zoom(sourceID: id, in: namespace))
        }
    }
}

/// 自動再生の「下へ送る・上へ戻す」
struct PAAutoScroll: ViewModifier {
    let store: ProtoStore
    let isActive: Bool
    @Binding var position: ScrollPosition

    func body(content: Content) -> some View {
        content.onChange(of: store.command) { _, command in
            guard isActive, case .scroll(let toBottom)? = command?.action else { return }
            withAnimation(.smooth(duration: 0.9)) {
                position.scrollTo(edge: toBottom ? .bottom : .top)
            }
        }
    }
}

/// 「元に戻す」の帯
struct PAUndoToast: View {
    let model: PAModel

    var body: some View {
        if let entry = model.undo {
            HStack(spacing: 12) {
                Text(entry.message)
                    .font(.subheadline.weight(.medium))
                Spacer(minLength: 8)
                Button("元に戻す") { model.performUndo() }
                    .font(.subheadline.weight(.bold))
                    .frame(minHeight: 44)
                    .buttonStyle(PAPressStyle())
                    .foregroundStyle(.tint)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 4)
            .glassEffect(.regular.interactive(), in: Capsule())
            .padding(.horizontal, 20)
            .padding(.bottom, 8)
            .transition(.move(edge: .bottom).combined(with: .opacity))
            .task(id: entry.serial) {
                try? await Task.sleep(for: .seconds(5))
                if !Task.isCancelled {
                    withAnimation { model.undo = nil }
                }
            }
        }
    }
}
#endif
