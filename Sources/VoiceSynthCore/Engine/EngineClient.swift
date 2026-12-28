import Foundation

public struct EngineError: LocalizedError, Sendable, Equatable {
    public let message: String
    public var errorDescription: String? { message }
}

public struct EngineConfiguration: Sendable {
    public var python: URL
    public var engineDirectory: URL
    public var dataDirectory: URL
    public var demo: Bool

    public init(engineDirectory: URL, dataDirectory: URL, python: URL? = nil, demo: Bool = false) {
        self.engineDirectory = engineDirectory
        self.dataDirectory = dataDirectory
        self.python = python ?? engineDirectory.appendingPathComponent(".venv/bin/python")
        self.demo = demo
    }
}

/// Runs the Python worker and exchanges one JSON object per line with it.
/// The worker handles requests one at a time, so calls queue up naturally.
public final class EngineClient: @unchecked Sendable {
    private struct Reply: Decodable { var id: Int?; var error: String?; var event: String?; var what: String? }
    private struct ResultReply<R: Decodable>: Decodable { var result: R }
    private struct Request<P: Encodable>: Encodable { var id: Int; var method: String; var params: P }

    private let process = Process()
    private let stdin = Pipe(), stdout = Pipe(), stderr = Pipe()
    private let lock = NSLock()
    private var pending: [Int: CheckedContinuation<Data, Error>] = [:]
    private var nextID = 1
    private var buffer = Data()
    private var log = ""
    private var ended = false

    /// Called once, off the main thread, when the worker exits by itself.
    private let onExit: @Sendable (String) -> Void
    /// Called off the main thread when voices, libraries or files change, here or on a linked computer.
    private let onChange: @Sendable (String) -> Void

    public init(_ config: EngineConfiguration, onChange: @escaping @Sendable (String) -> Void = { _ in },
                onExit: @escaping @Sendable (String) -> Void = { _ in }) throws {
        self.onExit = onExit
        self.onChange = onChange
        guard FileManager.default.isExecutableFile(atPath: config.python.path) else {
            throw EngineError(message: "The speech engine isn't set up yet. Run scripts/setup.sh in the project folder.")
        }
        signal(SIGPIPE, SIG_IGN)
        process.executableURL = config.python
        process.arguments = ["-m", "voicesynth_engine"]
        process.currentDirectoryURL = config.engineDirectory
        var env = ProcessInfo.processInfo.environment
        // Apps opened from Finder don't inherit Homebrew's PATH; the engine needs ffmpeg.
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin")
        env["PYTHONUNBUFFERED"] = "1"
        env["HF_HUB_OFFLINE"] = "1"
        env["VOICESYNTH_DATA"] = config.dataDirectory.path
        env["VOICESYNTH_DEMO"] = config.demo ? "1" : "0"
        process.environment = env
        process.standardInput = stdin
        process.standardOutput = stdout
        process.standardError = stderr

        stdout.fileHandleForReading.readabilityHandler = { @Sendable [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil } else { self?.receive(data) }
        }
        stderr.fileHandleForReading.readabilityHandler = { @Sendable [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil } else { self?.appendLog(data) }
        }
        process.terminationHandler = { [weak self] _ in self?.finish() }
        try process.run()
    }

    deinit { stop() }

    public func stop() {
        lock.lock()
        let running = !ended && process.isRunning
        lock.unlock()
        if running { process.terminate() }
    }

    public var recentLog: String { lock.withLock { log } }

    public func call<P: Encodable & Sendable, R: Decodable & Sendable>(_ method: String, _ params: P) async throws -> R {
        let data: Data = try await withCheckedThrowingContinuation { continuation in
            lock.lock()
            if ended {
                lock.unlock()
                continuation.resume(throwing: EngineError(message: "The speech engine has stopped."))
                return
            }
            let id = nextID
            nextID += 1
            pending[id] = continuation
            let encoder = JSONEncoder()
            encoder.keyEncodingStrategy = .convertToSnakeCase
            do {
                var line = try encoder.encode(Request(id: id, method: method, params: params))
                line.append(0x0A)
                try stdin.fileHandleForWriting.write(contentsOf: line)
                lock.unlock()
            } catch {
                pending[id] = nil
                lock.unlock()
                continuation.resume(throwing: error)
            }
        }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(ResultReply<R>.self, from: data).result
    }

    private func receive(_ data: Data) {
        lock.lock()
        buffer.append(data)
        var done: [(CheckedContinuation<Data, Error>, Result<Data, Error>)] = []
        var changes: [String] = []
        while let newline = buffer.firstIndex(of: 0x0A) {
            let line = Data(buffer[buffer.startIndex..<newline])
            buffer = Data(buffer[buffer.index(after: newline)...])
            guard let reply = try? JSONDecoder().decode(Reply.self, from: line) else { continue }
            if reply.event != nil, let what = reply.what { changes.append(what) }
            guard let id = reply.id,
                  let continuation = pending.removeValue(forKey: id) else { continue }
            done.append((continuation, reply.error.map { .failure(EngineError(message: $0)) } ?? .success(line)))
        }
        lock.unlock()
        for (continuation, result) in done { continuation.resume(with: result) }
        for what in changes { onChange(what) }
    }

    private func appendLog(_ data: Data) {
        lock.withLock { log = String((log + String(decoding: data, as: UTF8.self)).suffix(8000)) }
    }

    private func finish() {
        lock.lock()
        ended = true
        let waiting = pending.values
        pending = [:]
        let tail = log
        lock.unlock()
        for continuation in waiting { continuation.resume(throwing: EngineError(message: "The speech engine stopped unexpectedly.")) }
        onExit(tail)
    }
}
