#if DEBUG
import SwiftUI
import UIKit

/// 色。色だけでは意味を伝えず、必ず文字か記号を添える
enum PDTheme {
    static let background = dynamic(light: (0.955, 0.945, 0.925), dark: (0.055, 0.060, 0.095))
    static let card = dynamic(light: (1.0, 1.0, 0.995), dark: (0.115, 0.125, 0.180))
    static let accent = dynamic(light: (0.235, 0.230, 0.780), dark: (0.600, 0.610, 1.0))
    static let onAccent = dynamic(light: (1.0, 1.0, 1.0), dark: (0.050, 0.050, 0.140))
    static let hot = dynamic(light: (0.780, 0.180, 0.120), dark: (1.0, 0.510, 0.420))
    static let warm = dynamic(light: (0.620, 0.360, 0.0), dark: (1.0, 0.760, 0.300))
    static let good = dynamic(light: (0.020, 0.480, 0.320), dark: (0.350, 0.870, 0.640))

    static func course(_ id: Int) -> Color {
        switch id {
        case 101: return accent
        case 102: return good
        case 103: return warm
        default: return dynamic(light: (0.650, 0.160, 0.480), dark: (1.0, 0.560, 0.820))
        }
    }

    static func urgency(_ value: ProtoUrgency) -> Color {
        switch value {
        case .overdue, .soon: return hot
        case .near: return warm
        case .normal, .none: return accent
        }
    }

    private static func dynamic(light: (Double, Double, Double), dark: (Double, Double, Double)) -> Color {
        Color(uiColor: UIColor { traits in
            let c = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: c.0, green: c.1, blue: c.2, alpha: 1)
        })
    }
}

/// 押した瞬間に沈み、離すと弾んで戻る
struct PDPressStyle: ButtonStyle {
    var depth: CGFloat = 0.95

    func makeBody(configuration: Configuration) -> some View {
        PDPressBody(configuration: configuration, depth: depth)
    }
}

private struct PDPressBody: View {
    let configuration: ButtonStyle.Configuration
    let depth: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var scale: CGFloat {
        if reduceMotion { return 1 }
        return configuration.isPressed ? depth : 1
    }

    var body: some View {
        configuration.label
            .scaleEffect(scale)
            .opacity(configuration.isPressed ? 0.75 : 1)
            .animation(.spring(duration: 0.28, bounce: 0.45), value: configuration.isPressed)
    }
}

/// 決めた向きの動きだけで始まるパン。縦スクロールとは取り合わない
struct PDPan: UIGestureRecognizerRepresentable {
    enum Direction { case horizontal, down }

    var direction: Direction
    var allowed: Bool = true
    var onChange: (CGSize) -> Void
    /// 移動量と速さ（pt/秒）
    var onEnd: (CGSize, CGSize) -> Void

    func makeCoordinator(converter: CoordinateSpaceConverter) -> PDPanCoordinator {
        PDPanCoordinator()
    }

    func makeUIGestureRecognizer(context: Context) -> UIPanGestureRecognizer {
        let pan = UIPanGestureRecognizer()
        pan.maximumNumberOfTouches = 1
        pan.delegate = context.coordinator
        context.coordinator.direction = direction
        context.coordinator.allowed = allowed
        return pan
    }

    func updateUIGestureRecognizer(_ recognizer: UIPanGestureRecognizer, context: Context) {
        context.coordinator.direction = direction
        context.coordinator.allowed = allowed
    }

    func handleUIGestureRecognizerAction(_ recognizer: UIPanGestureRecognizer, context: Context) {
        let t = recognizer.translation(in: nil)
        let v = recognizer.velocity(in: nil)
        switch recognizer.state {
        case .began, .changed:
            onChange(CGSize(width: t.x, height: t.y))
        case .ended:
            onEnd(CGSize(width: t.x, height: t.y), CGSize(width: v.x, height: v.y))
        case .cancelled, .failed:
            onEnd(.zero, .zero)
        default:
            break
        }
    }
}

final class PDPanCoordinator: NSObject, UIGestureRecognizerDelegate {
    var direction: PDPan.Direction = .horizontal
    var allowed = true

    func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
        guard allowed, let pan = gestureRecognizer as? UIPanGestureRecognizer else { return false }
        let v = pan.velocity(in: nil)
        switch direction {
        case .horizontal: return abs(v.x) > abs(v.y) * 1.2
        case .down: return v.y > 0 && v.y > abs(v.x)
        }
    }

    /// スクロールは、このパンが失敗してから始める
    func gestureRecognizer(
        _ gestureRecognizer: UIGestureRecognizer,
        shouldBeRequiredToFailBy otherGestureRecognizer: UIGestureRecognizer
    ) -> Bool {
        otherGestureRecognizer.view is UIScrollView
    }
}

/// 完了の演出。輪が広がり、粒が散る
struct PDBurstValues {
    var scale: Double = 0.3
    var opacity: Double = 0
    var ring: Double = 0.3
    var spread: Double = 0
    var turn: Double = -40
}

struct PDBurst: View {
    let trigger: Int
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(trigger: Int) {
        self.trigger = trigger
    }

    var body: some View {
        let still = reduceMotion
        Color.clear
            .keyframeAnimator(initialValue: PDBurstValues(), trigger: trigger) { content, value in
                content.overlay { PDBurstFace(value: value, still: still) }
            } keyframes: { _ in
                KeyframeTrack(\.scale) {
                    SpringKeyframe(1.18, duration: 0.3, spring: .bouncy)
                    SpringKeyframe(1.0, duration: 0.3, spring: .smooth)
                    CubicKeyframe(0.85, duration: 0.3)
                }
                KeyframeTrack(\.opacity) {
                    LinearKeyframe(1, duration: 0.12)
                    LinearKeyframe(1, duration: 0.55)
                    LinearKeyframe(0, duration: 0.23)
                }
                KeyframeTrack(\.ring) {
                    CubicKeyframe(2.4, duration: 0.6)
                }
                KeyframeTrack(\.spread) {
                    CubicKeyframe(1, duration: 0.65)
                }
                KeyframeTrack(\.turn) {
                    SpringKeyframe(0, duration: 0.45, spring: .bouncy)
                }
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }
}

private struct PDBurstFace: View {
    let value: PDBurstValues
    let still: Bool

    var body: some View {
        ZStack {
            if !still {
                ring
                dots
            }
            seal
        }
        .opacity(value.opacity)
    }

    private var ring: some View {
        Circle()
            .stroke(PDTheme.good, lineWidth: 4)
            .frame(width: 96, height: 96)
            .scaleEffect(value.ring)
            .opacity(1 - value.spread)
    }

    private var dots: some View {
        ForEach(0..<10, id: \.self) { index in
            PDBurstDot(index: index, spread: value.spread)
        }
    }

    private var seal: some View {
        Image(systemName: "checkmark")
            .font(.system(size: 44, weight: .heavy))
            .foregroundStyle(PDTheme.card)
            .frame(width: 96, height: 96)
            .background(PDTheme.good, in: Circle())
            .scaleEffect(still ? 1 : value.scale)
            .rotationEffect(.degrees(still ? 0 : value.turn))
    }
}

private struct PDBurstDot: View {
    let index: Int
    let spread: Double

    private var angle: Double { Double(index) / 10 * 2 * Double.pi }
    private var radius: Double { 50 + spread * 90 }
    private var color: Color { index % 2 == 0 ? PDTheme.good : PDTheme.accent }

    var body: some View {
        Circle()
            .fill(color)
            .frame(width: 10, height: 10)
            .scaleEffect(1 - spread * 0.7)
            .offset(x: cos(angle) * radius, y: sin(angle) * radius)
    }
}
#endif
