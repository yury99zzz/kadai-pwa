import XCTest
@testable import KadaiCore

final class CoalescingTests: XCTestCase {
    /// 実行中に来た頼みは、終わった後にまとめて 1 回だけ走る。強い方の指定が残る
    @MainActor
    func testRequestsDuringRunAreMergedIntoOneMoreRun() async {
        let runner = CoalescingRunner()
        let gate = AsyncGate()
        var flags: [Bool] = []
        let work: @MainActor (Bool) async -> Void = { flag in
            flags.append(flag)
            if flags.count == 1 { await gate.wait() }
        }

        let first = Task { @MainActor in await runner.run(flag: false, work) }
        for _ in 0..<2000 where flags.isEmpty { await Task.yield() }
        let second = Task { @MainActor in await runner.run(flag: true, work) }
        let third = Task { @MainActor in await runner.run(flag: false, work) }
        for _ in 0..<200 { await Task.yield() }
        XCTAssertEqual(flags, [false])

        gate.open()
        await first.value
        await second.value
        await third.value
        XCTAssertEqual(flags, [false, true])
        XCTAssertFalse(runner.isRunning)
    }

    func testSerialRunnerDoesNotInterleave() async {
        let runner = SerialRunner()
        let gate = AsyncGate()
        let log = Log()

        let first = Task {
            await runner.run {
                log.add("a-start")
                await gate.wait()
                log.add("a-end")
            }
        }
        for _ in 0..<2000 where log.items.isEmpty { await Task.yield() }
        let second = Task { await runner.run { log.add("b") } }
        for _ in 0..<200 { await Task.yield() }

        gate.open()
        await first.value
        await second.value
        XCTAssertEqual(log.items, ["a-start", "a-end", "b"])
    }
}

private final class Log: @unchecked Sendable {
    private let lock = NSLock()
    private var values: [String] = []

    var items: [String] {
        lock.lock()
        defer { lock.unlock() }
        return values
    }

    func add(_ value: String) {
        lock.lock()
        values.append(value)
        lock.unlock()
    }
}
