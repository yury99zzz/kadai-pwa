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
    targets: [
        .target(
            name: "KadaiCore",
            path: "Sources/KadaiCore"
        ),
        .testTarget(
            name: "KadaiCoreTests",
            dependencies: ["KadaiCore"],
            path: "Tests/KadaiCoreTests"
        )
    ]
)
