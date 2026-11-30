import AppKit
import IraKit
import SwiftUI

/// Times in the feed: India's clock, whatever this Mac's zone, with the date.
enum FeedTime {
    static let zone = TimeZone(identifier: "Asia/Kolkata") ?? .current

    private static func formatter(_ format: String) -> DateFormatter {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = zone
        formatter.dateFormat = format
        return formatter
    }

    private static let clock = formatter("HH:mm")
    private static let day = formatter("EEE d MMM")
    private static let dayYear = formatter("EEE d MMM yyyy")
    private static let whole = formatter("EEE d MMM yyyy, HH:mm:ss")

    static var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone
        return calendar
    }

    /// "11:18".
    static func time(_ at: Double) -> String { clock.string(from: Date(timeIntervalSince1970: at)) }

    /// "Today · Mon 30 Nov", "Yesterday · Sun 29 Nov", "Fri 27 Nov", "Tue 30 Dec 2025".
    static func day(_ at: Double, now: Date = Date()) -> String {
        let date = Date(timeIntervalSince1970: at)
        let calendar = calendar
        if calendar.isDate(date, inSameDayAs: now) { return "Today · " + day.string(from: date) }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) {
            return "Yesterday · " + day.string(from: date)
        }
        let sameYear = calendar.component(.year, from: date) == calendar.component(.year, from: now)
        return (sameYear ? day : dayYear).string(from: date)
    }

    /// "Mon 30 Nov 2026, 11:18:05 IST", for a tooltip.
    static func full(_ at: Double) -> String { whole.string(from: Date(timeIntervalSince1970: at)) + " IST" }

    static func dayKey(_ at: Double) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: Date(timeIntervalSince1970: at))
        return "\(parts.year ?? 0)-\(parts.month ?? 0)-\(parts.day ?? 0)"
    }
}

/// A feed item's Telegram text as styled words: only what `TelegramText` allowed through.
enum FeedText {
    static func attributed(_ runs: [TelegramRun], size: CGFloat = 13.5) -> AttributedString {
        var out = AttributedString()
        for run in runs {
            var piece = AttributedString(run.text)
            let mono = run.style.contains(.code) || run.style.contains(.pre)
            var font = Font.system(size: mono ? size - 1 : size, weight: run.style.contains(.bold) ? .semibold : .regular, design: mono ? .monospaced : .default)
            if run.style.contains(.italic) || run.style.contains(.quote) { font = font.italic() }
            piece.font = font
            if run.style.contains(.underline) { piece.underlineStyle = .single }
            if run.style.contains(.strike) { piece.strikethroughStyle = .single }
            if run.style.contains(.code) { piece.backgroundColor = Presence.line }
            if run.style.contains(.quote) { piece.foregroundColor = Presence.muted }
            if let link = run.link {
                piece.link = link
                piece.foregroundColor = Presence.green
                piece.underlineStyle = .single
            }
            out += piece
        }
        return out
    }

    /// What opens under an item's title: the rest of its text, styled; or its plain body.
    static func body(_ item: FeedItem) -> AttributedString? {
        let rest = TelegramText.afterTitle(TelegramText.runs(item.text))
        if !rest.isEmpty { return attributed(rest) }
        return item.body.isEmpty ? nil : AttributedString(item.body)
    }
}

/// The ask line's own text (SwiftUI's @State is a macro this toolchain may not have).
final class FeedFormState: ObservableObject {
    @Published var entry = ""
    /// Every question asked here, not only the latest.
    @Published var allTalk = false
}

/// A category of the feed in the window: its sections as chips, its items newest first, and
/// Ira at its foot, answering from it.
struct FeedPane: View {
    @ObservedObject var feed: FeedModel
    let name: String
    let assistant: String
    @StateObject private var form = FeedFormState()
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 0) {
            chips
            Rectangle().fill(Presence.line).frame(height: 1)
            timeline
            foot
        }
        .background(Presence.bg.ignoresSafeArea())
        .navigationTitle(name)
        .navigationSubtitle(subtitle)
        .onAppear { arrive() }
        .onChange(of: name) { _, _ in arrive() }
        .onChange(of: feed.available) { _, _ in arrive() }
    }

    private func arrive() {
        if feed.category != name {
            feed.open(name)
        } else {
            feed.viewed()
        }
    }

    private var category: FeedCategory? { feed.book.category(name) }

    private var subtitle: String {
        guard let category else { return "Times in IST" }
        var parts: [String] = []
        if category.high > 0 { parts.append("\(category.high) waiting for you") }
        parts.append(category.count == 1 ? "1 message" : "\(category.count) messages")
        parts.append("times in IST")
        return parts.joined(separator: " · ")
    }

    // MARK: Sections

    private var chips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                FeedChip(label: "All", count: unreadDots(nil), high: category?.high ?? 0, selected: feed.section == nil) {
                    feed.open(name, section: nil)
                }
                ForEach(category?.sections ?? []) { section in
                    FeedChip(label: section.name, count: unreadDots(section.name), high: section.high, selected: feed.section == section.name) {
                        feed.open(name, section: section.name)
                    }
                }
            }
            .padding(.horizontal, 24)
            .padding(.vertical, 12)
        }
    }

    /// A chip's count: what is unread there, as the server counts it.
    private func unreadDots(_ section: String?) -> Int {
        guard let category else { return 0 }
        guard let section else { return category.unread }
        return category.section(section)?.unread ?? 0
    }

    // MARK: The items

    private var timeline: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if let problem = feed.problem {
                        Text(problem)
                            .font(Presence.secondary)
                            .foregroundStyle(Presence.warn)
                            .padding(.vertical, 10)
                    }
                    if feed.items.isEmpty {
                        empty
                    }
                    ForEach(Array(days.enumerated()), id: \.element.key) { index, day in
                        Text(day.label.uppercased())
                            .font(Presence.label)
                            .tracking(1.1)
                            .foregroundStyle(Presence.faint)
                            .padding(.top, index == 0 ? 14 : 26)
                            .padding(.bottom, 6)
                        ForEach(day.items) { item in
                            FeedItemRow(
                                item: item, showSection: feed.section == nil, unread: feed.unreadIDs.contains(item.id),
                                arrived: feed.arrivedIDs[item.id], expanded: feed.expanded.contains(item.id),
                                answering: feed.answering.contains(item.id),
                                toggle: { toggle(item.id) },
                                answer: { Task { await feed.answer(item.id) } })
                                .id(item.id)
                                .onAppear { if item.id == feed.items.last?.id { Task { await feed.loadOlder() } } }
                        }
                    }
                    if feed.hasMore {
                        Button(feed.loading ? "Loading…" : "Older") { Task { await feed.loadOlder() } }
                            .buttonStyle(PillButtonStyle())
                            .disabled(feed.loading)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 18)
                    }
                }
                .padding(.horizontal, 28)
                .padding(.bottom, 16)
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .onChange(of: feed.focus) { _, id in
                guard let id else { return }
                withAnimation { proxy.scrollTo(id, anchor: .center) }
                feed.focus = nil
            }
        }
        .animation(.easeOut(duration: 0.2), value: feed.items.map(\.id))
    }

    @ViewBuilder private var empty: some View {
        if feed.loading {
            ProgressView().controlSize(.small).frame(maxWidth: .infinity).padding(.top, 60)
        } else if feed.problem == nil {
            VStack(spacing: 8) {
                Text(name).font(Presence.serif(26)).foregroundStyle(Presence.ink)
                Text("Nothing has arrived yet.").font(Presence.secondary).foregroundStyle(Presence.muted)
            }
            .frame(maxWidth: .infinity)
            .padding(.top, 70)
        }
    }

    private struct Day {
        let key: String
        let label: String
        var items: [FeedItem]
    }

    private var days: [Day] {
        var out: [Day] = []
        let now = Date()
        for item in feed.items {
            let key = FeedTime.dayKey(item.at)
            if out.last?.key == key {
                out[out.count - 1].items.append(item)
            } else {
                out.append(Day(key: key, label: FeedTime.day(item.at, now: now), items: [item]))
            }
        }
        return out
    }

    private func toggle(_ id: Int) {
        if feed.expanded.contains(id) { feed.expanded.remove(id) } else { feed.expanded.insert(id) }
    }

    // MARK: Asking from inside it

    /// The latest question and its answer under the items (every one on asking for them),
    /// scrolling only when they are taller than the space kept for them.
    private var foot: some View {
        let talk = feed.talk(name)
        return VStack(spacing: 0) {
            Rectangle().fill(Presence.line).frame(height: 1)
            if !talk.lines.isEmpty {
                ScrollViewReader { proxy in
                    CappedHeight(cap: 270) {
                        ScrollView { talkLines(talk) }
                    }
                    .onAppear { if let last = talk.lines.last { proxy.scrollTo(last.id, anchor: .bottom) } }
                    .onChange(of: talk.lines) { _, lines in
                        if let last = lines.last { withAnimation { proxy.scrollTo(last.id, anchor: .bottom) } }
                    }
                }
            }
            askPill(talk.busy)
                .frame(maxWidth: 760)
                .padding(.horizontal, 24)
                .padding(.vertical, 14)
        }
    }

    private func talkLines(_ talk: FeedTalk) -> some View {
        let earlier = talk.lines.count - 2
        let shown = form.allTalk ? talk.lines : Array(talk.lines.suffix(2))
        return VStack(alignment: .leading, spacing: 14) {
            if earlier > 0 {
                Button(form.allTalk ? "Only the latest" : (earlier == 1 ? "1 earlier line" : "\(earlier) earlier lines")) {
                    form.allTalk.toggle()
                }
                .buttonStyle(.plain)
                .font(.system(size: 12))
                .foregroundStyle(Presence.muted)
            }
            ForEach(shown) { line in
                FeedTalkRow(line: line, busy: talk.busy && line.id == talk.lines.last?.id, feed: feed).id(line.id)
            }
        }
        .padding(.horizontal, 28)
        .padding(.vertical, 14)
        .frame(maxWidth: 820)
        .frame(maxWidth: .infinity)
    }

    private func askPill(_ busy: Bool) -> some View {
        HStack(spacing: 10) {
            TextField("Ask \(assistant) about \(feed.section.map { "\(name) · \($0)" } ?? name)…", text: $form.entry, axis: .vertical)
                .textFieldStyle(.plain)
                .font(Presence.body)
                .foregroundStyle(Presence.ink)
                .lineLimit(1...4)
                .focused($focused)
                .focusEffectDisabled()
                .onSubmit(send)
            Button(action: send) {
                Image(systemName: busy ? "ellipsis" : "arrow.up")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(.white)
                    .frame(width: 36, height: 36)
                    .background(Circle().fill(Presence.greenDeep))
            }
            .buttonStyle(.plain)
            .disabled(busy || form.entry.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            .help("Ask from inside \(name): the answer stays here")
            .accessibilityLabel("Ask")
        }
        .padding(.leading, 20)
        .padding(.trailing, 6)
        .padding(.vertical, 6)
        .background(Capsule().fill(Presence.raised))
        .overlay(Capsule().strokeBorder(Presence.line, lineWidth: 1))
    }

    private func send() {
        let text = form.entry
        guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, !feed.talk(name).busy else { return }
        form.entry = ""
        feed.ask(text)
    }
}

/// As tall as what it holds, up to `cap`: past that, the scroll view inside it scrolls.
struct CappedHeight: Layout {
    let cap: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let child = subviews.first else { return .zero }
        let ideal = child.sizeThatFits(ProposedViewSize(width: proposal.width, height: nil))
        return CGSize(width: proposal.width ?? ideal.width, height: min(ideal.height, cap))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, proposal: ProposedViewSize(width: bounds.width, height: bounds.height))
    }
}

/// A section chip: its name and what is unread in it; red while a high item there waits.
struct FeedChip: View {
    let label: String
    let count: Int
    var high = 0
    let selected: Bool
    let choose: () -> Void

    var body: some View {
        Button(action: choose) {
            HStack(spacing: 6) {
                Text(label)
                    .font(.system(size: 13, weight: selected ? .semibold : .regular))
                    .foregroundStyle(selected ? Presence.bg : Presence.ink)
                if count > 0 || high > 0 {
                    Text("\(max(count, high))")
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundStyle(high > 0 ? (selected ? Color(hex: 0xFF9C8F) : Presence.down) : (selected ? Color(hex: 0x7EE8C4) : Presence.green))
                }
            }
            .padding(.horizontal, 13)
            .padding(.vertical, 6)
            .background(Capsule().fill(selected ? Presence.ink : Presence.card))
            .overlay(Capsule().strokeBorder(selected ? Color.clear : Presence.line, lineWidth: 1))
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(count > 0 ? "\(label), \(count) new" : label)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// One item: its time and section, its title, and its body on open. Read, unread, just
/// arrived, warn and high each look their own; a high one waits for "Theek hai".
struct FeedItemRow: View {
    let item: FeedItem
    let showSection: Bool
    let unread: Bool
    let arrived: Date?
    let expanded: Bool
    let answering: Bool
    let toggle: () -> Void
    let answer: () -> Void

    private var tint: Color? {
        switch item.severity {
        case .high: return Presence.down
        case .warn: return Presence.warn
        case .info: return nil
        }
    }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Circle()
                .fill(item.waiting ? Presence.down : Presence.green)
                .frame(width: 7, height: 7)
                .opacity(unread || item.waiting ? 1 : 0)
                .padding(.top, 5)
            VStack(alignment: .leading, spacing: 5) {
                meta
                Text(item.title.isEmpty ? "(no words)" : item.title)
                    .font(.system(size: 15, weight: unread || item.waiting ? .semibold : .regular))
                    .foregroundStyle(item.severity == .high ? Presence.down : Presence.ink)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                if expanded {
                    if let body = FeedText.body(item) {
                        Text(body)
                            .font(.system(size: 13.5))
                            .lineSpacing(3)
                            .foregroundStyle(Presence.ink.opacity(0.85))
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                            .padding(.top, 2)
                    }
                } else if !item.body.isEmpty {
                    Text(item.body.replacingOccurrences(of: "\n", with: " · "))
                        .font(.system(size: 13))
                        .foregroundStyle(Presence.muted)
                        .lineLimit(1)
                }
                if item.waiting {
                    HStack(spacing: 10) {
                        Button(answering ? "Answering…" : "Theek hai", action: answer)
                            .buttonStyle(FeedAnswerStyle())
                            .disabled(answering)
                        Text("Waits for your answer; reading it is not enough.")
                            .font(.system(size: 12))
                            .foregroundStyle(Presence.muted)
                    }
                    .padding(.top, 4)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 12)
        .background(tint.map { RoundedRectangle(cornerRadius: 8).fill($0.opacity(item.severity == .high ? 0.09 : 0.06)) })
        .overlay(alignment: .leading) {
            if let tint { Rectangle().fill(tint).frame(width: 3).clipShape(RoundedRectangle(cornerRadius: 1.5)) }
        }
        .overlay(alignment: .bottom) { Rectangle().fill(Presence.line).frame(height: 1) }
        .contentShape(Rectangle())
        .onTapGesture(perform: toggle)
        .help(FeedTime.full(item.at) + (expanded ? "" : " · click to read it all"))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
    }

    private var meta: some View {
        HStack(spacing: 8) {
            Text(FeedTime.time(item.at))
                .font(.system(size: 11.5, design: .monospaced))
                .foregroundStyle(tint ?? Presence.muted)
            if showSection {
                Text(item.section)
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(tint ?? Presence.muted)
            }
            if arrived != nil {
                HStack(spacing: 4) {
                    Circle().fill(Presence.green).frame(width: 5, height: 5)
                    Text("now").font(.system(size: 11.5, design: .monospaced))
                }
                .foregroundStyle(Presence.green)
            }
            switch item.severity {
            case .high: mark(item.acked ? "High · answered" : "High", Presence.down)
            case .warn: mark("Warn", Presence.warn)
            case .info: EmptyView()
            }
        }
    }

    private func mark(_ text: String, _ color: Color) -> some View {
        Text(text.uppercased())
            .font(.system(size: 10, weight: .semibold))
            .tracking(0.8)
            .foregroundStyle(color)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(color.opacity(0.55), lineWidth: 1))
    }
}

/// "Theek hai": filled, in the alert's red.
struct FeedAnswerStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Color.white)
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
            .background(Capsule().fill(Color(hex: 0xC2412F)))
            .opacity(configuration.isPressed ? 0.75 : 1)
            .contentShape(Capsule())
    }
}

/// A line of a category's conversation; Ira's answers name the items they used.
struct FeedTalkRow: View {
    let line: FeedTalkLine
    let busy: Bool
    @ObservedObject var feed: FeedModel

    private static let yours = UnevenRoundedRectangle(
        topLeadingRadius: 16, bottomLeadingRadius: 16, bottomTrailingRadius: 5, topTrailingRadius: 16)

    var body: some View {
        switch line.role {
        case .you:
            HStack {
                Spacer(minLength: 80)
                Text(line.text)
                    .font(Presence.body)
                    .foregroundStyle(Presence.ink)
                    .textSelection(.enabled)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .background(FeedTalkRow.yours.fill(Presence.raised))
                    .overlay(FeedTalkRow.yours.strokeBorder(Presence.line, lineWidth: 1))
            }
        case .ira:
            HStack(alignment: .top, spacing: 10) {
                Lens(size: 22, thinking: busy && line.text.isEmpty)
                VStack(alignment: .leading, spacing: 8) {
                    if line.text.isEmpty && busy {
                        Text("Reading the feed…").font(Presence.body).foregroundStyle(Presence.muted)
                    } else {
                        Text(ChatText.attributed(line.text))
                            .font(Presence.body)
                            .lineSpacing(4)
                            .foregroundStyle(Presence.ink)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    if !line.cites.isEmpty { cites }
                }
                .padding(.top, 2)
            }
        case .note:
            Text(line.text)
                .font(Presence.secondary)
                .foregroundStyle(Presence.muted)
                .padding(.leading, 32)
        }
    }

    private var cites: some View {
        HStack(spacing: 6) {
            Text(line.cites.count == 1 ? "from 1 item" : "from \(line.cites.count) items")
                .font(.system(size: 12))
                .foregroundStyle(Presence.faint)
            ForEach(line.cites.prefix(8), id: \.self) { id in
                Button {
                    Task { await feed.show(id) }
                } label: {
                    Text(label(id))
                        .font(Presence.mono)
                        .foregroundStyle(Presence.muted)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Presence.line, lineWidth: 1))
                }
                .buttonStyle(.plain)
                .help("Show this item")
            }
        }
    }

    private func label(_ id: Int) -> String {
        guard let item = feed.item(id) else { return "#\(id)" }
        return "\(FeedTime.time(item.at)) \(item.section)"
    }
}
