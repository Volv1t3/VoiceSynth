// swift-tools-version: 5.10
import Foundation
import PackageDescription

// With the Command Line Tools alone (no Xcode), the Swift Testing macro plugin
// sits in a folder the compiler doesn't search by itself.
let testingPlugins = "/Library/Developer/CommandLineTools/usr/lib/swift/host/plugins/testing"
let testFlags: [SwiftSetting] = FileManager.default.fileExists(atPath: testingPlugins)
    ? [.unsafeFlags(["-plugin-path", testingPlugins])] : []

var targets: [Target] = [
    .target(name: "VoiceSynthCore"),
    .testTarget(name: "VoiceSynthCoreTests", dependencies: ["VoiceSynthCore"], swiftSettings: testFlags),
]
var products: [Product] = [
    .library(name: "VoiceSynthCore", targets: ["VoiceSynthCore"]),
]

#if os(macOS)
targets.append(.executableTarget(name: "VoiceSynthApp", dependencies: ["VoiceSynthCore"]))
products.append(.executable(name: "VoiceSynthApp", targets: ["VoiceSynthApp"]))
#endif

let package = Package(
    name: "VoiceSynth",
    platforms: [.macOS(.v14)],
    products: products,
    targets: targets
)
