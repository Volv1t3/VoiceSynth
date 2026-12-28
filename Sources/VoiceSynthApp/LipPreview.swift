import SwiftUI
import VoiceSynthCore

/// Waveform with the mouth movement drawn over it, to judge sync by eye and ear.
struct LipPreview: View {
    @Environment(Player.self) private var player
    let title: String
    let inspection: Inspection

    private var playing: Bool { player.playingPath == inspection.audio }

    private var verdict: String {
        guard inspection.lip != nil else { return inspection.lipError }
        guard let lag = inspection.offsetMs, let match = inspection.match else { return "Lip data read." }
        return "Mouth lags the voice by \(lag) ms (match \(match.formatted(.number.precision(.fractionLength(2))))). Orange is mouth movement."
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Button { player.toggle(inspection.audio) } label: { Image(systemName: playing ? "stop.fill" : "play.fill") }
                    .accessibilityLabel("Play")
                Text(title).font(.headline).lineLimit(1).truncationMode(.middle)
                Spacer()
                Text("\(inspection.duration, format: .number.precision(.fractionLength(1))) s").foregroundStyle(.secondary)
            }
            TimelineView(.animation(paused: !playing)) { _ in
                Canvas { context, size in draw(context, size) }
            }
            .frame(height: 130)
            .background(.black.opacity(0.2), in: RoundedRectangle(cornerRadius: 6))
            Text(verdict).font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
        }
        .card()
    }

    private func draw(_ context: GraphicsContext, _ size: CGSize) {
        let step = size.width / CGFloat(max(inspection.waveform.count, 1))
        for (i, peak) in inspection.waveform.enumerated() {
            let height = max(1, CGFloat(peak) * size.height)
            context.fill(Path(CGRect(x: CGFloat(i) * step, y: (size.height - height) / 2, width: max(1, step - 0.5), height: height)),
                         with: .color(.secondary.opacity(0.5)))
        }
        if let lip = inspection.lip, inspection.duration > 0 {
            var line = Path()
            for (i, value) in lip.activity.enumerated() {
                let time = lip.start + Double(i) / Double(lip.fps)
                let point = CGPoint(x: time / inspection.duration * size.width, y: size.height - 4 - CGFloat(value) * (size.height - 8))
                if i == 0 { line.move(to: point) } else { line.addLine(to: point) }
            }
            context.stroke(line, with: .color(.orange), lineWidth: 1.5)
        }
        if playing, inspection.duration > 0 {
            let x = player.time / inspection.duration * size.width
            context.fill(Path(CGRect(x: x, y: 0, width: 2, height: size.height)), with: .color(.red))
        }
    }
}
