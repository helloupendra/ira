import Foundation

// Your feed (docs/api.md, "Your feed"): what the person's own systems send to Ira, such as a
// trading desk's alerts or their GitHub activity, in categories (Market, GitHub) and
// sections inside them (Trades, Risk, CI). Only the feed's owner has one: for everyone else
// its routes answer 404 and the app shows nothing of it.

/// One message: `GET /v1/me/feed`, and the item of a `feed` frame.
public struct FeedItem: Equatable, Sendable, Identifiable {
    public enum Severity: String, Equatable, Sendable {
        case info, warn, high
    }

    public let id: Int
    public let category: String
    public let section: String
    /// One line, plain, made once on the server.
    public let title: String
    /// The lines after the title, plain.
    public let body: String
    /// As it was sent: Telegram-style HTML. Drawn only through `TelegramText`.
    public let text: String
    public let severity: Severity
    /// A high item someone answered ("Theek hai"); until then it waits.
    public var acked: Bool
    /// When it happened, Unix seconds.
    public let at: Double

    public init(
        id: Int, category: String, section: String, title: String, body: String = "", text: String = "",
        severity: Severity = .info, acked: Bool = false, at: Double
    ) {
        self.id = id
        self.category = category
        self.section = section
        self.title = title
        self.body = body
        self.text = text
        self.severity = severity
        self.acked = acked
        self.at = at
    }

    public init?(_ json: JSONValue) {
        guard let id = json["id"]?.intValue, let category = json["category"]?.stringValue, !category.isEmpty,
            let section = json["section"]?.stringValue, let at = json["at"]?.doubleValue
        else { return nil }
        let text = json["text"]?.stringValue ?? ""
        var title = json["title"]?.stringValue ?? ""
        var body = json["body"]?.stringValue ?? ""
        if title.isEmpty {
            // An older server: the first line with words in it, its tags gone.
            let lines = TelegramText.plain(text).components(separatedBy: "\n")
            if let at = lines.firstIndex(where: { $0.contains(where: { $0.isLetter || $0.isNumber }) }) {
                title = String(lines[at].trimmingCharacters(in: .whitespaces).prefix(120))
                if body.isEmpty {
                    body = lines[(at + 1)...].joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
                }
            }
        }
        // A severity this version does not know is shown as an ordinary item.
        let severity = json["severity"]?.stringValue.flatMap(Severity.init(rawValue:)) ?? .info
        self.init(
            id: id, category: category, section: section, title: title, body: body, text: text,
            severity: severity, acked: json["acked"]?.boolValue ?? false, at: at)
    }

    /// A high item that nobody has answered yet: it waits for "Theek hai".
    public var waiting: Bool { severity == .high && !acked }
}

/// The oldest high item of a category that nobody has answered: the line under its name.
public struct FeedUrgent: Equatable, Sendable {
    public let id: Int
    public let at: Double
    public let section: String
    public let title: String

    public init(id: Int, at: Double, section: String, title: String) {
        self.id = id
        self.at = at
        self.section = section
        self.title = title
    }

    public init?(_ json: JSONValue?) {
        guard let json, let id = json["id"]?.intValue else { return nil }
        self.init(
            id: id, at: json["at"]?.doubleValue ?? 0, section: json["section"]?.stringValue ?? "",
            title: json["title"]?.stringValue ?? "")
    }
}

public struct FeedSection: Equatable, Sendable, Identifiable {
    public let name: String
    public var count: Int
    public var lastAt: Double
    public var lastID: Int
    /// Items past the read marks the server keeps.
    public var unread: Int
    /// High items not answered yet.
    public var high: Int

    public var id: String { name }

    public init(name: String, count: Int = 0, lastAt: Double = 0, lastID: Int = 0, unread: Int = 0, high: Int = 0) {
        self.name = name
        self.count = count
        self.lastAt = lastAt
        self.lastID = lastID
        self.unread = unread
        self.high = high
    }

    public init?(_ json: JSONValue) {
        guard let name = json["name"]?.stringValue, !name.isEmpty else { return nil }
        self.init(
            name: name, count: json["count"]?.intValue ?? 0, lastAt: json["last_at"]?.doubleValue ?? 0,
            lastID: json["last_id"]?.intValue ?? 0, unread: json["unread"]?.intValue ?? 0, high: json["high"]?.intValue ?? 0)
    }
}

/// `GET /v1/me/feed/categories`: one category, its counts and its sections, in the server's order.
public struct FeedCategory: Equatable, Sendable, Identifiable {
    public let name: String
    public var count: Int
    public var lastAt: Double
    public var lastID: Int
    public var unread: Int
    public var high: Int
    public var urgent: FeedUrgent?
    /// The category's own conversation ("feed-market"): asking from inside it answers there.
    public var conversationID: String?
    public var sections: [FeedSection]

    public var id: String { name }

    public init(
        name: String, count: Int = 0, lastAt: Double = 0, lastID: Int = 0, unread: Int = 0, high: Int = 0,
        urgent: FeedUrgent? = nil, conversationID: String? = nil, sections: [FeedSection] = []
    ) {
        self.name = name
        self.count = count
        self.lastAt = lastAt
        self.lastID = lastID
        self.unread = unread
        self.high = high
        self.urgent = urgent
        self.conversationID = conversationID
        self.sections = sections
    }

    public init?(_ json: JSONValue) {
        guard let name = json["name"]?.stringValue, !name.isEmpty else { return nil }
        self.init(
            name: name, count: json["count"]?.intValue ?? 0, lastAt: json["last_at"]?.doubleValue ?? 0,
            lastID: json["last_id"]?.intValue ?? 0, unread: json["unread"]?.intValue ?? 0, high: json["high"]?.intValue ?? 0,
            urgent: FeedUrgent(json["urgent"]), conversationID: json["conversation_id"]?.stringValue,
            sections: (json["sections"]?.arrayValue ?? []).compactMap(FeedSection.init))
    }

    public func section(_ name: String) -> FeedSection? {
        sections.first { $0.name == name }
    }

    public static func list(_ json: JSONValue) -> [FeedCategory] {
        (json.arrayValue ?? []).compactMap(FeedCategory.init)
    }
}

/// One category's counts, as `PUT /v1/me/feed/read`, `PUT .../ack` and the `feed_read`,
/// `feed_ack` and `feed` frames carry them.
public struct FeedCounts: Equatable, Sendable {
    public struct Entry: Equatable, Sendable {
        public let unread: Int
        public let high: Int

        public init(unread: Int, high: Int) {
            self.unread = unread
            self.high = high
        }
    }

    public let category: String
    public let unread: Int
    public let high: Int
    public let urgent: FeedUrgent?
    public let sections: [String: Entry]

    public init(category: String, unread: Int, high: Int, urgent: FeedUrgent? = nil, sections: [String: Entry] = [:]) {
        self.category = category
        self.unread = unread
        self.high = high
        self.urgent = urgent
        self.sections = sections
    }

    public init?(_ json: JSONValue?) {
        guard let json, let category = json["category"]?.stringValue, !category.isEmpty else { return nil }
        var sections: [String: Entry] = [:]
        for (name, entry) in json["sections"]?.objectValue ?? [:] {
            sections[name] = Entry(unread: entry["unread"]?.intValue ?? 0, high: entry["high"]?.intValue ?? 0)
        }
        self.init(
            category: category, unread: json["unread"]?.intValue ?? 0, high: json["high"]?.intValue ?? 0,
            urgent: FeedUrgent(json["urgent"]), sections: sections)
    }
}

/// A `feed` frame: a new item, how loudly to arrive in the person's mode (the server decides),
/// and its category's counts.
public struct FeedArrival: Equatable, Sendable {
    public enum Delivery: String, Equatable, Sendable {
        /// At once: shown and announced.
        case now
        /// Gathered with others: shown, not announced.
        case batch
        /// Only counted.
        case quiet
    }

    public let item: FeedItem
    public let deliver: Delivery
    public let unread: FeedCounts?

    public init(item: FeedItem, deliver: Delivery, unread: FeedCounts? = nil) {
        self.item = item
        self.deliver = deliver
        self.unread = unread
    }
}

/// What to send as `PUT /v1/me/feed/read`.
public struct FeedReadMark: Equatable, Sendable {
    public let category: String
    public let section: String?
    public let uptoID: Int

    public init(category: String, section: String?, uptoID: Int) {
        self.category = category
        self.section = section
        self.uptoID = uptoID
    }

    public var json: JSONValue {
        var body: [String: JSONValue] = ["category": .string(category), "upto_id": .number(Double(uptoID))]
        if let section { body["section"] = .string(section) }
        return .object(body)
    }
}

/// The categories and their counts as this Mac knows them, kept in step with the server: what
/// it says on reading, a read or an answer on any client, and each new item. Read once, read
/// everywhere: the read marks live on the server; this only mirrors them.
public struct FeedBook: Equatable, Sendable {
    public private(set) var categories: [FeedCategory]

    public init(_ categories: [FeedCategory] = []) {
        self.categories = categories
    }

    public func category(_ name: String) -> FeedCategory? {
        categories.first { $0.name == name }
    }

    /// Everything not yet read, over every category.
    public var unread: Int { categories.reduce(0) { $0 + $1.unread } }
    /// High items nobody has answered, over every category.
    public var high: Int { categories.reduce(0) { $0 + $1.high } }

    /// A category's counts from the server. False when it names a category or a section this
    /// book does not have: read the categories again.
    @discardableResult
    public mutating func apply(_ counts: FeedCounts) -> Bool {
        guard let index = categories.firstIndex(where: { $0.name == counts.category }) else { return false }
        categories[index].unread = counts.unread
        categories[index].high = counts.high
        categories[index].urgent = counts.urgent
        var known = true
        for (name, entry) in counts.sections {
            guard let at = categories[index].sections.firstIndex(where: { $0.name == name }) else {
                known = false
                continue
            }
            categories[index].sections[at].unread = entry.unread
            categories[index].sections[at].high = entry.high
        }
        return known
    }

    /// A new item: counted where it belongs, with its category's counts when the frame has
    /// them. False when its category or section is new here: read the categories again for
    /// the server's order (the item is counted meanwhile, at the end).
    @discardableResult
    public mutating func arrived(_ arrival: FeedArrival) -> Bool {
        let item = arrival.item
        var known = true
        var index = categories.firstIndex { $0.name == item.category }
        if index == nil {
            known = false
            categories.append(FeedCategory(name: item.category))
            index = categories.count - 1
        }
        guard let index else { return false }
        var section = categories[index].sections.firstIndex { $0.name == item.section }
        if section == nil {
            known = false
            categories[index].sections.append(FeedSection(name: item.section))
            section = categories[index].sections.count - 1
        }
        guard let section else { return false }
        categories[index].count += 1
        categories[index].lastAt = max(categories[index].lastAt, item.at)
        categories[index].lastID = max(categories[index].lastID, item.id)
        categories[index].sections[section].count += 1
        categories[index].sections[section].lastAt = max(categories[index].sections[section].lastAt, item.at)
        categories[index].sections[section].lastID = max(categories[index].sections[section].lastID, item.id)
        if let counts = arrival.unread {
            apply(counts)
        } else {
            // A frame without counts: this one is unread (and waiting, if high) until told otherwise.
            categories[index].sections[section].unread += 1
            categories[index].unread += 1
            if item.waiting {
                categories[index].sections[section].high += 1
                categories[index].high += 1
            }
        }
        return known
    }

    /// The person opened a category, or one section of it: what is there is read. The counts
    /// clear here at once; the mark to send is returned, or nil when nothing was unread there.
    public mutating func markRead(category name: String, section: String?) -> FeedReadMark? {
        guard let index = categories.firstIndex(where: { $0.name == name }) else { return nil }
        let inScope = { (candidate: FeedSection) in section == nil || candidate.name == section }
        let scope = categories[index].sections.filter(inScope)
        let upto = scope.map(\.lastID).max() ?? 0
        guard upto > 0, scope.contains(where: { $0.unread > 0 }) else { return nil }
        for at in categories[index].sections.indices where inScope(categories[index].sections[at]) {
            categories[index].sections[at].unread = 0
        }
        categories[index].unread = categories[index].sections.reduce(0) { $0 + $1.unread }
        return FeedReadMark(category: name, section: section, uptoID: upto)
    }

    /// A high item was answered here or on another client: it stops counting as high.
    public mutating func answered(_ item: FeedItem) {
        guard let index = categories.firstIndex(where: { $0.name == item.category }) else { return }
        if let at = categories[index].sections.firstIndex(where: { $0.name == item.section }), categories[index].sections[at].high > 0 {
            categories[index].sections[at].high -= 1
        }
        categories[index].high = max(0, categories[index].high - 1)
        if categories[index].urgent?.id == item.id { categories[index].urgent = nil }
    }

    /// Which of `items` (newest first, all of one category) are unread, from the counts before
    /// they were marked read: the newest `unread` of each section, since the server's mark
    /// covers everything up to an id.
    public static func unreadIDs(_ items: [FeedItem], in category: FeedCategory) -> Set<Int> {
        var left: [String: Int] = [:]
        for section in category.sections where section.unread > 0 { left[section.name] = section.unread }
        var found = Set<Int>()
        for item in items.sorted(by: { $0.id > $1.id }) where item.category == category.name {
            guard let count = left[item.section], count > 0 else { continue }
            found.insert(item.id)
            left[item.section] = count - 1
        }
        return found
    }
}

extension DeviceProtocol {
    /// A `feed` frame's parts, or nil when it has no item this version can read.
    static func feedArrival(_ frame: JSONValue) -> FeedArrival? {
        guard let item = frame["item"].flatMap(FeedItem.init) else { return nil }
        // An unknown delivery word is the quietest: never louder than the server meant.
        let deliver = frame["deliver"]?.stringValue.flatMap(FeedArrival.Delivery.init(rawValue:)) ?? .quiet
        return FeedArrival(item: item, deliver: deliver, unread: FeedCounts(frame["unread"]))
    }
}

/// A feed frame as the device client passes it on.
public enum FeedFrame: Equatable, Sendable {
    case arrived(FeedArrival)
    case read(FeedCounts)
    case answered(id: Int, counts: FeedCounts?)
}
