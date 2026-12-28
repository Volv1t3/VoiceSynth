import SwiftUI
import VoiceSynthCore

struct SegmentList: View {
    @Environment(AppModel.self) private var model
    let line: DialogueLine

    var body: some View {
        if line.segments.isEmpty {
            ContentUnavailableView("No segments yet", systemImage: "scissors",
                                   description: Text("Write the line above, then choose Break Down."))
        } else {
            ScrollView {
                LazyVStack(spacing: 0) {
                    ForEach(line.segments) { segment in
                        SegmentRow(line: line, segment: segment)
                        if segment.id != line.segments.last?.id { PauseRow(segment: segment) }
                    }
                }
                .padding(16)
            }
        }
    }
}

private struct SegmentRow: View {
    @Environment(AppModel.self) private var model
    @Environment(Player.self) private var player
    let line: DialogueLine
    let segment: Segment

    private var busy: Bool { model.busySegments.contains(segment.id) }

    private func bind<V>(_ path: WritableKeyPath<Segment, V>) -> Binding<V> {
        Binding(get: { segment[keyPath: path] },
                set: { new in model.updateSegment(segment.id) { $0[keyPath: path] = new } })
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField("Spoken text", text: bind(\.text), axis: .vertical)
                .textFieldStyle(.plain)
                .font(.body)
                .lineLimit(1...8)
            HStack(spacing: 12) {
                wordBadge
                Picker("Tone", selection: bind(\.tone)) {
                    ForEach(Tone.allCases) { Text($0.label).tag($0) }
                }
                .labelsHidden()
                .frame(width: 110)
                if model.voice(line.voiceID)?.isCaramel == false {
                    TextField("Direction, e.g. weary, half whispering", text: bind(\.direction))
                        .textFieldStyle(.roundedBorder)
                        .frame(maxWidth: 260)
                        .help("VoxCPM2 follows free-form directions. Caramel only knows its six tones.")
                }
                Spacer(minLength: 0)
                takeControls
            }
            .controlSize(.small)
            if let take = segment.selectedTake, let rate = take.errorRate, rate > model.project.generation.acceptableErrorRate {
                Label("The checker heard: \(take.heard ?? "")", systemImage: "ear.trianglebadge.exclamationmark")
                    .font(.caption).foregroundStyle(.orange).textSelection(.enabled)
            }
        }
        .card()
        .contextMenu {
            Button("Merge With Next") { model.updateLine(line.id) { $0.mergeWithNext(segment.id) } }
                .disabled(segment.id == line.segments.last?.id)
            Button("Delete Segment", role: .destructive) {
                model.updateLine(line.id) { $0.segments.removeAll { $0.id == segment.id } }
            }
        }
    }

    private var wordBadge: some View {
        let limit = model.project.planner.maxWords
        let over = segment.wordCount > limit
        return Text("\(segment.wordCount) / \(limit) words")
            .font(.caption.monospacedDigit())
            .foregroundStyle(over ? .red : .secondary)
            .fixedSize()
            .help(over ? "Long text raises the error rate. Split this segment." : "Within the length Caramel handles well")
    }

    @ViewBuilder private var takeControls: some View {
        if segment.takes.count > 1 {
            Picker("Take", selection: bind(\.selectedTakeID)) {
                ForEach(Array(segment.takes.enumerated()), id: \.element.id) { i, take in
                    Text("Take \(i + 1)").tag(Optional(take.id))
                }
            }
            .labelsHidden()
            .frame(width: 90)
        }
        if let take = segment.selectedTake {
            if !segment.isCurrent(voiceID: line.voiceID) {
                Text("Out of date").font(.caption).foregroundStyle(.orange).fixedSize()
            }
            Button { player.toggle(take.path) } label: {
                Image(systemName: player.playingPath == take.path ? "stop.fill" : "play.fill")
            }
            .accessibilityLabel("Play take")
            Text("\(take.duration, format: .number.precision(.fractionLength(1))) s")
                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        }
        if busy {
            ProgressView().controlSize(.small)
        } else {
            Button(segment.selectedTake == nil ? "Generate" : "New Take") {
                Task { await model.generateSegment(segment.id, in: line.id) }
            }
            .disabled(model.health == nil || segment.text.isEmpty)
            .fixedSize()
        }
    }
}

/// The silence between two segments.
private struct PauseRow: View {
    @Environment(AppModel.self) private var model
    let segment: Segment

    private var pause: Binding<Double> {
        Binding(get: { Double(segment.pauseAfterMs) },
                set: { new in model.updateSegment(segment.id) { $0.pauseAfterMs = Int(new) } })
    }

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "pause").foregroundStyle(.tertiary)
            Slider(value: pause, in: 0...2000, step: 10).frame(maxWidth: 220)
            Text("\(segment.pauseAfterMs) ms").font(.caption.monospacedDigit()).frame(width: 60, alignment: .trailing).fixedSize()
            if segment.pauseIsCustom {
                Button("Reset") { model.updateSegment(segment.id) { $0.pauseAfterMs = $0.plannedPauseMs } }
                    .buttonStyle(.link)
            } else {
                Text(segment.pauseReason.label).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
        }
        .controlSize(.small)
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }
}

extension PauseReason {
    var label: String {
        switch self {
        case .sentence: "end of sentence"
        case .ellipsis: "trailing off"
        case .clause: "clause break"
        case .comma: "comma"
        case .midPhrase: "split mid-phrase"
        case .paragraph: "new paragraph"
        case .explicit: "set in the script"
        case .toneChange: "tone change"
        case .end: "end of line"
        }
    }
}
