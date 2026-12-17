// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "KadaiCore",
    platforms: [
        .iOS(.v17),
        .macOS(.v14)
    ],
    products: [
        .library(
            name: "KadaiCore",
            targets: ["KadaiCore"]
        )
    ],
    dependencies: [
        .package(url: "https://github.com/groue/GRDB.swift.git", from: "7.0.0")
    ],
    targets: [
        .target(
            name: "KadaiCore",
            dependencies: [
                .product(name: "GRDB", package: "GRDB.swift")
            ],
            path: "Sources/KadaiCore"
        ),
        .testTarget(
            name: "KadaiCoreTests",
            dependencies: ["KadaiCore"],
            path: "Tests/KadaiCoreTests",
            resources: [.copy("Fixtures")]
        )
    ]
)
