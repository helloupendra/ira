import Foundation

/// A piece of a feed item's text with one look: what `TelegramText` makes of Telegram-style
/// HTML. The app turns these into styled text; nothing here is ever handed to an HTML engine.
public struct TelegramRun: Equatable, Sendable {
    public struct Style: OptionSet, Hashable, Sendable {
        public let rawValue: Int
        public init(rawValue: Int) { self.rawValue = rawValue }
        public static let bold = Style(rawValue: 1 << 0)
        public static let italic = Style(rawValue: 1 << 1)
        public static let underline = Style(rawValue: 1 << 2)
        public static let strike = Style(rawValue: 1 << 3)
        public static let code = Style(rawValue: 1 << 4)
        public static let pre = Style(rawValue: 1 << 5)
        public static let quote = Style(rawValue: 1 << 6)
    }

    public var text: String
    public var style: Style
    /// Only http, https or mailto; anything else is shown as words with no link.
    public var link: URL?

    public init(_ text: String, _ style: Style = [], link: URL? = nil) {
        self.text = text
        self.style = style
        self.link = link
    }
}

/// Telegram's HTML, drawn from an allow-list of tags as the web app's `IraMarkup.telegram`
/// does: `b`, `i`, `u`, `s`, `code`, `pre`, `a` (with Telegram's other names for them) and
/// `blockquote` become styles; `br` a line break; any other tag is dropped and its words
/// kept; a link goes only to http, https or mailto; every attribute but a link's address is
/// ignored; entities become characters. Nothing is parsed as HTML by anything else.
public enum TelegramText {
    static let styles: [String: TelegramRun.Style] = [
        "b": .bold, "strong": .bold, "i": .italic, "em": .italic, "u": .underline, "ins": .underline,
        "s": .strike, "strike": .strike, "del": .strike, "code": .code, "pre": .pre, "blockquote": .quote,
        "a": [], "span": [], "tg-spoiler": [],
    ]
    static let maxDepth = 16
    static let named: [String: String] = ["lt": "<", "gt": ">", "amp": "&", "quot": "\"", "apos": "'", "nbsp": " "]

    private struct Open {
        let name: String
        let style: TelegramRun.Style
        let link: URL?
    }

    /// The runs of `html`, in order, with neighbours of one look joined.
    public static func runs(_ html: String) -> [TelegramRun] {
        var runs: [TelegramRun] = []
        var stack: [Open] = []

        func add(_ text: String) {
            guard !text.isEmpty else { return }
            let style = stack.reduce(into: TelegramRun.Style()) { $0.formUnion($1.style) }
            let link = stack.last(where: { $0.link != nil })?.link
            if var last = runs.last, last.style == style, last.link == link {
                last.text += text
                runs[runs.count - 1] = last
            } else {
                runs.append(TelegramRun(text, style, link: link))
            }
        }

        let scalars = Array(html.unicodeScalars)
        var index = 0
        var textStart = 0
        while index < scalars.count {
            guard scalars[index] == "<", let tag = readTag(scalars, from: index) else {
                index += 1
                continue
            }
            add(decode(String(String.UnicodeScalarView(scalars[textStart..<index]))))
            index = tag.end
            textStart = index
            if tag.name == "br" {
                if !tag.closing { add("\n") }
                continue
            }
            guard let style = styles[tag.name] else { continue }  // unknown: gone, its words stay
            if tag.closing {
                // A closing tag closes the latest open one of its name, and any left open inside it.
                if let at = stack.lastIndex(where: { $0.name == tag.name }) { stack.removeSubrange(at...) }
                continue
            }
            guard stack.count < maxDepth else { continue }
            stack.append(Open(name: tag.name, style: style, link: tag.name == "a" ? safeLink(tag.attributes) : nil))
        }
        add(decode(String(String.UnicodeScalarView(scalars[textStart..<scalars.count]))))
        return runs
    }

    /// The text alone, with its line breaks: what a run of plain text would show.
    public static func plain(_ html: String) -> String {
        runs(html).map(\.text).joined()
    }

    /// The runs after the title: everything up to and including the first line with words in
    /// it goes (the server made that line the item's title), and the blank lines after it.
    public static func afterTitle(_ runs: [TelegramRun]) -> [TelegramRun] {
        var seenWords = false
        var out: [TelegramRun] = []
        var dropping = true
        for run in runs {
            guard dropping else {
                out.append(run)
                continue
            }
            var rest = Substring(run.text)
            while dropping, let newline = rest.firstIndex(of: "\n") {
                let line = rest[..<newline]
                if line.contains(where: { $0.isLetter || $0.isNumber }) { seenWords = true }
                rest = rest[rest.index(after: newline)...]
                if seenWords { dropping = false }
            }
            if dropping {
                if rest.contains(where: { $0.isLetter || $0.isNumber }) { seenWords = true }
                continue
            }
            if !rest.isEmpty { out.append(TelegramRun(String(rest), run.style, link: run.link)) }
        }
        // The blank lines between the title and the rest.
        while let first = out.first {
            let trimmed = first.text.drop(while: { $0 == "\n" || $0 == " " })
            if trimmed.isEmpty {
                out.removeFirst()
                continue
            }
            out[0].text = String(trimmed)
            break
        }
        while var last = out.last {
            let trimmed = String(last.text.reversed().drop(while: { $0.isWhitespace }).reversed())
            if trimmed.isEmpty {
                out.removeLast()
                continue
            }
            last.text = trimmed
            out[out.count - 1] = last
            break
        }
        return out
    }

    // MARK: Reading tags

    private struct Tag {
        let name: String
        let closing: Bool
        let attributes: String
        let end: Int
    }

    /// `<name ...>`, `</name>` or `<name/>` starting at `start`; nil when the `<` starts no tag
    /// (it is then kept as text, as `a < b` should be).
    private static func readTag(_ scalars: [Unicode.Scalar], from start: Int) -> Tag? {
        var index = start + 1
        var closing = false
        if index < scalars.count, scalars[index] == "/" {
            closing = true
            index += 1
        }
        let nameStart = index
        guard index < scalars.count, scalars[index].properties.isAlphabetic, scalars[index].isASCII else { return nil }
        while index < scalars.count, scalars[index].isASCII,
            scalars[index].properties.isAlphabetic || (48...57).contains(scalars[index].value) || scalars[index] == "-" || scalars[index] == "_"
        {
            index += 1
        }
        let name = String(String.UnicodeScalarView(scalars[nameStart..<index])).lowercased()
        let attributesStart = index
        // The rest of the tag: up to the next '>', never across another '<'.
        while index < scalars.count, scalars[index] != ">" {
            if scalars[index] == "<" { return nil }
            index += 1
        }
        guard index < scalars.count else { return nil }
        if attributesStart < index, !scalars[attributesStart].properties.isWhitespace, scalars[attributesStart] != "/" {
            return nil
        }
        var attributes = String(String.UnicodeScalarView(scalars[attributesStart..<index]))
        if attributes.hasSuffix("/") { attributes.removeLast() }
        return Tag(name: name, closing: closing, attributes: attributes, end: index + 1)
    }

    /// A link's address from its attributes, only when it is http, https or mailto.
    static func safeLink(_ attributes: String) -> URL? {
        guard let range = attributes.range(of: #"\shref\s*=\s*("[^"]*"|'[^']*'|[^\s"'>]+)"#, options: [.regularExpression, .caseInsensitive])
        else { return nil }
        var value = attributes[range].drop(while: { $0 != "=" }).dropFirst().trimmingCharacters(in: .whitespaces)
        if value.count >= 2, let first = value.first, first == "\"" || first == "'", value.last == first {
            value = String(value.dropFirst().dropLast())
        }
        let address = decode(value).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !address.contains(where: { $0.isWhitespace || $0.unicodeScalars.contains(where: { $0.properties.generalCategory == .control }) }),
            let url = URL(string: address), let scheme = url.scheme?.lowercased(), ["http", "https", "mailto"].contains(scheme)
        else { return nil }
        if scheme != "mailto", url.host?.isEmpty ?? true { return nil }
        return url
    }

    /// Entities as characters: the named few Telegram uses, and numbers.
    public static func decode(_ text: String) -> String {
        guard text.contains("&") else { return text }
        var out = ""
        var rest = Substring(text)
        while let amp = rest.firstIndex(of: "&") {
            out += rest[..<amp]
            let after = rest[rest.index(after: amp)...]
            if let semi = after.prefix(10).firstIndex(of: ";") {
                let name = String(after[..<semi])
                if let character = entity(name) {
                    out += character
                    rest = after[after.index(after: semi)...]
                    continue
                }
            }
            out += "&"
            rest = after
        }
        out += rest
        return out
    }

    private static func entity(_ name: String) -> String? {
        if let named = named[name.lowercased()] { return named }
        guard name.hasPrefix("#") else { return nil }
        let digits = name.dropFirst()
        let value: UInt32?
        if digits.first == "x" || digits.first == "X" {
            value = UInt32(digits.dropFirst(), radix: 16)
        } else {
            value = UInt32(digits, radix: 10)
        }
        guard let value, value > 0, let scalar = Unicode.Scalar(value) else { return nil }
        if scalar.properties.generalCategory == .control && scalar != "\n" && scalar != "\t" { return nil }
        return String(Character(scalar))
    }
}
