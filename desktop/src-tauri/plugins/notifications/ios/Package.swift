// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "tauri-plugin-kollab-notifications",
    platforms: [.iOS(.v17)],
    products: [.library(name: "tauri-plugin-kollab-notifications", type: .static, targets: ["KollabNotifications"])],
    dependencies: [.package(name: "Tauri", path: "../.tauri/tauri-api")],
    targets: [.target(name: "KollabNotifications", dependencies: [.byName(name: "Tauri")], path: "Sources")]
)
