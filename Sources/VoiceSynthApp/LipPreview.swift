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
        let score = match.formatted(.number.precision(.fractionLength(2)))
        // Below 0.3 loudness and mouth hardly agree anywhere, so a lag figure would mean nothing.
        if match < 0.3 { return "Too weak a match (\(score)) to measure timing: judge it by eye. Orange is mouth movement." }
        return "Mouth \(lag < 0 ? "leads" : "lags") the voice by \(abs(lag)) ms (match \(score)). Orange is mouth movement."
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
            if let mouth = inspection.lip?.mouth, let lip = inspection.lip {
                TimelineView(.animation(paused: !playing)) { _ in
                    Canvas { context, size in
                        let frame = Int(((playing ? player.time : 0) - lip.start) * Double(lip.fps))
                        drawMouth(context, size, mouth.indices.contains(frame) ? mouth[frame] : [0, 0])
                    }
                }
                .frame(width: 160, height: 110)
                .frame(maxWidth: .infinity)
                .accessibilityLabel("Mouth movement")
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

    /// Lips that open, spread and pucker as the .lip says.
    private func drawMouth(_ context: GraphicsContext, _ size: CGSize, _ pose: [Double]) {
        guard pose.count == 2 else { return }
        let (open, wide) = (CGFloat(pose[0]), CGFloat(pose[1]))
        let x = size.width / 2, y = size.height / 2
        let half = size.width * (0.26 + 0.1 * wide), gap = size.height * 0.36 * open
        let lipSize = size.height * (0.08 + 0.05 * max(0, -wide))
        func shape(_ up: CGFloat, _ down: CGFloat) -> Path {
            var path = Path()
            path.move(to: CGPoint(x: x - half, y: y))
            path.addCurve(to: CGPoint(x: x + half, y: y), control1: CGPoint(x: x - half / 2, y: y - up),
                          control2: CGPoint(x: x + half / 2, y: y - up))
            path.addCurve(to: CGPoint(x: x - half, y: y), control1: CGPoint(x: x + half / 2, y: y + down),
                          control2: CGPoint(x: x - half / 2, y: y + down))
            path.closeSubpath()
            return path
        }
        context.fill(shape(gap + lipSize * 1.3, gap + lipSize * 1.5), with: .color(Color(red: 0.75, green: 0.38, blue: 0.35)))
        let inside = shape(gap, gap)
        context.fill(inside, with: .color(Color(red: 0.16, green: 0.06, blue: 0.07)))
        if gap > size.height * 0.04 {
            var clipped = context
            clipped.clip(to: inside)
            clipped.fill(Path(CGRect(x: x - half, y: y - gap, width: half * 2, height: gap * 0.4)),
                         with: .color(Color(red: 0.93, green: 0.9, blue: 0.85)))
        }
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
