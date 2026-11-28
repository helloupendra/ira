import Foundation

/// Ira's three modes (docs/design/modes.md): one Ira in three moods. A mode changes how Ira
/// looks, how it talks and how alerts reach the person; never what needs their yes.
public enum IraMode: String, CaseIterable, Sendable, Codable {
    // The switcher's order on screen: the dot, the five bars, the crosshair.
    case sukoon, kaam, market

    /// "Sukoon", "Kaam", "Market".
    public var label: String { rawValue.prefix(1).uppercased() + rawValue.dropFirst() }

    /// The word after the label: "Sukoon · normal".
    public var mood: String {
        switch self {
        case .sukoon: return "normal"
        case .kaam: return "work"
        case .market: return "trading"
        }
    }
}

/// `GET` and `PUT /v1/me/mode`, and the device's `mode` frame: the mode now and who set it.
public struct ModeState: Equatable, Sendable {
    public var mode: IraMode
    /// voice, hand, context or default.
    public var source: String
    public var since: Double?
    /// When a mode set by context ends; nil: until changed.
    public var until: Double?
    /// "Roz khud karo": Market mode comes on by itself at each open (GET only).
    public var marketDaily: Bool?

    public init(mode: IraMode, source: String = "default", since: Double? = nil, until: Double? = nil, marketDaily: Bool? = nil) {
        self.mode = mode
        self.source = source
        self.since = since
        self.until = until
        self.marketDaily = marketDaily
    }

    /// The object, when its `mode` is one of the three.
    public static func parse(_ json: JSONValue) -> ModeState? {
        guard let mode = json["mode"]?.stringValue.flatMap(IraMode.init(rawValue:)) else { return nil }
        return ModeState(
            mode: mode, source: json["source"]?.stringValue ?? "default", since: json["since"]?.doubleValue,
            until: json["until"]?.doubleValue, marketDaily: json["market_daily"]?.boolValue)
    }
}

/// The context's offer, as a card: "Market khulne wala hai. Market mode on karun?" with
/// Haan, Abhi nahi and, when `daily`, Roz khud karo.
public struct ModeSuggestion: Equatable, Sendable {
    public let mode: IraMode
    public let text: String
    public let daily: Bool

    public init(mode: IraMode, text: String, daily: Bool = false) {
        self.mode = mode
        self.text = text
        self.daily = daily
    }
}

/// Which mode is on screen, and what each thing that can change it does. Pure: the app runs
/// the effects (plays the change, calls the server) and reports back how the server answered.
///
/// * Ira always opens in Sukoon, and says so to the server.
/// * By hand (the switcher, a menu, a shortcut): the change plays, and the server is told.
/// * From the server (a `mode` frame, an answer's `done`, a fresh read): the change plays;
///   the server already knows.
/// * A server without modes (404) is left alone: the switcher works on this Mac only, quietly.
public struct ModeMachine: Equatable, Sendable {
    public enum Effect: Equatable, Sendable {
        /// Straight to this look, nothing played (the app opening).
        case show(IraMode)
        /// Play the change from one look to the other.
        case play(from: IraMode, to: IraMode)
        /// `PUT /v1/me/mode`.
        case put(IraMode)
        /// `PUT /v1/me/mode/daily`.
        case putDaily(Bool)
        /// `GET /v1/me/mode`, to follow a change made while this Mac was away.
        case read
    }

    public private(set) var shown: IraMode = .sukoon
    /// The context's offer on screen, if any.
    public private(set) var suggestion: ModeSuggestion?
    /// False once the server answered a mode call with 404: an older server, asked nothing more.
    public private(set) var serverKnowsModes = true
    /// A mode the server has not heard yet (it could not be reached): sent when it is back.
    public private(set) var unsent: IraMode?

    public init() {}

    /// A cold start: Sukoon, and the server told so.
    public mutating func open() -> [Effect] {
        shown = .sukoon
        suggestion = nil
        unsent = .sukoon
        return [.show(.sukoon), .put(.sukoon)]
    }

    /// The person chose a mode here.
    public mutating func choose(_ mode: IraMode) -> [Effect] {
        if suggestion?.mode == mode { suggestion = nil }
        guard mode != shown else { return [] }
        let from = shown
        shown = mode
        guard serverKnowsModes else { return [.play(from: from, to: mode)] }
        unsent = mode
        return [.play(from: from, to: mode), .put(mode)]
    }

    /// The server says the mode is now `mode`: a push, an answer that switched, or a read.
    public mutating func follow(_ mode: IraMode) -> [Effect] {
        if suggestion?.mode == mode { suggestion = nil }
        // What this Mac chose and could not send yet stands over an older word from the server.
        if let unsent, unsent != mode { return [] }
        unsent = nil
        guard mode != shown else { return [] }
        let from = shown
        shown = mode
        return [.play(from: from, to: mode)]
    }

    /// An offer from the context. Nothing changes until the person says Haan; an offer for
    /// the mode already on screen is not shown.
    @discardableResult
    public mutating func suggest(_ offer: ModeSuggestion) -> Bool {
        guard offer.mode != shown, !offer.text.isEmpty else { return false }
        suggestion = offer
        return true
    }

    /// Haan, or (with `daily`) Roz khud karo.
    public mutating func accept(daily: Bool = false) -> [Effect] {
        guard let offer = suggestion else { return [] }
        suggestion = nil
        var effects = choose(offer.mode)
        if daily && offer.daily && serverKnowsModes {
            if !effects.contains(.put(offer.mode)) { effects.append(.put(offer.mode)) }
            effects.append(.putDaily(true))
        }
        return effects
    }

    /// Abhi nahi.
    public mutating func dismiss() {
        suggestion = nil
    }

    /// The server took `mode`.
    public mutating func sent(_ mode: IraMode) {
        if unsent == mode { unsent = nil }
    }

    /// A mode call failed with this HTTP status (nil: the server was not reached).
    public mutating func failed(status: Int?) {
        if status == 404 {
            serverKnowsModes = false
            unsent = nil
        }
    }

    /// The connection to the server is back: send what it missed, or read what changed.
    public mutating func reconnected() -> [Effect] {
        guard serverKnowsModes else { return [] }
        if let unsent { return [.put(unsent)] }
        return [.read]
    }
}
