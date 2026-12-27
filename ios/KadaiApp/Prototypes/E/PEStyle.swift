#if DEBUG
import SwiftUI
import UIKit

/// 案E「みちのり」の色。紙の路線図（ライト）と夜の路線図（ダーク）。
enum PEColor {
    static let ground = dynamic(light: (0.962, 0.949, 0.918), dark: (0.047, 0.067, 0.110))
    static let surface = dynamic(light: (1.0, 0.996, 0.984), dark: (0.102, 0.133, 0.196))
    static let ink = dynamic(light: (0.078, 0.102, 0.165), dark: (0.945, 0.933, 0.902))
    static let sub = dynamic(light: (0.337, 0.357, 0.416), dark: (0.678, 0.706, 0.769))
    static let rail = dynamic(light: (0.770, 0.745, 0.690), dark: (0.255, 0.302, 0.404))
    static let alert = dynamic(light: (0.722, 0.161, 0.071), dark: (1.0, 0.537, 0.404))
    static let free = dynamic(light: (0.0, 0.408, 0.376), dark: (0.361, 0.839, 0.753))
    static let onStrong = dynamic(light: (1.0, 1.0, 1.0), dark: (0.047, 0.067, 0.110))

    static func line(_ courseID: Int) -> Color {
        switch courseID {
        case 101: return dynamic(light: (0.212, 0.263, 0.690), dark: (0.592, 0.659, 1.0))
        case 102: return dynamic(light: (0.180, 0.455, 0.129), dark: (0.553, 0.824, 0.455))
        case 103: return dynamic(light: (0.643, 0.129, 0.459), dark: (1.0, 0.549, 0.812))
        default: return dynamic(light: (0.561, 0.341, 0.0), dark: (0.973, 0.741, 0.325))
        }
    }

    private static func dynamic(light: (Double, Double, Double), dark: (Double, Double, Double)) -> Color {
        Color(uiColor: UIColor { traits in
            let c = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: c.0, green: c.1, blue: c.2, alpha: 1)
        })
    }
}

/// 押すと「切符の鋏」のように少し沈む
struct PEPressStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        let pressed = configuration.isPressed
        let scale: CGFloat = pressed && !reduceMotion ? 0.95 : 1
        let drop: CGFloat = pressed && !reduceMotion ? 2 : 0
        return configuration.label
            .scaleEffect(scale)
            .offset(y: drop)
            .opacity(pressed ? 0.72 : 1)
            .animation(.spring(duration: 0.25, bounce: 0.4), value: pressed)
    }
}

/// 「休講」「教室変更」などの駅の札。色だけに頼らず、記号と言葉を出す
struct PESign: View {
    let text: String
    let symbol: String
    let color: Color

    var body: some View {
        Label(text, systemImage: symbol)
            .font(.caption.weight(.bold))
            .foregroundStyle(PEColor.onStrong)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(color, in: RoundedRectangle(cornerRadius: 5))
    }
}

/// 路線の名前（科目）
struct PELineName: View {
    let course: ProtoCourse

    var body: some View {
        Text(course.short)
            .font(.caption.weight(.heavy))
            .foregroundStyle(PEColor.line(course.id))
            .padding(.horizontal, 8)
            .padding(.vertical, 2)
            .overlay(Capsule().strokeBorder(PEColor.line(course.id), lineWidth: 1.5))
    }
}

/// 一覧のカードと詳細の背景をつなぐ。「視差効果を減らす」の時は付けない
struct PEMatched: ViewModifier {
    let id: String
    let space: Namespace.ID
    let enabled: Bool

    func body(content: Content) -> some View {
        if enabled {
            content.matchedGeometryEffect(id: id, in: space)
        } else {
            content
        }
    }
}

struct PEVerticalLine: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: rect.midX, y: rect.minY))
        p.addLine(to: CGPoint(x: rect.midX, y: rect.maxY))
        return p
    }
}
#endif
