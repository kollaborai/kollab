// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "KollabSeal",
    platforms: [.macOS(.v13), .iOS(.v17)],
    products: [.library(name: "KollabSeal", targets: ["KollabSeal"])],
    targets: [
        .target(name: "KollabSeal"),
        .testTarget(name: "KollabSealTests", dependencies: ["KollabSeal"]),
    ]
)
