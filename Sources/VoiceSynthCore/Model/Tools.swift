import Foundation

public struct VoiceTypeCount: Codable, Hashable, Sendable { public var name: String; public var count: Int }
public struct GameFile: Codable, Identifiable, Hashable, Sendable {
    public var path, name, voiceType: String
    public var id: String { path }
}
public struct GamePage: Codable, Sendable {
    public var total, indexed: Int
    public var voiceTypes: [VoiceTypeCount]
    public var files: [GameFile]
}
/// The longest lines of one game voice, to clone it from.
public struct GameVoiceClips: Codable, Sendable {
    public struct Clip: Codable, Hashable, Sendable {
        public var path, name, file: String
        public var seconds: Double
    }
    public var voiceType: String
    public var clips: [Clip]
    public var seconds: Double
}
public struct LipAnimation: Codable, Sendable {
    public var fps: Int
    public var start: Double
    public var activity: [Double]
    /// Per frame: how open the mouth is (0...1), and how wide (1) or rounded (-1).
    public var mouth: [[Double]]?
}
/// A line's waveform and mouth movement.
public struct Inspection: Codable, Sendable {
    public var audio: String
    public var duration: Double
    public var waveform: [Double]
    public var hasLip: Bool
    public var lip: LipAnimation?
    public var lipError: String
    public var offsetMs: Int?
    public var match: Double?
}
public struct LipTools: Codable, Sendable { public var facefx, fonix, xwmaencode, game, remote: String }
public struct ToolSettings: Codable, Sendable {
    public var libraries: [String]
    public var facefx, fonix, xwmaencode, game, lipServer, lipToken: String
    public var output: String
    public var shareOnStart: Bool
    public var tools: LipTools
}
private struct LinkStatus: Codable, Sendable { var connected: Bool; var peer: String }
public struct LipResult: Codable, Identifiable, Sendable {
    public var name, wav: String
    public var files: [String]
    public var error: String
    public var id: String { wav }
}
public struct LipJob: Codable, Sendable { public var folder: String; public var results: [LipResult] }
public struct LipItem: Codable, Identifiable, Hashable, Sendable {
    public var path: String
    public var text: String
    public var id: String { path }
    public init(path: String, text: String = "") { self.path = path; self.text = text }
}
public struct ShareStatus: Codable, Sendable {
    public var running, network: Bool
    public var urls: [String]
    public var token: String
}

private struct FolderParams: Encodable, Sendable { var folder: String }
private struct ListParams: Encodable, Sendable { var root, query, voiceType: String; var offset, limit: Int; var refresh: Bool }
private struct VoiceTypeParams: Encodable, Sendable { var root, voiceType: String }
private struct FileParams: Encodable, Sendable { var root, path: String }
private struct LocalFile: Codable, Sendable { var path: String }
private struct SharingChoice: Encodable, Sendable { var shareOnStart, shareNetwork: Bool }
private struct SharingChoiceParams: Encodable, Sendable { var changes: SharingChoice }
private struct LipParams: Encodable, Sendable { var items: [LipItem]; var method, plugin, voiceType: String }
private struct ChangeParams: Encodable, Sendable { var changes: [String: String] }
private struct ShareParams: Encodable, Sendable { var port: Int; var network: Bool }

/// Game audio, lip files and network sharing.
extension AppModel {
    public func toolSettings() async -> ToolSettings? { await ask("get_settings", Empty()) }
    /// Keys are the engine's: facefx, fonix, xwmaencode, game, lip_server, lip_token.
    public func changeSettings(_ changes: [String: String]) async -> ToolSettings? {
        await ask("set_settings", ChangeParams(changes: changes))
    }
    public func addLibrary(_ folder: String) async -> ToolSettings? { await ask("library_add", FolderParams(folder: folder)) }
    public func removeLibrary(_ folder: String) async -> ToolSettings? { await ask("library_remove", FolderParams(folder: folder)) }

    public func gameFiles(root: String, query: String = "", voiceType: String = "", offset: Int = 0,
                          refresh: Bool = false) async -> GamePage? {
        await ask("library_list", ListParams(root: root, query: query, voiceType: voiceType, offset: offset,
                                             limit: 120, refresh: refresh))
    }

    public func gameVoiceClips(root: String, voiceType: String) async -> GameVoiceClips? {
        await ask("library_voice", VoiceTypeParams(root: root, voiceType: voiceType))
    }

    /// A file on this Mac for a library entry, copied over first if it is on the linked PC or in an archive.
    public func libraryFile(root: String, path: String) async -> String? {
        let file: LocalFile? = await ask("library_file", FileParams(root: root, path: path))
        return file?.path
    }

    public func libraryName(_ root: String, output: String) -> String {
        if root == output { return "VoiceSynth Files" }
        let name = (root as NSString).lastPathComponent
        guard root.hasPrefix("peer://") else { return name }
        return "\(name) (on \(linkedPC.isEmpty ? "the linked PC" : linkedPC))"
    }

    func linkStatus() async -> String {
        let status: LinkStatus? = await ask("link_status", Empty())
        guard let status, status.connected else { return "" }
        return status.peer.isEmpty ? "another computer" : status.peer
    }

    public func shareWhenOpening(_ on: Bool, network: Bool) async -> ToolSettings? {
        await ask("set_settings", SharingChoiceParams(changes: SharingChoice(shareOnStart: on, shareNetwork: network)))
    }

    public func inspect(path: String) async -> Inspection? { await ask("inspect_file", PathParams(path: path)) }

    public func makeLips(_ items: [LipItem], method: String = "facefx", plugin: String = "",
                         voiceType: String = "") async -> LipJob? {
        await ask("make_lips", LipParams(items: items, method: method, plugin: plugin, voiceType: voiceType))
    }

    public func startSharing(port: Int, network: Bool) async -> ShareStatus? {
        await ask("share_start", ShareParams(port: port, network: network))
    }
    public func stopSharing() async -> ShareStatus? { await ask("share_stop", Empty()) }
    public func sharingStatus() async -> ShareStatus? { await ask("share_status", Empty()) }
}

extension LipItem {
    /// Reads the lines.csv written by Export All: a `file,text` header, then one row per line.
    public static func read(csv url: URL) throws -> [LipItem] {
        var rows: [[String]] = [[]]
        var field = "", quoted = false
        var characters = try String(contentsOf: url, encoding: .utf8).makeIterator()
        var next = characters.next()
        while let c = next {
            next = characters.next()
            if quoted {
                if c != "\"" { field.append(c) }
                else if next == "\"" { field.append("\""); next = characters.next() }
                else { quoted = false }
            } else if c == "\"" { quoted = true }
            else if c == "," { rows[rows.count - 1].append(field); field = "" }
            else if c.isNewline { rows[rows.count - 1].append(field); field = ""; rows.append([]) }
            else { field.append(c) }
        }
        if !field.isEmpty { rows[rows.count - 1].append(field) }
        let folder = url.deletingLastPathComponent()
        return rows.dropFirst().filter { $0.count >= 2 }.map {
            LipItem(path: folder.appendingPathComponent($0[0]).path, text: $0[1])
        }
    }
}
