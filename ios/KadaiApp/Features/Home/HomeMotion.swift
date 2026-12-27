import SwiftUI
import UIKit
import KadaiCore

enum HomeMotion {
    static func smooth(_ duration: Double) -> Animation {
        .timingCurve(0.2, 0.85, 0.2, 1, duration: duration)
    }

    static func spring(_ duration: Double) -> Animation {
        .timingCurve(0.2, 0.9, 0.25, 1.12, duration: duration)
    }
}

/// 保存は待たせず、行が抜けるまで表示だけを操作前の状態に保つ。
struct CompletingRow {
    let item: LocalAssignment
    let token = UUID()
    var checked = false
    var bounced = false
    var struck = false
    var leaving = false
}

struct CompletionCircle: View {
    let progress: CompletingRow?

    var body: some View {
        Circle()
            .fill(Theme.accent.opacity(progress == nil ? 0 : 1))
            .overlay { Circle().strokeBorder(Theme.accent, lineWidth: 1.5) }
            .overlay {
                Image(systemName: "checkmark")
                    .font(.system(size: 15, weight: .bold))
                    .foregroundStyle(Theme.bg)
                    .opacity(progress?.checked == true ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .frame(width: 28, height: 28)
            .scaleEffect(progress?.bounced == false ? 1.35 : 1)
    }
}

extension View {
    func completionExit(_ leaving: Bool) -> some View {
        visualEffect { view, proxy in
            view.offset(x: leaving ? proxy.size.width * 1.1 : 0)
        }
        .opacity(leaving ? 0 : 1)
    }
}

/// スクロール中は一覧を再描画せず、押された時だけ位置を読む。
final class HomeTitleFrames {
    var origins: [String: CGPoint] = [:]
}

struct MotionSettings: DynamicProperty {
    @Environment(\.accessibilityReduceMotion) private var reduced
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver
    @Environment(\.accessibilitySwitchControlEnabled) private var switchControl

    @MainActor var reduce: Bool { reduced || UIAccessibility.isReduceMotionEnabled }
    @MainActor var enabled: Bool { !reduce && !voiceOver && !switchControl }
}

private extension EnvironmentValues {
    @Entry var disclosureOpened: Date? = nil
}

struct MotionDisclosure<Label: View, Rows: View>: View {
    @Binding var isExpanded: Bool
    let rows: () -> Rows
    let label: () -> Label

    init(isExpanded: Binding<Bool>, @ViewBuilder rows: @escaping () -> Rows,
         @ViewBuilder label: @escaping () -> Label) {
        _isExpanded = isExpanded
        self.rows = rows
        self.label = label
    }

    @State private var opened: Date?
    private var motion = MotionSettings()

    var body: some View {
        DisclosureGroup(isExpanded: Binding(get: { isExpanded }, set: { open in
            let animation = open ? HomeMotion.spring(0.52) : Animation.easeOut(duration: 0.16)
            var transaction = Transaction(animation: motion.enabled ? animation : nil)
            transaction.disablesAnimations = !motion.enabled
            withTransaction(transaction) {
                opened = open && motion.enabled ? Date() : nil
                isExpanded = open
            }
        })) {
            rows().environment(\.disclosureOpened, opened)
        } label: { label() }
    }
}

private struct DisclosureRow: ViewModifier {
    let index: Int
    init(index: Int) { self.index = index }
    @Environment(\.disclosureOpened) private var opened
    @State private var shown: Date?
    private var motion = MotionSettings()

    func body(content: Content) -> some View {
        // 後からスクロールで現れた行や保存済みの展開状態では待たせない。
        let delay = 0.08 + Double(min(index, 8)) * 0.07
        let remaining = delay + (opened?.timeIntervalSinceNow ?? -1)
        let waiting = motion.enabled && shown != opened && remaining > 0
        content
            .offset(y: waiting ? -24 : 0)
            .scaleEffect(waiting ? 0.95 : 1)
            .opacity(waiting ? 0 : 1)
            .animation(motion.enabled ? HomeMotion.spring(0.46) : nil, value: waiting)
            .task(id: opened) {
                guard waiting else { return }
                do {
                    try await Task.sleep(for: .seconds(remaining))
                    shown = opened
                } catch {}
            }
    }
}

extension View {
    func disclosureRow(_ index: Int) -> some View {
        modifier(DisclosureRow(index: index))
    }
}
