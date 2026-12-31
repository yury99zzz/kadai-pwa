import SwiftUI
import QuartzCore

// 原因を調べるためのテスト版だけの道具。このブランチは取り込まない。

/// 切り替えの間のコマの遅れを測る。要素を 1 つずつ外して、どれが重いかを比べる。
/// 画面を描く側（レンダーサーバー）だけの遅れは、ここには出ない
@MainActor
@Observable
final class PerfProbe {
    static let shared = PerfProbe()

    enum Variant: String, CaseIterable {
        case now = "A 今のまま"
        case block = "B 箱ごと 横移動と透明"
        case noMotion = "E 動きなし"
        case rowsOnly = "F 箱は止めて行だけ"
        case fadeOnly = "G 箱の透明だけ"
        case moveOnly = "H 箱の横移動だけ"
    }

    struct Stat {
        var runs = 0
        var total = 0.0
        var worst = 0.0
    }

    var variant: Variant = .now
    private(set) var stats: [Variant: Stat] = [:]

    @ObservationIgnored private var link: CADisplayLink?
    @ObservationIgnored private var expected: CFTimeInterval = 0
    @ObservationIgnored private var end: CFTimeInterval = 0
    @ObservationIgnored private var total = 0.0
    @ObservationIgnored private var worst = 0.0
    @ObservationIgnored private var measuring: Variant = .now

    func begin() {
        link?.invalidate()
        measuring = variant
        expected = 0
        total = 0
        worst = 0
        end = CACurrentMediaTime() + 1.4
        let ticker = PerfTicker { [weak self] link in self?.tick(link) }
        let new = CADisplayLink(target: ticker, selector: #selector(PerfTicker.tick(_:)))
        new.preferredFrameRateRange = CAFrameRateRange(minimum: 80, maximum: 120, preferred: 120)
        new.add(to: .main, forMode: .common)
        link = new
    }

    private func tick(_ link: CADisplayLink) {
        if expected > 0 {
            let late = (link.timestamp - expected) * 1000
            if late > 4 {
                total += late
                worst = max(worst, late)
            }
        }
        expected = link.targetTimestamp
        guard link.timestamp >= end else { return }
        link.invalidate()
        self.link = nil
        var stat = stats[measuring] ?? Stat()
        stat.runs += 1
        stat.total += total
        stat.worst = max(stat.worst, worst)
        stats[measuring] = stat
    }
}

@MainActor
private final class PerfTicker: NSObject {
    let onTick: (CADisplayLink) -> Void
    init(onTick: @escaping (CADisplayLink) -> Void) { self.onTick = onTick }
    @objc func tick(_ link: CADisplayLink) { onTick(link) }
}

struct PerfPanel: View {
    var body: some View {
        @Bindable var probe = PerfProbe.shared
        VStack(alignment: .leading, spacing: 2) {
            Picker("試す形", selection: $probe.variant) {
                ForEach(PerfProbe.Variant.allCases, id: \.self) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.menu)
            ForEach(PerfProbe.Variant.allCases, id: \.self) { v in
                if let s = probe.stats[v] {
                    Text("\(String(v.rawValue.prefix(1)))：\(s.runs)回　遅れ平均 \(Int(s.total / Double(s.runs)))ms　最大 \(Int(s.worst))ms")
                }
            }
        }
        .font(.footnote.monospacedDigit())
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(8)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, 16)
    }
}
