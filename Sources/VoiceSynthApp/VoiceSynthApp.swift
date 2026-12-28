import AppKit
import SwiftUI
import VoiceSynthCore

@main
struct VoiceSynthApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @ViewState private var model = AppModel(configuration: Launch.configuration)
    @ViewState private var player = Player()

    var body: some Scene {
        WindowGroup("VoiceSynth") {
            ContentView()
                .environment(model)
                .environment(player)
                .frame(minWidth: 960, minHeight: 620)
                .task {
                    delegate.model = model
                    await model.startEngine()
                }
        }
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("New Line") { model.addLine() }.keyboardShortcut("n")
            }
        }
        Settings {
            SettingsView().environment(model)
        }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    var model: AppModel?

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Needed for a window and menu bar when started with `swift run`.
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) {
        model?.saveNow()
        model?.stopEngine()
    }
}

enum Launch {
    /// The engine folder: an environment override, then the path that
    /// make-app.sh stored in Info.plist, then this source checkout.
    static var configuration: EngineConfiguration {
        let env = ProcessInfo.processInfo.environment
        let checkout = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("engine").path
        let engine = env["VOICESYNTH_ENGINE"]
            ?? Bundle.main.object(forInfoDictionaryKey: "VoiceSynthEngineDirectory") as? String
            ?? checkout
        let data = env["VOICESYNTH_DATA"].map { URL(fileURLWithPath: $0) }
            ?? URL.applicationSupportDirectory.appendingPathComponent("VoiceSynth")
        return EngineConfiguration(engineDirectory: URL(fileURLWithPath: engine), dataDirectory: data,
                                   demo: env["VOICESYNTH_DEMO"] == "1")
    }
}
