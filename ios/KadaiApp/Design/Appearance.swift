import SwiftUI
import UIKit

/// 画面の明るさ。端末の設定に関係なく、最初は黒（ダーク）。メニューの「画面の色」で変えられる
enum Appearance: String, CaseIterable, Identifiable {
    case dark, light, system

    static let key = "appearance"

    var id: String { rawValue }

    var label: String {
        switch self {
        case .dark: return "ダーク"
        case .light: return "ライト"
        case .system: return "端末の設定に合わせる"
        }
    }

    private var style: UIUserInterfaceStyle {
        switch self {
        case .dark: return .dark
        case .light: return .light
        case .system: return .unspecified
        }
    }

    /// ウィンドウごと切り替える。開いているシートや確認の小窓にも効き、「端末に合わせる」にもすぐ戻る
    @MainActor static func apply(_ value: Appearance) {
        for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
            for window in scene.windows {
                window.overrideUserInterfaceStyle = value.style
            }
        }
    }
}
