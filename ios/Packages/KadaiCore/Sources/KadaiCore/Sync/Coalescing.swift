import Foundation

/// 同時に頼まれた処理を合流させる。実行中に来た頼みは捨てず、終わった後にもう 1 回だけ走らせて待つ。
@MainActor
public final class CoalescingRunner {
    private var task: Task<Void, Never>?
    /// 次の回の目印。nil は次の回がないこと
    private var queued: Bool?

    public nonisolated init() {}

    public var isRunning: Bool { task != nil }

    /// 実行中のものを待つだけ（次の回は頼まない）
    public func join() async {
        await task?.value
    }

    /// `flag` は「強い方」が勝つ（待っている頼みのどれかが true なら、次の回は true）
    public func run(flag: Bool, _ work: @escaping @MainActor (Bool) async -> Void) async {
        if let task {
            queued = (queued ?? false) || flag
            await task.value
            return
        }
        let started = Task { @MainActor in
            var current = flag
            while true {
                await work(current)
                guard let next = queued else { break }
                queued = nil
                current = next
            }
            task = nil
        }
        task = started
        await started.value
    }
}

/// 頼まれた順に 1 つずつ実行する（前の処理が await で止まっている間に、次が割り込まない）。
public actor SerialRunner {
    private var tail: Task<Void, Never>?

    public init() {}

    public func run(_ operation: @escaping @Sendable () async -> Void) async {
        let previous = tail
        let task = Task {
            await previous?.value
            await operation()
        }
        tail = task
        await task.value
    }
}
