#if DEBUG
import SwiftUI
import UIKit

// 案B「朱入れ」の言葉：紙と墨。色は 朱（急ぎ・いま）と 藍（選択・操作）だけ。
// 箱と枠は使わず、文字の大きさ・太さと余白で階層を作る。浮くのは「開いた1件」だけ。

extension UIColor {
    convenience init(pbHex hex: Int) {
        self.init(
            red: CGFloat((hex >> 16) & 0xFF) / 255,
            green: CGFloat((hex >> 8) & 0xFF) / 255,
            blue: CGFloat(hex & 0xFF) / 255,
            alpha: 1
        )
    }
}

enum PBTheme {
    static let paper = tone(0xFAF8F3, 0x121210)
    static let card = tone(0xFFFFFF, 0x1F1E1B)
    static let ink = tone(0x1C1B19, 0xEFEBE2)
    static let ink2 = tone(0x55524B, 0xBDB8AC)
    static let ink3 = tone(0x6F6B62, 0x979287)
    static let hair = tone(0xE2DED3, 0x33312B)
    static let shu = tone(0xB5371D, 0xFF7C5C)
    static let ai = tone(0x2F4B8F, 0x9DB4FF)

    static let margin: CGFloat = 22

    private static func tone(_ light: Int, _ dark: Int) -> Color {
        Color(uiColor: UIColor { traits in
            traits.userInterfaceStyle == .dark ? UIColor(pbHex: dark) : UIColor(pbHex: light)
        })
    }
}

/// 押すと少し沈み、墨がにじむように薄い地が出る
struct PBPressStyle: ButtonStyle {
    var radius: CGFloat = 10

    func makeBody(configuration: Configuration) -> some View {
        PBPressBody(configuration: configuration, radius: radius)
    }
}

private struct PBPressBody: View {
    let configuration: ButtonStyleConfiguration
    let radius: CGFloat
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let pressed = configuration.isPressed
        let shrink: CGFloat = (pressed && !reduceMotion) ? 0.97 : 1
        configuration.label
            .background {
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .fill(PBTheme.ink.opacity(pressed ? 0.07 : 0))
            }
            .scaleEffect(shrink)
            .animation(.spring(duration: pressed ? 0.14 : 0.34, bounce: pressed ? 0 : 0.3), value: pressed)
    }
}

/// 締切に向かって埋まる扇形
struct PBPie: Shape {
    var fraction: Double

    var animatableData: Double {
        get { fraction }
        set { fraction = newValue }
    }

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let center = CGPoint(x: rect.midX, y: rect.midY)
        let end = Angle.degrees(-90 + 360 * fraction)
        path.move(to: center)
        path.addArc(center: center, radius: rect.width / 2, startAngle: .degrees(-90), endAngle: end, clockwise: false)
        path.closeSubpath()
        return path
    }
}

/// 手で描いた形のチェック
struct PBCheck: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: rect.minX + rect.width * 0.26, y: rect.minY + rect.height * 0.52))
        path.addLine(to: CGPoint(x: rect.minX + rect.width * 0.43, y: rect.minY + rect.height * 0.69))
        path.addLine(to: CGPoint(x: rect.minX + rect.width * 0.76, y: rect.minY + rect.height * 0.33))
        return path
    }
}

enum PBGlyphKind {
    case open, urgent, overdue, undated, done, muted
}

/// 状態の記号。色だけでなく形でも区別する
struct PBGlyph: View {
    let kind: PBGlyphKind
    let pressure: Double
    @ScaledMetric(relativeTo: .body) private var size: CGFloat = 22

    init(kind: PBGlyphKind, pressure: Double) {
        self.kind = kind
        self.pressure = pressure
    }

    var body: some View {
        ZStack {
            ring
            pie
            disc
            mark
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    private var ringColor: Color {
        switch kind {
        case .urgent, .overdue: return PBTheme.shu
        default: return PBTheme.ink3
        }
    }

    private var ring: some View {
        let dashed = kind == .undated || kind == .muted
        let style = StrokeStyle(lineWidth: 1.6, dash: dashed ? [3, 3] : [])
        return Circle()
            .strokeBorder(ringColor, style: style)
            .opacity(kind == .done ? 0 : 1)
    }

    private var pie: some View {
        let shown = kind == .open || kind == .urgent
        return PBPie(fraction: shown ? pressure : 0)
            .fill(ringColor)
            .padding(size * 0.2)
    }

    private var disc: some View {
        let filled = kind == .done || kind == .overdue
        let color = kind == .overdue ? PBTheme.shu : PBTheme.ink
        return Circle()
            .fill(color)
            .scaleEffect(filled ? 1 : 0.1)
            .opacity(filled ? 1 : 0)
    }

    private var mark: some View {
        ZStack {
            PBCheck()
                .trim(from: 0, to: kind == .done ? 1 : 0)
                .stroke(PBTheme.paper, style: StrokeStyle(lineWidth: size * 0.11, lineCap: .round, lineJoin: .round))
                .opacity(kind == .done ? 1 : 0)
            Text("!")
                .font(.system(size: size * 0.62, weight: .heavy))
                .foregroundStyle(PBTheme.paper)
                .opacity(kind == .overdue ? 1 : 0)
            Rectangle()
                .fill(PBTheme.ink3)
                .frame(width: size * 0.8, height: 1.6)
                .rotationEffect(.degrees(-45))
                .opacity(kind == .muted ? 1 : 0)
        }
    }
}
#endif
