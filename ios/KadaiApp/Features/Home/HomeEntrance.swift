import SwiftUI

@MainActor
@Observable
final class HomeEntrance {
    static let layoutWait = 0.06
    static let interval = 0.08
    static let duration = 0.7
    // List の行は枠の外が切れるので、下へのずれは小さくする
    static let offset = CGSize(width: 70, height: 24)
    static let scale: CGFloat = 0.9
    static let pulseScale: CGFloat = 1.45
    static let pulseDuration = 0.22
    static let curve = Animation.timingCurve(0.2, 0.9, 0.25, 1.08, duration: duration)

    // 別のタブやログイン画面で起動した時も、次に一覧を開いた時まで持ち越さない。
    private static var consumed = false
    private(set) var collecting = !HomeEntrance.consumed
    @ObservationIgnored private var positions: [UUID: (y: CGFloat, assignmentID: String?)] = [:]
    private(set) var delays: [UUID: Double] = [:]
    private(set) var pulseID: String?

    func record(_ id: UUID, y: CGFloat?, assignmentID: String? = nil) {
        if collecting { positions[id] = y.map { ($0, assignmentID) } }
    }

    func finish() {
        collecting = false
        positions.removeAll()
        delays.removeAll()
        pulseID = nil
    }

    func start(allowed: Bool, nearest: String?) async {
        defer { finish() }
        guard !Self.consumed else { return }
        Self.consumed = true
        guard allowed, collecting else { return }
        do {
            // 最初のレイアウトで画面に入ったものだけを、上から順に並べる。
            try await Task.sleep(for: .seconds(Self.layoutWait))
            guard collecting, !positions.isEmpty else { return }
            for (index, entry) in positions.sorted(by: { $0.value.y < $1.value.y }).enumerated() {
                delays[entry.key] = Double(index) * Self.interval
            }
            collecting = false
            let end = Self.duration + Double(delays.count - 1) * Self.interval
            try await Task.sleep(for: .seconds(end))
            guard let nearest, positions.values.contains(where: { $0.assignmentID == nearest }) else { return }
            withAnimation(.easeOut(duration: Self.pulseDuration)) { pulseID = nearest }
            try await Task.sleep(for: .seconds(Self.pulseDuration))
            withAnimation(.easeInOut(duration: Self.pulseDuration)) { pulseID = nil }
        } catch {
            // 途中で画面を離れても defer で通常表示に戻す。
        }
    }
}

struct HomeEntranceItem: ViewModifier {
    let entrance: HomeEntrance
    var assignmentID: String?
    @State private var id = UUID()

    func body(content: Content) -> some View {
        let waiting = entrance.collecting
        let delay = entrance.delays[id]
        content
            .scaleEffect(waiting ? HomeEntrance.scale : 1)
            .offset(waiting ? HomeEntrance.offset : .zero)
            .opacity(waiting ? 0 : 1)
            .animation(delay.map { HomeEntrance.curve.delay($0) }, value: waiting)
            .background {
                if waiting {
                    GeometryReader { proxy in
                        Color.clear.onAppear {
                            guard let bounds = proxy.bounds(of: .scrollView),
                                  bounds.intersects(CGRect(origin: .zero, size: proxy.size)) else { return }
                            entrance.record(id, y: -bounds.minY, assignmentID: assignmentID)
                        }
                    }
                }
            }
            .onDisappear { entrance.record(id, y: nil) }
    }
}
