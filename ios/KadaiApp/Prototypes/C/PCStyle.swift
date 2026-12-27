#if DEBUG
import SwiftUI

/// 案C「雫（しずく）」の色と下地。
/// 内容の層は色の面と不透明に近い板、ガラスは操作の層だけに使う。

enum PCTone: Equatable {
    case calm, urgent, near, done, muted, calendar

    static func of(_ task: ProtoTask, store: ProtoStore) -> PCTone {
        if task.status == .done { return .done }
        if task.status == .muted { return .muted }
        switch store.urgency(task) {
        case .overdue, .soon: return .urgent
        case .near: return .near
        case .normal, .none: return .calm
        }
    }

    /// 文字や記号に使う濃い色
    func accent(_ scheme: ColorScheme) -> Color {
        let dark = scheme == .dark
        switch self {
        case .urgent: return dark ? Color(red: 1.0, green: 0.55, blue: 0.48) : Color(red: 0.73, green: 0.12, blue: 0.20)
        case .near: return dark ? Color(red: 1.0, green: 0.76, blue: 0.36) : Color(red: 0.58, green: 0.33, blue: 0.00)
        case .calm: return dark ? Color(red: 0.55, green: 0.74, blue: 1.0) : Color(red: 0.14, green: 0.28, blue: 0.76)
        case .done: return dark ? Color(red: 0.42, green: 0.88, blue: 0.70) : Color(red: 0.00, green: 0.42, blue: 0.32)
        case .muted: return dark ? Color(red: 0.72, green: 0.72, blue: 0.80) : Color(red: 0.34, green: 0.34, blue: 0.43)
        case .calendar: return dark ? Color(red: 0.80, green: 0.66, blue: 1.0) : Color(red: 0.38, green: 0.18, blue: 0.70)
        }
    }

    /// MeshGradient の 9 色
    func mesh(_ scheme: ColorScheme) -> [Color] {
        let h = hues
        let dark = scheme == .dark
        let s: Double = dark ? 0.78 : 0.46
        let b: Double = dark ? 0.42 : 1.0
        let base: Color = dark ? Color(red: 0.03, green: 0.04, blue: 0.09) : Color(red: 0.95, green: 0.96, blue: 0.99)
        let c0 = Color(hue: h.0, saturation: s, brightness: b)
        let c1 = Color(hue: h.1, saturation: s, brightness: b)
        let c2 = Color(hue: h.2, saturation: s, brightness: b)
        return [c0, c1, base, base, c2, c0, c1, base, c2]
    }

    private var hues: (Double, Double, Double) {
        switch self {
        case .calm: return (0.60, 0.74, 0.52)
        case .urgent: return (0.98, 0.07, 0.86)
        case .near: return (0.09, 0.96, 0.14)
        case .done: return (0.42, 0.52, 0.33)
        case .muted: return (0.66, 0.60, 0.70)
        case .calendar: return (0.76, 0.56, 0.90)
        }
    }
}

struct PCBackground: View {
    let tone: PCTone
    /// 下地を少し動かす（日付の変更・スクロールに応じる）
    var drift: Double = 0
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    var body: some View {
        MeshGradient(width: 3, height: 3, points: points, colors: tone.mesh(scheme))
            .opacity(reduceTransparency ? 0.35 : 1)
            .background(Color(uiColor: .systemBackground))
            .ignoresSafeArea()
            .accessibilityHidden(true)
    }

    private var points: [SIMD2<Float>] {
        let d = Float(drift)
        let midX: Float = 0.5 + 0.22 * d
        let midY: Float = 0.42 - 0.12 * d
        return [
            SIMD2<Float>(0, 0), SIMD2<Float>(midX, 0), SIMD2<Float>(1, 0),
            SIMD2<Float>(0, 0.5), SIMD2<Float>(midX, midY), SIMD2<Float>(1, 0.55),
            SIMD2<Float>(0, 1), SIMD2<Float>(0.5, 1), SIMD2<Float>(1, 1),
        ]
    }
}

/// 内容の層の板（ガラスではない）
struct PCSlab: ViewModifier {
    var radius: CGFloat = 26
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    func body(content: Content) -> some View {
        content
            .background(fill, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .strokeBorder(edge, lineWidth: 1)
                    .allowsHitTesting(false)
            }
    }

    private var fill: Color {
        let base: Color = scheme == .dark ? Color(red: 0.08, green: 0.09, blue: 0.13) : Color.white
        return base.opacity(reduceTransparency ? 1 : 0.84)
    }

    private var edge: Color {
        scheme == .dark ? Color.white.opacity(0.10) : Color.white.opacity(0.9)
    }
}

extension View {
    func pcSlab(_ radius: CGFloat = 26) -> some View { modifier(PCSlab(radius: radius)) }
}

struct PCPressStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        let pressed = configuration.isPressed
        return configuration.label
            .scaleEffect(pressed && !reduceMotion ? 0.94 : 1)
            .opacity(pressed ? 0.7 : 1)
            .animation(.spring(duration: 0.28, bounce: 0.45), value: pressed)
    }
}

/// 締切の近さの言葉と記号（色だけに頼らない）
struct PCUrgencyTag: View {
    let task: ProtoTask
    let store: ProtoStore
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Label(text, systemImage: symbol)
            .font(.caption.weight(.bold))
            .foregroundStyle(PCTone.of(task, store: store).accent(scheme))
    }

    private var text: String {
        if task.status == .done { return "提出済み" }
        if task.status == .muted { return "ミュート中" }
        return store.remainingText(task)
    }

    private var symbol: String {
        if task.status == .done { return "checkmark.circle.fill" }
        if task.status == .muted { return "bell.slash.fill" }
        switch store.urgency(task) {
        case .overdue: return "exclamationmark.triangle.fill"
        case .soon: return "flame.fill"
        case .near: return "hourglass"
        case .normal: return "calendar"
        case .none: return "infinity"
        }
    }
}

/// 締切が近いほど水位が上がる
struct PCWave: Shape {
    var level: Double
    var phase: Double

    var animatableData: Double {
        get { level }
        set { level = newValue }
    }

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let top = rect.maxY - rect.height * CGFloat(level)
        let amplitude = rect.height * 0.035
        path.move(to: CGPoint(x: rect.minX, y: rect.maxY))
        for step in 0...40 {
            let t = Double(step) / 40
            let x = rect.minX + rect.width * CGFloat(t)
            let y = top + amplitude * CGFloat(sin(t * 2 * Double.pi + phase))
            path.addLine(to: CGPoint(x: x, y: y))
        }
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        path.closeSubpath()
        return path
    }
}
#endif
