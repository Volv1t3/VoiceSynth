import AppKit
import SwiftUI
import VoiceSynthCore

/// Opt-in web page and REST API. Off when the app starts, unless you ask otherwise.
struct SharingView: View {
    @Environment(AppModel.self) private var model
    @ViewState private var status: ShareStatus?
    @ViewState private var network = false
    @ViewState private var port = 8765
    @ViewState private var showToken = false
    @ViewState private var onStart = false

    private var running: Bool { status?.running == true }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Web page and REST API").font(.headline)
                    Text("Use the library, voices, speech and lip files from a browser, a script or an AI agent. This Mac does the generating.")
                        .font(.caption).foregroundStyle(.secondary)
                    Toggle("Let other computers on the network connect", isOn: $network).disabled(running)
                    if network {
                        Label("Traffic is not encrypted. Use a network you trust, or a VPN.", systemImage: "exclamationmark.triangle")
                            .font(.caption).foregroundStyle(.orange)
                    }
                    Toggle("Start sharing when VoiceSynth opens", isOn: Binding(get: { onStart }, set: { on in
                        onStart = on
                        Task { _ = await model.shareWhenOpening(on, network: network) }
                    }))
                    Text("A Windows PC that paired with this Mac stays linked while sharing is on: each side sees the other's game audio, voices and lip files.")
                        .font(.caption).foregroundStyle(.secondary)
                    if !model.linkedPC.isEmpty {
                        Label("Linked with \(model.linkedPC)", systemImage: "link").font(.caption).foregroundStyle(.green)
                    }
                    HStack {
                        Text("Port")
                        TextField("Port", value: $port, format: .number.grouping(.never))
                            .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 80).disabled(running)
                        Spacer()
                        Button(running ? "Stop Sharing" : "Start Sharing") { toggle() }
                            .buttonStyle(.borderedProminent).fixedSize().disabled(model.health == nil)
                    }
                }
                .card()
                if let status, status.running {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Open in a browser").font(.headline)
                        ForEach(status.urls, id: \.self) { address in
                            if let url = URL(string: address) { Link(address, destination: url) }
                        }
                        Divider()
                        Text("Access token").font(.headline)
                        HStack {
                            Text(showToken ? status.token : String(repeating: "\u{2022}", count: 24)).textSelection(.enabled).monospaced()
                            Spacer()
                            Button(showToken ? "Hide" : "Show") { showToken.toggle() }.fixedSize()
                            Button("Copy") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(status.token, forType: .string)
                            }.fixedSize()
                        }
                        Text("Command line from another computer:").font(.caption).foregroundStyle(.secondary)
                        Text("voicesynth --url \(status.urls.last ?? "") --token <token> voices")
                            .font(.caption.monospaced()).textSelection(.enabled)
                    }
                    .card()
                }
            }
            .padding(16)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .navigationTitle("Sharing")
        .task(id: model.health != nil) {
            guard model.health != nil, let current = await model.sharingStatus() else { return }
            status = current
            if current.running { network = current.network }
            onStart = (await model.toolSettings())?.shareOnStart ?? false
        }
    }

    private func toggle() {
        Task {
            status = running ? await model.stopSharing() : await model.startSharing(port: port, network: network)
            if onStart { _ = await model.shareWhenOpening(true, network: network) }
        }
    }
}
