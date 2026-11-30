import Foundation

/// One of the person's paired devices, from `GET /v1/me/devices`: never its token.
public struct PairedDevice: Equatable, Sendable, Identifiable {
    public let id: Int
    /// mac, android, ios or windows.
    public let kind: String
    public let label: String
    public let connected: Bool
    public let lastSeenAt: Double?

    public init(id: Int, kind: String, label: String, connected: Bool, lastSeenAt: Double? = nil) {
        self.id = id
        self.kind = kind
        self.label = label
        self.connected = connected
        self.lastSeenAt = lastSeenAt
    }

    public static func parse(_ json: JSONValue) -> [PairedDevice] {
        (json.arrayValue ?? []).compactMap { item in
            guard let id = item["id"]?.intValue else { return nil }
            return PairedDevice(
                id: id, kind: item["kind"]?.stringValue ?? "", label: item["label"]?.stringValue ?? "",
                connected: item["connected"]?.boolValue ?? false, lastSeenAt: item["last_seen_at"]?.doubleValue)
        }
    }

    /// The name on a chip: the device's own label, else its kind.
    public var name: String {
        let trimmed = label.trimmingCharacters(in: .whitespaces)
        if !trimmed.isEmpty { return trimmed }
        switch kind {
        case "mac": return "Mac"
        case "android": return "Android"
        case "ios": return "iPhone"
        case "windows": return "Windows PC"
        default: return kind.capitalized
        }
    }

    /// Kaam's spelling: "pixel-ear", "studio-mac".
    public var terminalName: String {
        let words = name.lowercased().split { !$0.isLetter && !$0.isNumber }
        return words.isEmpty ? kind : words.joined(separator: "-")
    }

    /// "connected", "seen 5 min ago", "seen 2 h ago", "seen 3 days ago", "not seen yet".
    public func status(now: Date = Date()) -> String {
        if connected { return "connected" }
        guard let seen = lastSeenAt else { return "not seen yet" }
        let seconds = max(0, now.timeIntervalSince1970 - seen)
        if seconds < 90 { return "seen just now" }
        if seconds < 3600 { return "seen \(Int(seconds / 60)) min ago" }
        if seconds < 86400 * 2 { return "seen \(Int(seconds / 3600)) h ago" }
        return "seen \(Int(seconds / 86400)) days ago"
    }
}

/// One thing Ira did for the person, from `GET /v1/me/activity`: a tool, never its content.
public struct ServerActivity: Equatable, Sendable, Identifiable {
    public let id: Int
    public let at: Double
    public let tool: String
    public let device: String?
    /// ok, error, proposed, refused, executed or failed.
    public let outcome: String
    public let seconds: Double?

    public init(id: Int, at: Double, tool: String, device: String? = nil, outcome: String, seconds: Double? = nil) {
        self.id = id
        self.at = at
        self.tool = tool
        self.device = device
        self.outcome = outcome
        self.seconds = seconds
    }

    public static func parse(_ json: JSONValue) -> [ServerActivity] {
        (json.arrayValue ?? []).compactMap { item in
            guard let id = item["id"]?.intValue, let at = item["at"]?.doubleValue, let tool = item["tool"]?.stringValue else { return nil }
            return ServerActivity(
                id: id, at: at, tool: tool, device: item["device"]?.stringValue,
                outcome: item["outcome"]?.stringValue ?? "", seconds: item["seconds"]?.doubleValue)
        }
    }

    /// Kaam's log line: "files find · studio mac".
    public var line: String {
        let name = tool.replacingOccurrences(of: "_", with: " ")
        guard let device, !device.isEmpty else { return name }
        return "\(name) · \(device.lowercased())"
    }

    /// The log's right-hand column: "0.4 s", or the outcome when it was not plain ok.
    public var note: String {
        if outcome == "ok" || outcome == "executed", let seconds { return Receipts.time(seconds) }
        switch outcome {
        case "proposed": return "waiting"
        case "error", "failed": return "failed"
        case "refused": return "refused"
        default: return outcome
        }
    }
}

/// Something one of the person's devices announced, as the server passes it on in an `event`
/// frame. Urgent ones (a stop hit, a server down) reach the person in every mode.
public struct DeviceEvent: Equatable, Sendable {
    public let event: String
    public let title: String
    public let text: String
    public let at: Double?
    public let urgent: Bool
    /// A high item of the person's feed: answering it ("Theek hai") is sent to the server.
    public let feedID: Int?
    /// Where it was filed in the feed ("Market", "Risk"): what a locked screen may show.
    public let category: String?
    public let section: String?

    public init(
        event: String, title: String, text: String, at: Double? = nil, urgent: Bool = false,
        feedID: Int? = nil, category: String? = nil, section: String? = nil
    ) {
        self.event = event
        self.title = title
        self.text = text
        self.at = at
        self.urgent = urgent
        self.feedID = feedID
        self.category = category
        self.section = section
    }

    /// "Market · Risk" for a feed item, else nil.
    public var place: String? {
        guard let category else { return nil }
        guard let section, !section.isEmpty else { return category }
        return "\(category) · \(section)"
    }
}

extension Receipts {
    /// "0.4 s", "12 s": a receipt's time on its own.
    public static func time(_ seconds: TimeInterval) -> String {
        seconds < 10 ? String(format: "%.1f s", max(seconds, 0)) : "\(Int(seconds.rounded())) s"
    }

    /// The seconds a receipt line says ("files find · 0.4 s" → 0.4), if it says them.
    public static func seconds(_ line: String) -> Double? {
        guard let last = line.components(separatedBy: " · ").last, last.hasSuffix(" s") else { return nil }
        return Double(last.dropLast(2))
    }

    /// "2 tools · 1.9 s" for an answer's receipts; nil when it used none.
    public static func summary(_ lines: [String]) -> String? {
        guard !lines.isEmpty else { return nil }
        let tools = "\(lines.count) \(lines.count == 1 ? "tool" : "tools")"
        let times = lines.compactMap(seconds)
        guard times.count == lines.count else { return tools }
        return "\(tools) · \(time(times.reduce(0, +)))"
    }
}
