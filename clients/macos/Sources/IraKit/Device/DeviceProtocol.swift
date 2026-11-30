import Foundation

/// The device WebSocket's frames (docs/devices.md): JSON text objects told apart by `type`.
///
/// * this Mac -> server: `hello`, `result`, `ping`, `pong`, `bye`;
/// * server -> this Mac: `welcome`, `call`, `ping`, `pong`, `skills`, `drop`, `error`, for
///   the modes (docs/design/modes.md) `mode`, `mode_suggestion` and `event`, and for the
///   feed's owner (docs/api.md, "Your feed") `feed`, `feed_read` and `feed_ack`.
public enum DeviceProtocol {
    public static let maxFrameBytes = 1024 * 1024
    public static let pingSeconds: Double = 30
    public static let silenceSeconds: Double = 90
    /// How many tools a hello may offer until a server's welcome says it takes more.
    public static let maxTools = 30
    public static let path = "/v1/devices/ws"

    /// A frame from the server, checked.
    public enum Incoming: Equatable, Sendable {
        case welcome(deviceID: Int?, label: String?, skills: [String], assistant: String?, wakePhrase: String? = nil, maxTools: Int? = nil)
        case call(id: String, tool: String, args: JSONValue)
        case ping
        case pong
        case skills([String])
        /// Something new in the person's Drop, or one deleted, on another of their devices.
        case drop(DropFrame)
        case error(String)
        /// The person's mode changed elsewhere (by voice, by hand on another device, or by
        /// the context): play the change to it.
        case mode(ModeState)
        /// The context offers a mode: a card with Haan, Abhi nahi and, when daily, Roz khud karo.
        case modeSuggestion(ModeSuggestion)
        /// Something a device of theirs announced; urgent ones break through every mode.
        case event(DeviceEvent)
        /// A new item in the person's feed, how loudly to arrive, and its category's counts.
        case feed(FeedArrival)
        /// A category was read on some client (this one too): its counts now.
        case feedRead(FeedCounts)
        /// A high item was answered ("Theek hai") on some client, with its category's counts.
        case feedAck(id: Int, counts: FeedCounts?)
        /// A frame of a type this version does not know: ignored.
        case other(String)
    }

    public struct BadFrame: Error, Equatable {
        public let reason: String
    }

    /// One frame: at most 1 MB of JSON holding an object with a string `type`.
    public static func decode(_ text: String) throws -> Incoming {
        if text.utf8.count > maxFrameBytes {
            throw BadFrame(reason: "frames are 1 MB at most")
        }
        guard let frame = JSONValue.parse(text), frame.objectValue != nil else {
            throw BadFrame(reason: "a frame must be a JSON object")
        }
        guard let type = frame["type"]?.stringValue else {
            throw BadFrame(reason: "a frame must have a \"type\"")
        }
        switch type {
        case "welcome":
            return .welcome(
                deviceID: frame["deviceId"]?.intValue,
                label: frame["label"]?.stringValue,
                skills: strings(frame["skills"]),
                assistant: frame["assistant"]?.stringValue,
                wakePhrase: frame["wakePhrase"]?.stringValue,
                maxTools: frame["maxTools"]?.intValue)
        case "call":
            guard let id = frame["id"]?.stringValue, !id.isEmpty else {
                throw BadFrame(reason: "a call needs an id")
            }
            guard let tool = frame["tool"]?.stringValue else {
                throw BadFrame(reason: "a call needs a tool")
            }
            let args = frame["args"] ?? .object([:])
            return .call(id: id, tool: tool, args: args.isNull ? .object([:]) : args)
        case "ping": return .ping
        case "pong": return .pong
        case "skills": return .skills(strings(frame["skills"]))
        case "drop":
            switch frame["event"]?.stringValue {
            case "new":
                guard let item = frame["item"].flatMap(DropItem.init) else { throw BadFrame(reason: "a new drop needs its item") }
                return .drop(.new(item))
            case "deleted":
                guard let id = frame["id"]?.intValue else { throw BadFrame(reason: "a deleted drop needs its id") }
                return .drop(.deleted(id))
            default:
                return .other("drop")
            }
        case "error": return .error(String((frame["error"]?.stringValue ?? "").prefix(200)))
        case "mode":
            // A mode this version does not know is not a reason to drop the connection.
            return ModeState.parse(frame).map(Incoming.mode) ?? .other("mode")
        case "mode_suggestion":
            guard let mode = frame["mode"]?.stringValue.flatMap(IraMode.init(rawValue:)),
                let text = frame["text"]?.stringValue, !text.isEmpty
            else { return .other("mode_suggestion") }
            return .modeSuggestion(ModeSuggestion(mode: mode, text: String(text.prefix(300)), daily: frame["daily"]?.boolValue ?? false))
        case "event":
            return .event(DeviceEvent(
                event: String((frame["event"]?.stringValue ?? "").prefix(60)),
                title: String((frame["title"]?.stringValue ?? "").prefix(200)),
                text: String((frame["text"]?.stringValue ?? "").prefix(1000)),
                at: frame["at"]?.doubleValue,
                urgent: frame["urgency"]?.stringValue == "urgent"))
        case "feed":
            // An item this version cannot read is not a reason to drop the connection.
            return feedArrival(frame).map(Incoming.feed) ?? .other("feed")
        case "feed_read":
            return FeedCounts(frame).map(Incoming.feedRead) ?? .other("feed_read")
        case "feed_ack":
            guard let id = frame["id"]?.intValue else { return .other("feed_ack") }
            return .feedAck(id: id, counts: FeedCounts(frame))
        default: return .other(String(type.prefix(40)))
        }
    }

    private static func strings(_ value: JSONValue?) -> [String] {
        (value?.arrayValue ?? []).compactMap(\.stringValue)
    }

    public static func hello(label: String, tools: [JSONValue]) -> JSONValue {
        [
            "type": "hello",
            "kind": .string(IraApp.deviceKind),
            "label": .string(label),
            "version": .string(IraApp.version),
            "tools": .array(tools),
        ]
    }

    public static func result(id: String, content: JSONValue) -> JSONValue {
        ["type": "result", "id": .string(id), "ok": true, "content": content]
    }

    public static func failure(id: String, error: String) -> JSONValue {
        ["type": "result", "id": .string(id), "ok": false, "error": .string(String(error.prefix(300)))]
    }

    public static let ping: JSONValue = ["type": "ping"]
    public static let pong: JSONValue = ["type": "pong"]
    /// Sent instead of a hello when this Mac is removed: the server revokes its token.
    public static let bye: JSONValue = ["type": "bye"]

    /// A result as text, replaced by an error when it would be over the 1 MB frame limit.
    public static func encodeResult(_ frame: JSONValue) -> String {
        let text = frame.encoded()
        if text.utf8.count <= maxFrameBytes { return text }
        let id = frame["id"]?.stringValue ?? ""
        return failure(id: id, error: "the answer was larger than 1 MB").encoded()
    }
}
