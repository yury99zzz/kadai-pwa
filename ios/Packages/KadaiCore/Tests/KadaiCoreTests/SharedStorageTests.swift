import Foundation
import XCTest
@testable import KadaiCore

final class SharedStorageTests: XCTestCase {
    func testMainAppBundleIdentifierStripsAppexExtension() {
        XCTAssertEqual(
            SharedStorage.mainAppBundleIdentifier(
                bundleID: "jp.ac.nu.cit.kadai.app.widgets",
                bundlePathExtension: "appex"
            ),
            "jp.ac.nu.cit.kadai.app"
        )
        XCTAssertEqual(
            SharedStorage.mainAppBundleIdentifier(
                bundleID: "jp.ac.nu.cit.kadai.app",
                bundlePathExtension: "app"
            ),
            "jp.ac.nu.cit.kadai.app"
        )
    }

    func testCompressionRoundTripPreservesJapaneseText() throws {
        let original = Data(repeating: 0x41, count: 512) + Data("31356－第２回－Ｎｏ．１.pdf".utf8)
        let compressed = SharedStorage.compress(original)
        XCTAssertLessThan(compressed.count, original.count)
        let restored = try SharedStorage.decompress(compressed)
        XCTAssertEqual(restored, original)
    }

    func testCodableSnapshotStorageRoundTrip() throws {
        let storage = SharedStorage(service: "jp.ac.nu.cit.kadai.test.\(UUID().uuidString)", useKeychain: false)
        let now = Date(timeIntervalSince1970: 1_797_000_000)
        let snapshot = WidgetPreviewSnapshot.sample(now: now)

        try storage.setCompressedCodable(snapshot, forKey: SharedStorage.Keys.widgetSnapshot)
        let loaded = storage.getCompressedCodable(WidgetPreviewSnapshot.self, forKey: SharedStorage.Keys.widgetSnapshot)
        XCTAssertEqual(loaded, snapshot)

        storage.removeValue(forKey: SharedStorage.Keys.widgetSnapshot)
        XCTAssertNil(storage.getCompressedCodable(WidgetPreviewSnapshot.self, forKey: SharedStorage.Keys.widgetSnapshot))
    }
}
