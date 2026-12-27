import Foundation

/// 資料を開く時に、保存してある版を使うか取り直すかの判断。
public enum MaterialUpdatePolicy {
    public enum Action: Equatable, Sendable {
        /// 保存してある版をそのまま使う
        case useCopy
        /// 保存がないので、取ってから開く
        case download
        /// 保存してある版を出したまま、裏で取り直す
        case showCopyAndUpdate
        /// 保存してある版を出し、取り直すかは本人に任せる（従量制の回線の大きな本）
        case showCopyAndOffer
    }

    public static func action(hasCopy: Bool, outdated: Bool, force: Bool, holdsLargeDownloads: Bool) -> Action {
        guard hasCopy else { return .download }
        if force { return .showCopyAndUpdate }
        guard outdated else { return .useCopy }
        return holdsLargeDownloads ? .showCopyAndOffer : .showCopyAndUpdate
    }
}

/// 保存する前に、取ったファイルが壊れていないかを軽く確かめる。
public enum MaterialFileCheck {
    /// `expectedBytes` は、分かっている時だけ渡す（圧縮して送られた時の長さは使わない）。
    public static func isAcceptable(fileAt url: URL, isPDF: Bool, expectedBytes: Int64? = nil) -> Bool {
        let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
        let size = (attrs?[.size] as? NSNumber)?.int64Value ?? 0
        if size <= 0 { return false }
        if let expectedBytes, expectedBytes > 0, size != expectedBytes { return false }
        guard isPDF else { return true }
        guard let handle = try? FileHandle(forReadingFrom: url) else { return false }
        defer { try? handle.close() }
        // PDF の目印は、先頭から 1024 バイト以内にあればよい
        let head = (try? handle.read(upToCount: 1024)) ?? Data()
        return head.range(of: Data("%PDF-".utf8)) != nil
    }
}

/// 資料ごとに、最後に読んでいたページを覚える。
public struct ReadingPositionStore {
    private static let key = "materials.readingPositions"
    private let defaults: UserDefaults

    public init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    private var all: [String: Int] {
        defaults.dictionary(forKey: Self.key) as? [String: Int] ?? [:]
    }

    /// 覚えているページ（1 始まり）。1 ページ目や未読は nil
    public func page(for documentKey: String) -> Int? {
        all[documentKey]
    }

    public func save(_ page: Int, for documentKey: String) {
        var positions = all
        positions[documentKey] = page > 1 ? page : nil
        defaults.set(positions, forKey: Self.key)
    }

    public func removeAll() {
        defaults.removeObject(forKey: Self.key)
    }
}

/// PDF 内検索の結果の出し方。
public enum PDFSearchPlan {
    /// これ以上の一致は集めない
    public static let limit = 500

    /// 今のページ以降の最初の一致を選ぶ。後ろに無ければ先頭（`matchPages` はページ順）
    public static func startIndex(matchPages: [Int], currentPage: Int) -> Int {
        matchPages.firstIndex { $0 >= currentPage } ?? 0
    }

    public static func countText(active: Int, total: Int, truncated: Bool) -> String {
        truncated ? "\(active + 1)/\(total)件以上" : "\(active + 1)/\(total)"
    }
}
