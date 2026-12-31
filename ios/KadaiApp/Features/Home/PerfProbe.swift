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
        var totals: [Double] = []
        var worsts: [Double] = []

        static func median(_ values: [Double]) -> Double {
            let sorted = values.sorted()
            guard !sorted.isEmpty else { return 0 }
            return (sorted[(sorted.count - 1) / 2] + sorted[sorted.count / 2]) / 2
        }
    }

    var variant: Variant = .now
    private(set) var stats: [Variant: Stat] = [:]
    /// 自動で測っている間の進み具合。測っていなければ nil
    private(set) var progress: String?

    @ObservationIgnored private var link: CADisplayLink?
    @ObservationIgnored private var expected: CFTimeInterval = 0
    @ObservationIgnored private var end: CFTimeInterval = 0
    @ObservationIgnored private var total = 0.0
    @ObservationIgnored private var worst = 0.0
    @ObservationIgnored private var measuring: Variant = .now

    /// 形を順に混ぜながら、自動で何度も切り替える。`select` は「提出済みか」を受けて切り替える
    func runAll(select: (Bool) -> Void) async {
        guard progress == nil else { return }
        stats = [:]
        let rounds = 6
        let all = Variant.allCases
        do {
            // 起動直後の処理や初回の描画で、最初に測る形が損をしないように、記録しない慣らしを入れる
            progress = "慣らし中　触らないでください"
            for _ in 0..<2 {
                select(true)
                try await Task.sleep(for: .seconds(1.8))
                select(false)
                try await Task.sleep(for: .seconds(1.8))
            }
            stats = [:]
            for round in 0..<rounds {
                // 同じ順番の偏りが出ないように、毎回ずらす
                for i in all.indices {
                    variant = all[(i + round) % all.count]
                    progress = "測定中 \(round * all.count + i + 1)/\(rounds * all.count)　触らないでください"
                    try await Task.sleep(for: .seconds(0.4))
                    select(true)
                    try await Task.sleep(for: .seconds(1.8))
                    select(false)
                    try await Task.sleep(for: .seconds(1.8))
                }
            }
        } catch {}
        variant = .now
        progress = nil
    }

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
        stat.totals.append(total)
        stat.worsts.append(worst)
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
    let run: () async -> Void

    var body: some View {
        @Bindable var probe = PerfProbe.shared
        VStack(alignment: .leading, spacing: 2) {
            if let progress = probe.progress {
                Text(progress)
            } else {
                Button("自動で測る（約2分半）") { Task { await run() } }
                    .buttonStyle(.borderedProminent)
            }
            ForEach(PerfProbe.Variant.allCases, id: \.self) { v in
                if let s = probe.stats[v] {
                    Text("\(String(v.rawValue.prefix(1)))：\(s.totals.count)回　遅れ \(Int(PerfProbe.Stat.median(s.totals)))ms　最大 \(Int(PerfProbe.Stat.median(s.worsts)))ms")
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
