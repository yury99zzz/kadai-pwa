#if DEBUG
import SwiftUI

/// デザイン比較の試作の入口。DEBUG ビルドで、起動の引数に `-kadai-proto` を付けた時だけ出る。
///
///     xcrun simctl launch --terminate-running-process booted <bundle id> \
///         -kadai-demo 1 -kadai-proto C -kadai-proto-screen detail -kadai-proto-chrome NO
///
/// - `-kadai-proto`：A〜E。ほかの値（menu など）は、案を選ぶ一覧
/// - `-kadai-proto-screen`：list / detail / calendar（最初に開く画面）
/// - `-kadai-proto-scheme`：light / dark（省くと端末の設定）
/// - `-kadai-proto-chrome NO`：切り替えのボタンを隠す（撮影用）
/// - `-kadai-proto-autoplay YES`：決まった順の操作を自動で流す（動画の撮影用）
enum ProtoLaunch {
    static var variant: String? { UserDefaults.standard.string(forKey: "kadai-proto") }
    static var screen: ProtoScreen {
        UserDefaults.standard.string(forKey: "kadai-proto-screen").flatMap(ProtoScreen.init) ?? .list
    }
    static var scheme: ColorScheme? {
        switch UserDefaults.standard.string(forKey: "kadai-proto-scheme") {
        case "light": return .light
        case "dark": return .dark
        default: return nil
        }
    }
    static var showsChrome: Bool { UserDefaults.standard.object(forKey: "kadai-proto-chrome") == nil || UserDefaults.standard.bool(forKey: "kadai-proto-chrome") }
    static var autoplay: Bool { UserDefaults.standard.bool(forKey: "kadai-proto-autoplay") }
}

enum ProtoVariant: String, CaseIterable, Identifiable {
    case a = "A", b = "B", c = "C", d = "D", e = "E"

    var id: String { rawValue }
    var theme: String {
        switch self {
        case .a: return "Apple 純正の洗練"
        case .b: return "高級ミニマル"
        case .c: return "Liquid Glass"
        case .d: return "モーションとジェスチャー"
        case .e: return "独創"
        }
    }
}

struct ProtoRootView: View {
    @State private var store = ProtoStore()
    @State private var variant = ProtoLaunch.variant.flatMap { ProtoVariant(rawValue: $0.uppercased()) }
    @State private var screen = ProtoLaunch.screen
    @State private var scheme = ProtoLaunch.scheme
    /// 案や見本を入れ替える時に、画面を作り直すための番号
    @State private var generation = 0
    @State private var chromeOffset = CGSize.zero
    @GestureState private var chromeDrag = CGSize.zero

    var body: some View {
        Group {
            if let variant {
                content(variant)
                    .id("\(variant.rawValue)-\(generation)")
                    .overlay(alignment: .topTrailing) {
                        if ProtoLaunch.showsChrome { chrome(variant) }
                    }
            } else {
                launcher
            }
        }
        .preferredColorScheme(scheme)
        .task(id: generation) {
            if ProtoLaunch.autoplay { await play() }
        }
    }

    @ViewBuilder
    private func content(_ v: ProtoVariant) -> some View {
        switch v {
        case .a: ProtoAView(store: store, start: screen)
        case .b: ProtoBView(store: store, start: screen)
        case .c: ProtoCView(store: store, start: screen)
        case .d: ProtoDView(store: store, start: screen)
        case .e: ProtoEView(store: store, start: screen)
        }
    }

    private var launcher: some View {
        NavigationStack {
            List(ProtoVariant.allCases) { v in
                Button {
                    open(v)
                } label: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("案 \(v.rawValue)").font(.headline)
                        Text(v.theme).font(.subheadline).foregroundStyle(.secondary)
                    }
                    .padding(.vertical, 4)
                }
                .tint(.primary)
            }
            .navigationTitle("デザイン比較")
        }
    }

    /// 案の切り替え。邪魔な時は指で動かせる
    private func chrome(_ v: ProtoVariant) -> some View {
        Menu {
            ForEach(ProtoVariant.allCases) { other in
                Button("案 \(other.rawValue)　\(other.theme)") { open(other) }
            }
            Divider()
            Button("ライト") { scheme = .light }
            Button("ダーク") { scheme = .dark }
            Button("端末に合わせる") { scheme = nil }
            Divider()
            Button("見本を元に戻す") {
                store.reset()
                generation += 1
            }
            Button("一覧へ") { variant = nil }
        } label: {
            Text(v.rawValue)
                .font(.footnote.weight(.bold))
                .frame(width: 32, height: 32)
                .glassEffect(.regular.interactive(), in: Circle())
        }
        .padding(.trailing, 4)
        .padding(.top, 96)
        .offset(x: chromeOffset.width + chromeDrag.width, y: chromeOffset.height + chromeDrag.height)
        .simultaneousGesture(
            DragGesture(minimumDistance: 8)
                .updating($chromeDrag) { value, state, _ in state = value.translation }
                .onEnded { value in
                    chromeOffset.width += value.translation.width
                    chromeOffset.height += value.translation.height
                }
        )
        .accessibilityLabel("デザイン案を切り替える")
    }

    private func open(_ v: ProtoVariant) {
        store.reset()
        screen = .list
        variant = v
        generation += 1
    }

    /// 動画の撮影用の決まった操作（どの案にも同じものを送る）
    private func play() async {
        let script: [(seconds: Double, action: ProtoAction)] = [
            (2.0, .scroll(toBottom: true)),
            (1.5, .scroll(toBottom: false)),
            (1.5, .openDetail("assignment:1")),
            (2.0, .scroll(toBottom: true)),
            (1.5, .scroll(toBottom: false)),
            (1.2, .closeDetail),
            (1.8, .toggleDone("assignment:2")),
            (2.0, .setFilter(.done)),
            (1.8, .setFilter(.pending)),
            (1.5, .showCalendar),
            (2.0, .selectDay(1)),
            (1.2, .selectDay(2)),
            (1.2, .selectDay(9)),
            (1.5, .selectDay(0)),
            (1.5, .showList),
        ]
        var serial = 0
        for step in script {
            try? await Task.sleep(for: .seconds(step.seconds))
            if Task.isCancelled { return }
            serial += 1
            store.command = ProtoCommand(serial: serial, action: step.action)
        }
    }
}
#endif
