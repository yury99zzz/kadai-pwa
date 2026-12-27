import CoreSpotlight
import Foundation
import KadaiCore
import UniformTypeIdentifiers

/// iPhone の検索に、未提出の課題を載せる。提出済み・ミュート・ログアウトで消す。権限は増えない。
enum SpotlightIndex {
    private static let domain = "assignment"
    /// 入れ替えは 1 つずつ。古い一覧で始めた処理が、後から入れ直さないようにする
    private static let queue = SerialRunner()
    /// 最後に載せた内容（queue の中だけで読み書きする）。起動直後は nil で、必ず入れ直す
    nonisolated(unsafe) private static var indexed: [SpotlightEntry]?

    static func update(_ assignments: [LocalAssignment]) async {
        #if DEBUG
        if DemoMode.isOn { return }
        #endif
        await queue.run {
            // ログアウトの後に、実行中だった同期が入れ直さないようにする
            let loggedIn = AppServices.shared.session.isLoggedIn
            await replace(with: loggedIn ? SpotlightPlan.entries(assignments) : [])
        }
    }

    static func clear() async {
        await update([])
    }

    private static func replace(with entries: [SpotlightEntry]) async {
        guard entries != indexed else { return }
        let index = CSSearchableIndex.default()
        do {
            try await index.deleteSearchableItems(withDomainIdentifiers: [domain])
            if !entries.isEmpty { try await index.indexSearchableItems(entries.map { item($0) }) }
            indexed = entries
        } catch {
            // 次の更新でやり直す
            indexed = nil
        }
    }

    private static func item(_ entry: SpotlightEntry) -> CSSearchableItem {
        let attributes = CSSearchableItemAttributeSet(contentType: .text)
        attributes.title = entry.title
        attributes.displayName = entry.title
        attributes.contentDescription = entry.detail
        attributes.keywords = entry.keywords
        return CSSearchableItem(uniqueIdentifier: entry.id, domainIdentifier: domain, attributeSet: attributes)
    }
}
