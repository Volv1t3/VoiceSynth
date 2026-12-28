import SwiftUI
import VoiceSynthCore

struct SettingsView: View {
    var body: some View {
        TabView {
            BreakdownSettings().tabItem { Label("Breakdown", systemImage: "scissors") }
            GenerationSettingsView().tabItem { Label("Generation", systemImage: "waveform") }
            PronunciationSettings().tabItem { Label("Pronunciation", systemImage: "character.book.closed") }
        }
        .frame(width: 520, height: 400)
    }
}

private struct BreakdownSettings: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        Form {
            Section {
                Stepper("At most \(model.project.planner.maxWords) words per segment",
                        value: $model.project.planner.maxWords, in: 8...60)
                Toggle("One sentence per segment", isOn: $model.project.planner.onePerSentence)
            }
            Section("Default pauses (ms)") {
                pause("End of sentence", $model.project.planner.sentencePause)
                pause("Trailing off (...)", $model.project.planner.ellipsisPause)
                pause("Clause break ( ; : \u{2014} )", $model.project.planner.clausePause)
                pause("Comma", $model.project.planner.commaPause)
                pause("Split mid-phrase", $model.project.planner.midPhrasePause)
                pause("New paragraph", $model.project.planner.paragraphPause)
            }
        }
        .formStyle(.grouped)
        .onChange(of: model.project.planner) { model.scheduleSave() }
    }

    private func pause(_ label: String, _ value: Binding<Int>) -> some View {
        Stepper("\(label): \(value.wrappedValue)", value: value, in: 0...3000, step: 20)
    }
}

private struct GenerationSettingsView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        Form {
            Section {
                Stepper("Caramel candidates per take: \(model.project.generation.bestOf)",
                        value: $model.project.generation.bestOf, in: 1...4)
            } footer: {
                Text("Caramel makes this many at once and keeps the cleanest sounding one.")
            }
            Section {
                Toggle("Check every word", isOn: $model.project.generation.checkWords)
                    .disabled(model.health?.whisper != true)
                Stepper("Up to \(model.project.generation.maxAttempts) attempts",
                        value: $model.project.generation.maxAttempts, in: 1...8)
                    .disabled(!model.project.generation.checkWords)
            } footer: {
                Text("Listens to each take with a speech recognizer and tries again when words are missing or wrong.")
            }
        }
        .formStyle(.grouped)
        .onChange(of: model.project.generation) { model.scheduleSave() }
    }
}

private struct PronunciationSettings: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading) {
            Text("Say names and codes the way you want. Used the next time a line is broken down.")
                .font(.caption).foregroundStyle(.secondary)
            List {
                ForEach($model.project.pronunciations) { $entry in
                    HStack {
                        TextField("Written", text: $entry.written)
                        Image(systemName: "arrow.right").foregroundStyle(.secondary)
                        TextField("Spoken", text: $entry.spoken)
                        Button { model.project.pronunciations.removeAll { $0.id == entry.id } } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.borderless)
                            .accessibilityLabel("Remove \(entry.written)")
                    }
                }
            }
            Button("Add Entry") { model.project.pronunciations.append(Pronunciation(written: "", spoken: "")) }
        }
        .padding()
        .onChange(of: model.project.pronunciations) { model.scheduleSave() }
    }
}
