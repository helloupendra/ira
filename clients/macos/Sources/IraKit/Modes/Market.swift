import Foundation

/// One index from `GET /v1/me/market` (the OpenFNO price feed, passed through unchanged).
public struct MarketQuote: Equatable, Sendable, Identifiable {
    public let key: String
    public let name: String
    public let price: Double?
    public let change: Double?
    public let changePercent: Double?
    public let live: Bool

    public var id: String { key }

    public init(key: String, name: String, price: Double?, change: Double? = nil, changePercent: Double?, live: Bool = false) {
        self.key = key
        self.name = name
        self.price = price
        self.change = change
        self.changePercent = changePercent
        self.live = live
    }

    static func parse(_ json: JSONValue, key fallback: String = "") -> MarketQuote? {
        guard json.objectValue != nil else { return nil }
        let key = json["key"]?.stringValue ?? fallback
        let name = json["name"]?.stringValue ?? key
        guard !name.isEmpty else { return nil }
        return MarketQuote(
            key: key.isEmpty ? name : key, name: name, price: json["price"]?.doubleValue,
            change: json["change"]?.doubleValue, changePercent: json["changePercent"]?.doubleValue,
            live: json["live"]?.boolValue ?? false)
    }

    /// The index's short name in Kaam's table: "nifty50", "banknifty", "sensex".
    public var terminalName: String { name.lowercased().replacingOccurrences(of: " ", with: "") }
}

/// The market feed: the session's state, its chip ("Fri close") and the indices.
public struct MarketFeed: Equatable, Sendable {
    /// open, preopen, evening, weekend or holiday.
    public let state: String
    public let chip: String?
    public let sessionDate: String?
    public let indices: [MarketQuote]
    public let gift: MarketQuote?

    public init(state: String, chip: String?, sessionDate: String? = nil, indices: [MarketQuote], gift: MarketQuote? = nil) {
        self.state = state
        self.chip = chip
        self.sessionDate = sessionDate
        self.indices = indices
        self.gift = gift
    }

    /// The feed's JSON, when it has its indices.
    public static func parse(_ json: JSONValue) -> MarketFeed? {
        guard let list = json["indices"]?.arrayValue else { return nil }
        return MarketFeed(
            state: json["state"]?.stringValue ?? "",
            chip: json["chip"]?.stringValue,
            sessionDate: json["sessionDate"]?.stringValue,
            indices: list.compactMap { MarketQuote.parse($0) },
            gift: json["gift"].flatMap { MarketQuote.parse($0, key: "GIFT") })
    }

    public var open: Bool { state == "open" }

    /// How long until the next read: every 3 s while the market is open, every minute otherwise.
    public var pollSeconds: Double { open ? 3 : 60 }

    /// What the table's corner says: "live" while open, else the feed's chip ("Fri close"),
    /// else the session in a word. Never the word "closed".
    public var corner: String {
        if open { return "live" }
        if let chip = MarketText.chip(chip) { return chip }
        switch state {
        case "preopen": return "pre-open"
        case "evening", "weekend", "holiday": return state
        default: return ""
        }
    }
}

/// How prices read: Indian digit grouping (1,23,456.78), a sign on every change, and "—"
/// where the feed has no number.
public enum MarketText {
    public static let none = "—"

    /// "25,607.20"; "1,23,456.78".
    public static func price(_ value: Double?, decimals: Int = 2) -> String {
        guard let value, value.isFinite else { return none }
        let fixed = String(format: "%.\(decimals)f", abs(value))
        let parts = fixed.split(separator: ".", maxSplits: 1).map(String.init)
        let whole = grouped(parts[0])
        let number = parts.count > 1 ? whole + "." + parts[1] : whole
        return value < 0 && fixed.contains(where: { $0 != "0" && $0 != "." }) ? "-" + number : number
    }

    /// "-1.07%", "+0.42%", "0.00%".
    public static func percent(_ value: Double?) -> String {
        guard let value, value.isFinite else { return none }
        let text = String(format: "%.2f", abs(value))
        if text == "0.00" { return "0.00%" }
        return (value < 0 ? "-" : "+") + text + "%"
    }

    /// "-277.30", "+12.05".
    public static func change(_ value: Double?) -> String {
        guard let value, value.isFinite else { return none }
        let text = price(abs(value))
        if text == "0.00" { return text }
        return (value < 0 ? "-" : "+") + text
    }

    /// Whether a change is down (red), up (green) or neither.
    public static func direction(_ value: Double?) -> Int {
        guard let value, value.isFinite, abs(value) >= 0.005 else { return 0 }
        return value < 0 ? -1 : 1
    }

    /// Indian grouping of a whole number's digits: the last three, then twos.
    public static func grouped(_ digits: String) -> String {
        guard digits.count > 3 else { return digits }
        var head = String(digits.dropLast(3))
        let tail = String(digits.suffix(3))
        var groups: [String] = []
        while head.count > 2 {
            groups.insert(String(head.suffix(2)), at: 0)
            head = String(head.dropLast(2))
        }
        if !head.isEmpty { groups.insert(head, at: 0) }
        return (groups + [tail]).joined(separator: ",")
    }

    /// The feed's chip as shown: never the word "closed" (the OpenFNO widgets' rule).
    public static func chip(_ raw: String?) -> String? {
        guard let raw = raw?.trimmingCharacters(in: .whitespaces), !raw.isEmpty else { return nil }
        return raw.replacingOccurrences(of: "closed", with: "close", options: .caseInsensitive)
    }
}
