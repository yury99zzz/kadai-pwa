import Foundation
import Network

enum MaterialNetwork {
    nonisolated static func onUnmeteredNetwork() async -> Bool {
        await withCheckedContinuation { done in
            let monitor = NWPathMonitor()
            monitor.pathUpdateHandler = { @Sendable path in
                monitor.pathUpdateHandler = nil
                monitor.cancel()
                done.resume(returning: path.status == .satisfied && !path.isExpensive && !path.isConstrained)
            }
            monitor.start(queue: DispatchQueue(label: "kadai.network"))
        }
    }
}
