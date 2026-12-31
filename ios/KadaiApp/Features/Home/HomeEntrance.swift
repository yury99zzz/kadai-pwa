import SwiftUI

@MainActor
@Observable
final class HomeEntrance {
    // 絞り込みの切り替え時だけ、新しい行とその下地を同じ側に待機させる。
    var filterOffset: CGFloat = 0

    static let dataWaitLimit = 1.5
    static let layoutWait = 0.25
    static let interval = 0.08
    static let duration = 0.7
    static let maxDelay = 0.8
    // List の行は枠の外が切れるので、下へのずれは小さくする
    static let offset = CGSize(width: 70, height: 24)
    static let scale: CGFloat = 0.9
    static let pulseScale: CGFloat = 1.45
    static let pulseDuration = 0.22
    static let curve = Animation.timingCurve(0.2, 0.9, 0.25, 1.08, duration: duration)

    // 別のタブやログイン画面で起動した時も、次に一覧を開いた時まで持ち越さない。
    private static var consumed = false
    /// true の間だけ、一覧の見出しと行を右下に隠しておく
    private(set) var waiting: Bool

    init(forFilter: Bool = false) {
        waiting = !forFilter && !Self.consumed
    }

    private(set) var pulseID: String?
    /// 画面の操作などで打ち切られたら、残り時間の拡大もしない
    @ObservationIgnored private var cancelled = false

    /// 連続で選んだ時は呼び出し元の task(id:) が前の切り替えを取り消す。
    func slide<Choice: Equatable>(
        from current: Choice, to next: Choice, order: [Choice], exit: Binding<CGFloat>,
        replace: () -> Bool
    ) async {
        guard !Task.isCancelled else { return }
        finish()
        let direction: CGFloat = (order.firstIndex(of: next) ?? 0) > (order.firstIndex(of: current) ?? 0) ? 1 : -1
        withAnimation(.linear(duration: 0.15)) { exit.wrappedValue = -60 * direction }
        do {
            try await Task.sleep(for: .milliseconds(150))
            guard replace() else { return }
            exit.wrappedValue = 0
            filterOffset = 90 * direction
            // 新しい行が配置されてから表示する。
            try await Task.sleep(for: .milliseconds(32))
            filterOffset = 0
        } catch {}
    }

    func finish() {
        cancelled = true
        // 同じ値でも書くと、読んでいる画面が組み直される
        if waiting { waiting = false }
        if pulseID != nil { pulseID = nil }
    }

    func start(allowed: Bool, hasData: () -> Bool, nearest: () -> String?) async {
        // どの経路で抜けても、行が隠れたままにならないようにする
        defer { waiting = false }
        guard !Self.consumed else { return }
        Self.consumed = true
        guard allowed, !cancelled else { return }
        do {
            var waited = 0.0
            while !hasData(), waited < Self.dataWaitLimit {
                try await Task.sleep(for: .seconds(0.05))
                waited += 0.05
            }
            // 起動画面が消えて、行が並び終わってから動かし始める
            try await Task.sleep(for: .seconds(Self.layoutWait))
            guard !cancelled, hasData() else { return }
            waiting = false
            try await Task.sleep(for: .seconds(Self.maxDelay + Self.duration))
            guard !cancelled, let id = nearest() else { return }
            withAnimation(.easeOut(duration: Self.pulseDuration)) { pulseID = id }
            try await Task.sleep(for: .seconds(Self.pulseDuration))
            withAnimation(.easeInOut(duration: Self.pulseDuration)) { pulseID = nil }
        } catch {
            pulseID = nil
        }
    }
}

struct HomeEntranceItem: ViewModifier {
    let entrance: HomeEntrance
    var isBackground = false
    /// 画面の上からの位置。上にあるものほど早く動かす
    @State private var top: CGFloat = 0

    func body(content: Content) -> some View {
        let waiting = entrance.waiting
        let variant = PerfProbe.shared.variant
        let shift = isBackground && variant == .noBackground ? 0 : entrance.filterOffset
        let unmeasured = variant == .noMeasure
        let stagger = min(8, max(0, Double(top - 120) / 70).rounded()) * 0.07
        // 約 70pt を 1 段として、段ごとに遅らせる
        let delay = min(max(0, Double(top - 120) / 70) * HomeEntrance.interval, HomeEntrance.maxDelay)
        content
            .scaleEffect(waiting ? HomeEntrance.scale : 1)
            .offset(waiting ? HomeEntrance.offset : .zero)
            .opacity(waiting ? 0 : 1)
            .animation(HomeEntrance.curve.delay(delay), value: waiting)
            .offset(x: shift)
            .opacity(shift == 0 ? 1 : 0)
            .animation(shift == 0 ? HomeMotion.spring(0.46).delay(stagger) : nil, value: shift)
            // 位置は、ずらす前の枠で測る。動き出した後は測らない（スクロールのたびに描き直さないため）
            .onGeometryChange(for: CGFloat?.self) { proxy in
                (waiting || shift != 0) && !unmeasured ? proxy.frame(in: .global).minY : nil
            } action: { new in
                if let new { top = new }
            }
    }
}

/// 行の下地。区切り線も下地に描いて、起動の時は一緒に滑り込ませる。
/// 標準の区切り線は、行が着く前の場所に先に出てしまうので使わない
struct EntranceRowBackground<Fill: View>: View {
    let entrance: HomeEntrance
    /// 線を引く辺。引かない行は nil
    let line: VerticalAlignment?
    /// 線の左の余白。文字の始まる位置に合わせる
    var leading: CGFloat = 20
    @ViewBuilder var fill: Fill

    var body: some View {
        fill
            .overlay(alignment: Alignment(horizontal: .center, vertical: line ?? .bottom)) {
                if line != nil {
                    // 太さは標準の区切り線と同じ 1pt
                    Theme.line.frame(height: 1).padding(.leading, leading).padding(.trailing, 20)
                }
            }
            .modifier(HomeEntranceItem(entrance: entrance, isBackground: true))
    }
}

extension View {
    /// 一覧の行を、白い下地と区切り線ごと滑り込ませる
    func entranceRow(_ entrance: HomeEntrance, line: VerticalAlignment? = nil) -> some View {
        modifier(HomeEntranceItem(entrance: entrance))
            .listRowBackground(EntranceRowBackground(entrance: entrance, line: line) { Theme.card })
            .listRowSeparator(.hidden)
    }
}
