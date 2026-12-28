import AVFoundation
import Observation

/// Plays one file at a time.
@MainActor @Observable
final class Player: NSObject, AVAudioPlayerDelegate {
    private(set) var playingPath: String?
    @ObservationIgnored private var audio: AVAudioPlayer?

    /// Seconds into the file that is playing.
    var time: Double { audio?.currentTime ?? 0 }

    func toggle(_ path: String) {
        if playingPath == path { stop() } else { play(path) }
    }

    func play(_ path: String) {
        stop()
        guard let audio = try? AVAudioPlayer(contentsOf: URL(fileURLWithPath: path)) else { return }
        audio.delegate = self
        audio.play()
        self.audio = audio
        playingPath = path
    }

    func stop() {
        audio?.stop()
        audio = nil
        playingPath = nil
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in self.stop() }
    }
}
