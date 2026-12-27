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

    private struct Sample: Codable, Equatable {
        var title: String
        var at: Date
    }

    func testCodableSnapshotStorageRoundTrip() throws {
        let storage = SharedStorage(service: "jp.ac.nu.cit.kadai.test.\(UUID().uuidString)", useKeychain: false)
        let sample = Sample(title: "第０８回授業内演習", at: Date(timeIntervalSince1970: 1_797_000_000))

        try storage.setCompressedCodable(sample, forKey: "test_codable")
        XCTAssertEqual(storage.getCompressedCodable(Sample.self, forKey: "test_codable"), sample)

        storage.removeValue(forKey: "test_codable")
        XCTAssertNil(storage.getCompressedCodable(Sample.self, forKey: "test_codable"))
    }
}
