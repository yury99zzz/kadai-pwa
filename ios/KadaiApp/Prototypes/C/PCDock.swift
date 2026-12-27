#if DEBUG
import SwiftUI

/// 下の操作部。
/// - 絞り込みの雫 1 つ → 押すと 3 つに分かれる → 選ぶと選んだ雫に融けて戻る
/// - 画面の切り替えは 2 つのガラスを glassEffectUnion で 1 つにしたもの
/// - 「元に戻す」は下の雫から分かれて出て、また融けて消える
struct PCDock: View {
    let store: ProtoStore
    let tab: PCTab
    let filter: ProtoFilter
    let filterOpen: Bool
    let undo: PCUndo?
    let onTab: (PCTab) -> Void
    let onToggleFilter: () -> Void
    let onFilter: (ProtoFilter) -> Void
    let onUndo: () -> Void

    @Namespace var glass
    @Namespace var marker
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .body) var height: CGFloat = 56

    private var glassShift: GlassEffectTransition {
        reduceMotion ? .materialize : .matchedGeometry
    }

    private var accent: Color { PCTone.calm.accent(scheme) }

    var body: some View {
        GlassEffectContainer(spacing: 12) {
            VStack(spacing: 12) {
                if let undo {
                    undoDrop(undo)
                }
                bottomRow
            }
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 8)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private func undoDrop(_ undo: PCUndo) -> some View {
        Button(action: onUndo) {
            HStack(spacing: 12) {
                Text(undo.message)
                    .font(.subheadline)
                    .lineLimit(2)
                Label("元に戻す", systemImage: "arrow.uturn.backward")
                    .font(.subheadline.weight(.bold))
                    .foregroundStyle(accent)
            }
            .padding(.horizontal, 20)
            .frame(minHeight: 48)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectID("undo", in: glass)
        .glassEffectTransition(glassShift)
        .accessibilityLabel("\(undo.message)。元に戻す")
    }

    private var bottomRow: some View {
        HStack(spacing: 12) {
            if tab == .list {
                filterDrops
            }
            if !filterOpen {
                Spacer(minLength: 0)
                tabDrops
            }
        }
    }

    private var visibleFilters: [ProtoFilter] {
        if filterOpen { return ProtoFilter.allCases }
        return [filter]
    }

    private var filterDrops: some View {
        HStack(spacing: 12) {
            ForEach(visibleFilters) { item in
                filterDrop(item)
            }
        }
    }

    private func filterDrop(_ item: ProtoFilter) -> some View {
        let selected = item == filter
        let count = store.tasks(item).count
        let tinted: Bool = selected && filterOpen
        let material: Glass = tinted ? .regular.tint(accent.opacity(0.35)).interactive() : .regular.interactive()
        return Button {
            if filterOpen { onFilter(item) } else { onToggleFilter() }
        } label: {
            filterLabel(item, count: count, selected: selected)
        }
        .buttonStyle(.plain)
        .glassEffect(material, in: Capsule())
        .glassEffectID(item.rawValue, in: glass)
        .glassEffectTransition(glassShift)
        .accessibilityLabel("\(item.label)、\(count)件")
        .accessibilityHint(filterOpen ? "この区分を表示" : "区分を選ぶ")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func filterLabel(_ item: ProtoFilter, count: Int, selected: Bool) -> some View {
        HStack(spacing: 6) {
            if selected && filterOpen {
                Image(systemName: "checkmark")
                    .font(.footnote.weight(.bold))
            } else if !filterOpen {
                Image(systemName: "line.3.horizontal.decrease")
                    .font(.footnote.weight(.bold))
            }
            Text(item.label)
                .font(.subheadline.weight(.semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            Text("\(count)")
                .font(.subheadline.weight(.bold))
                .monospacedDigit()
                .contentTransition(.numericText())
                .foregroundStyle(accent)
        }
        .padding(.horizontal, filterOpen ? 12 : 20)
        .frame(maxWidth: filterOpen ? .infinity : nil)
        .frame(height: height)
        .contentShape(Capsule())
    }

    private var tabDrops: some View {
        HStack(spacing: 0) {
            tabButton(.list, title: "課題", symbol: "drop.fill")
            tabButton(.calendar, title: "暦", symbol: "calendar")
        }
    }

    private func tabButton(_ value: PCTab, title: String, symbol: String) -> some View {
        let selected = tab == value
        return Button {
            onTab(value)
        } label: {
            VStack(spacing: 2) {
                Image(systemName: symbol)
                    .font(.body.weight(.semibold))
                    .symbolEffect(.bounce, value: reduceMotion ? false : selected)
                Text(title)
                    .font(.caption2.weight(.bold))
            }
            .foregroundStyle(selected ? accent : Color.primary)
            .frame(width: height + 8, height: height)
            .background {
                if selected {
                    Capsule()
                        .fill(accent.opacity(0.16))
                        .padding(4)
                        .matchedGeometryEffect(id: "tab", in: marker)
                }
            }
            .contentShape(Capsule())
        }
        .buttonStyle(PCPressStyle())
        .glassEffect(.regular.interactive(), in: Capsule())
        .glassEffectUnion(id: "tabs", namespace: glass)
        .glassEffectID(title, in: glass)
        .glassEffectTransition(glassShift)
        .accessibilityLabel(value == .list ? "課題一覧" : "カレンダー")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}
#endif
