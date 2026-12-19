// swift-tools-version: 6.2

import PackageDescription

let package = Package(
  name: "kite",
  platforms: [
    .macOS(.v13)
  ],
  targets: [
    .executableTarget(
      name: "kite",
      dependencies: [
        "CMemory"
      ]
    ),
    .target(name: "CMemory"),
  ],
  swiftLanguageModes: [.v5]
)
