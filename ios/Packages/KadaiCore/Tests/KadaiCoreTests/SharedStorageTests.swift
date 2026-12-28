import Foundation
import XCTest
@testable import KadaiCore

final class SharedStorageTests: XCTestCase {
    func testDemoSessionIsLocalToItsStore() throws {
        let name = UUID().uuidString
        let first = SessionStore(storage: SharedStorage(service: name, useKeychain: false))
        let second = SessionStore(storage: SharedStorage(service: name, useKeychain: false))
        try first.save(token: "demo", serverURL: XCTUnwrap(URL(string: "https://demo.invalid")))
        XCTAssertTrue(first.isLoggedIn)
        XCTAssertFalse(second.isLoggedIn)
        first.clearToken()
        XCTAssertFalse(first.isLoggedIn)
    }

    func testMainAppBundleIdentifierStripsAppexExtension() {
        XCTAssertEqual(
            SharedStorage.mainAppBundleIdentifier(
                bundleID: "com.yury99zzz.kadai.widgets",
                bundlePathExtension: "appex"
            ),
            "com.yury99zzz.kadai"
        )
        XCTAssertEqual(
            SharedStorage.mainAppBundleIdentifier(
                bundleID: "com.yury99zzz.kadai",
                bundlePathExtension: "app"
            ),
            "com.yury99zzz.kadai"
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
        let storage = SharedStorage(service: "com.yury99zzz.kadai.test.\(UUID().uuidString)", useKeychain: false)
        let sample = Sample(title: "第０８回授業内演習", at: Date(timeIntervalSince1970: 1_797_000_000))

        try storage.setCompressedCodable(sample, forKey: "test_codable")
        XCTAssertEqual(storage.getCompressedCodable(Sample.self, forKey: "test_codable"), sample)

        storage.removeValue(forKey: "test_codable")
        XCTAssertNil(storage.getCompressedCodable(Sample.self, forKey: "test_codable"))
    }
}
