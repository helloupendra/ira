import Foundation

/// Ira's answer as the chat shows it: the markdown a model writes (bold, italics, inline code,
/// lists, line breaks) shown as such, never as stars and backticks; and never a link to click,
/// since the model wrote it and a link can lead anywhere.
public enum ChatText {
    public static func attributed(_ text: String) -> AttributedString {
        var options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        options.failurePolicy = .returnPartiallyParsedIfPossible
        guard var shown = try? AttributedString(markdown: bullets(text), options: options) else {
            return AttributedString(text)
        }
        let linked = shown.runs.filter { $0.link != nil || $0.imageURL != nil }.map(\.range)
        for range in linked {
            shown[range].link = nil
            shown[range].imageURL = nil
        }
        return shown
    }

    /// The signed changes in an answer ("−1.07%", "+0.42%", "-₹4,000"): where each is, in
    /// characters, and which way it went, so a look can colour them as the design does.
    public static func signedChanges(in text: String) -> [(offset: Int, length: Int, sign: Int)] {
        let pattern = #"(?<![\p{L}\p{N}])[+\-−–](?:₹\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s?%)"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return [] }
        let ns = text as NSString
        return regex.matches(in: text, range: NSRange(location: 0, length: ns.length)).compactMap { match in
            guard let range = Range(match.range, in: text) else { return nil }
            let offset = text.distance(from: text.startIndex, to: range.lowerBound)
            return (offset, text[range].count, text[range].first == "+" ? 1 : -1)
        }
    }

    /// A list item ("- item", "* item", "+ item") starts with a bullet instead.
    static func bullets(_ text: String) -> String {
        text.replacingOccurrences(of: #"(?m)^(\s*)[-*+]\s+"#, with: "$1• ", options: .regularExpression)
    }
}
