import AppKit
import IraKit
import SwiftUI

/// Sukoon on the Mac: a small island near the menu bar. The pearl and the words, large; a
/// line when Ira needs a yes; the context's offer; an urgent alert, warm. It comes when there
/// is something to show and goes when there is not.
struct SukoonIsland: View {
    @ObservedObject var stage: ModeStage
    @ObservedObject var deck: ModeDeck
    @ObservedObject var conversation: Conversation
    @ObservedObject var approvals: ApprovalMonitor
    let docks: ModeDocks
    let actions: ModeActions
    /// "⌥Space", and the wake phrase when "Hey Ira" listens.
    var hotKey: String
    var wakePhrase: String?
    @StateObject private var flow = ApprovalFlow()
    @FocusState private var pinFocused: Bool

    static let width: CGFloat = 520

    /// When an alert was filed, as its header says it: the time alone for today, "Yesterday" or the
    /// date before it otherwise, so an alert left from an earlier day never reads as just now.
    static func when(_ date: Date, now: Date = Date(), calendar: Calendar = .current) -> String {
        let time = date.formatted(date: .omitted, time: .shortened)
        if calendar.isDate(date, inSameDayAs: now) { return time }
        if let yesterday = calendar.date(byAdding: .day, value: -1, to: now), calendar.isDate(date, inSameDayAs: yesterday) {
            return "Yesterday \(time)"
        }
        return date.formatted(.dateTime.day().month(.abbreviated)) + ", " + time
    }

    enum Palette {
        static let card = Color(.sRGB, red: 18 / 255, green: 18 / 255, blue: 22 / 255, opacity: 0.86)
        static let edge = Color.white.opacity(0.12)
        static let ink = Color(hex: 0xF5F5F7)
        static let dim = Color(hex: 0x8E8E93)
        static let down = Color(hex: 0xFF7B72)
        static let up = Color(hex: 0x7EE787)
        static let urgent = Color(hex: 0xD93A2B)
    }

    var body: some View {
        VStack(alignment: .trailing, spacing: 14) {
            main
            if let action = conversation.waiting { approval(action) }
            if let offer = deck.suggestion { suggestion(offer) }
            if let banner = approvals.banner { control(banner) }
        }
        .frame(width: SukoonIsland.width)
        .padding(EdgeInsets(top: IslandRoot.top, leading: 26, bottom: 34, trailing: IslandRoot.trailing))
        .environment(\.colorScheme, .dark)
        .onHover { actions.hoverIsland($0) }
        .onChange(of: conversation.waiting?.id) { _, _ in flow.follow(conversation.waiting) }
        .onAppear { flow.follow(conversation.waiting) }
        .allowsHitTesting(stage.interactive(.sukoon))
    }

    // MARK: The cards

    private func card<Content: View>(_ index: Int, warm: Bool = false, @ViewBuilder _ content: () -> Content) -> some View {
        content()
            .modeBlock(stage, .sukoon, index)
            .padding(.vertical, 18)
            .padding(.horizontal, 22)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                ZStack {
                    RoundedRectangle(cornerRadius: 26).fill(.ultraThinMaterial)
                    RoundedRectangle(cornerRadius: 26).fill(Palette.card)
                    if warm {
                        // The top of the island tints warm, as the phone's screen does.
                        RoundedRectangle(cornerRadius: 26).fill(LinearGradient(
                            colors: [Color(hex: 0xFF7A68, opacity: 0.34), Color(hex: 0xFF7A68, opacity: 0)],
                            startPoint: .top, endPoint: UnitPoint(x: 0.5, y: 0.7)))
                    }
                    RoundedRectangle(cornerRadius: 26).strokeBorder(warm ? Color(hex: 0xFF7A68, opacity: 0.45) : Palette.edge, lineWidth: 1)
                }
                .shadow(color: .black.opacity(0.55), radius: 26, y: 14)
                .modeGround(stage, .sukoon))
    }

    private var main: some View {
        card(0, warm: deck.urgent != nil) {
            HStack(alignment: .center, spacing: 18) {
                pearl
                VStack(alignment: .leading, spacing: 4) {
                    words
                    if deck.urgent == nil, !waiting.isEmpty { categoryChips }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
                .onTapGesture { actions.openChat() }
            }
            .overlay(alignment: .topTrailing) {
                ModeSwitcher(
                    current: stage.shown, choose: actions.choose, ink: Palette.ink, faint: Palette.dim,
                    pill: Color.white.opacity(0.06), raised: Color.white.opacity(0.14), size: 18)
                    .offset(x: 8, y: -6)
                    .opacity(deck.urgent == nil ? 1 : 0)
            }
        }
    }

    /// The pearl in its well, where the object docks. A click talks to Ira.
    private var pearl: some View {
        let size: CGFloat = 56
        let canvas = CGFloat(IraObject.canvas(for: .sukoon, width: Double(size)))
        return ZStack {
            Circle().fill(Color.black.opacity(0.28)).frame(width: size + 12, height: size + 12)
            Circle().strokeBorder(Color.white.opacity(0.10), lineWidth: 1).frame(width: size + 12, height: size + 12)
            Color.clear
                .frame(width: size, height: size)
                .overlay {
                    LiveObject(mode: .sukoon, warm: deck.urgent != nil, running: deck.islandShown && stage.change == nil)
                        .frame(width: canvas, height: canvas)
                        .opacity(stage.objectOpacity(.sukoon))
                        .allowsHitTesting(false)
                }
                .modeDock(.sukoon, docks)
        }
        .frame(width: size + 12, height: size + 12)
        .contentShape(Circle())
        .onTapGesture { actions.toggleMic() }
        .help(conversation.listening ? "Stop listening" : "Talk to Ira")
        .accessibilityElement()
        .accessibilityLabel(conversation.listening ? "Stop listening" : "Talk to Ira")
        .accessibilityAddTraits(.isButton)
    }

    private func small(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 13))
            .foregroundStyle(Palette.dim)
            .lineLimit(2)
            .padding(.trailing, 92)
    }

    private func large(_ text: AttributedString, lines: Int = 6, size: CGFloat = 20) -> some View {
        Text(text)
            .font(.system(size: size, weight: .semibold))
            .kerning(-0.4)
            .lineSpacing(1)
            .foregroundStyle(Palette.ink)
            .lineLimit(lines)
            .truncationMode(.tail)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// What the island says now: an urgent alert; what Ira hears; the question and its answer;
    /// an event; or, with nothing yet, how to talk to it.
    @ViewBuilder private var words: some View {
        if let urgent = deck.urgent {
            small((urgent.place ?? "Urgent") + (urgent.at.map { " · " + SukoonIsland.when(Date(timeIntervalSince1970: $0)) } ?? ""))
            large(AnswerText.attributed(urgent.title.isEmpty ? urgent.text : urgent.title, down: Palette.down, up: Palette.up), lines: 4, size: 17)
            if !urgent.title.isEmpty && !urgent.text.isEmpty {
                Text(urgent.text).font(.system(size: 13)).foregroundStyle(Palette.dim).lineLimit(2)
            }
            HStack(spacing: 10) {
                if let category = urgent.category, category != "Market" {
                    // Not the market's: look at it where it was filed.
                    Button { actions.openCategory(category) } label: {
                        islandButton("Dekho", filled: true, fill: Palette.urgent, ink: .white, width: nil)
                    }
                    .buttonStyle(.plain)
                } else {
                    Button { actions.choose(.market) } label: {
                        islandButton("Market mode kholo", filled: true, fill: Palette.urgent, ink: .white, width: nil)
                    }
                    .buttonStyle(.plain)
                }
                Button { actions.dismissUrgent() } label: {
                    islandButton("Theek hai", filled: false, width: nil)
                }
                .buttonStyle(.plain)
            }
            .padding(.top, 10)
        } else if conversation.listening && conversation.mode != .speaking {
            small(conversation.mode == .hearing ? "Hearing you" : conversation.busy ? "Thinking · still listening" : "Listening")
            if !conversation.caption.isEmpty {
                large(AttributedString(conversation.caption), lines: 4)
            } else {
                Text("Speak now").font(.system(size: 20, weight: .semibold)).foregroundStyle(Palette.dim)
            }
        } else {
            let exchange = conversation.lastExchange
            if let question = exchange.question {
                small(question)
                if let answer = exchange.answer, !answer.text.isEmpty {
                    large(AnswerText.attributed(answer.text, down: Palette.down, up: Palette.up))
                } else if conversation.busy {
                    Text(conversation.stalled ? "Still waiting…" : conversation.step)
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(Palette.dim)
                } else if let notice = conversation.notice {
                    Text(notice).font(.system(size: 14)).foregroundStyle(Palette.dim).lineLimit(3)
                }
            } else if let event = deck.events.first {
                small(event.title)
                large(AttributedString(event.text.isEmpty ? event.title : event.text), lines: 3)
            } else {
                small("Sukoon · normal")
                Text(wakePhrase.map { "Say “\($0)”, or press \(hotKey)." } ?? "Press \(hotKey) to talk to Ira.")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(Palette.ink)
            }
        }
    }

    /// The categories with something new, as the design's island shows them: "Market 2".
    private var waiting: [FeedCategory] { deck.feed.filter { $0.unread > 0 || $0.high > 0 } }

    private var categoryChips: some View {
        HStack(spacing: 8) {
            ForEach(waiting) { category in
                Button { actions.openCategory(category.name) } label: {
                    HStack(spacing: 6) {
                        Text(category.name).foregroundStyle(Palette.ink.opacity(0.85))
                        Text("\(max(category.unread, category.high))")
                            .fontWeight(.semibold)
                            .foregroundStyle(category.high > 0 ? Palette.down : Palette.up)
                    }
                    .font(.system(size: 13))
                    .padding(.horizontal, 11)
                    .padding(.vertical, 5)
                    .background(Capsule().fill(Color.white.opacity(0.07)))
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .help("Open \(category.name) in Ira's window")
            }
        }
        .padding(.top, 8)
    }

    private func islandButton(_ title: String, filled: Bool, fill: Color = Palette.ink, ink: Color = .black, width: CGFloat? = 84) -> some View {
        Text(title)
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(filled ? ink : Palette.ink)
            .padding(.horizontal, width == nil ? 20 : 0)
            .frame(width: width, height: 42)
            .background(Capsule().fill(filled ? fill : Color.clear))
            .overlay(Capsule().strokeBorder(filled ? Color.clear : Color.white.opacity(0.16), lineWidth: 1))
            .contentShape(Capsule())
    }

    private func approval(_ action: PendingAction) -> some View {
        card(1) {
            VStack(alignment: .leading, spacing: 12) {
                HStack(alignment: .center, spacing: 16) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Ira needs your yes").font(.system(size: 13)).foregroundStyle(Palette.dim)
                        Text(action.summary)
                            .font(.system(size: 20, weight: .semibold))
                            .kerning(-0.4)
                            .foregroundStyle(Palette.ink)
                            .lineLimit(3)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer(minLength: 8)
                    if !flow.askingPin {
                        Button { flow.yes(action, conversation); pinFocused = action.tier >= 3 } label: {
                            islandButton("Yes", filled: true)
                        }
                        .buttonStyle(.plain)
                        .help(action.tier >= 3 ? "Yes, with your PIN" : "Yes")
                        Button { flow.no(action, conversation) } label: { islandButton("No", filled: false) }
                            .buttonStyle(.plain)
                    }
                }
                if flow.askingPin {
                    HStack(alignment: .top) {
                        PinRow(
                            action: action, flow: flow, conversation: conversation, ink: Palette.ink, faint: Palette.dim,
                            line: Color.white.opacity(0.16), accent: Palette.ink, accentInk: .black, focus: $pinFocused)
                        Spacer()
                        Button { flow.no(action, conversation) } label: { islandButton("No", filled: false) }
                            .buttonStyle(.plain)
                    }
                }
                if let answer = flow.answer {
                    Text(answer).font(.system(size: 13)).foregroundStyle(Palette.ink)
                }
            }
        }
    }

    private func suggestion(_ offer: ModeSuggestion) -> some View {
        card(2) {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 8) {
                    ModeGlyph(mode: offer.mode, size: 13).foregroundStyle(Palette.dim)
                    Text("\(offer.mode.label) · \(offer.mode.mood)").font(.system(size: 13)).foregroundStyle(Palette.dim)
                }
                Text(offer.text)
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(Palette.ink)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 10) {
                    Button { actions.accept(false) } label: { islandButton("Haan", filled: true) }.buttonStyle(.plain)
                    Button { actions.dismissSuggestion() } label: { islandButton("Abhi nahi", filled: false, width: nil) }.buttonStyle(.plain)
                    if offer.daily {
                        Button { actions.accept(true) } label: { islandButton("Roz khud karo", filled: false, width: nil) }
                            .buttonStyle(.plain)
                            .help("Market mode by itself at every open, until the close")
                    }
                }
            }
        }
    }

    private func control(_ banner: String) -> some View {
        card(3) {
            HStack(spacing: 10) {
                Image(systemName: "hand.point.up.left.fill").foregroundStyle(Color(hex: 0xFFB078))
                Text(banner).font(.system(size: 13)).foregroundStyle(Palette.ink)
                Spacer()
                Button { Task { await approvals.stop() } } label: { islandButton("Stop", filled: false, width: 70) }
                    .buttonStyle(.plain)
                    .help("End it now: the next step asks for your PIN again.")
            }
        }
    }
}

/// The island's panel: borderless, near the menu bar, on every Space, and never the app in
/// front (the PIN field may still take the keyboard).
final class IslandPanel: NSPanel {
    init() {
        super.init(
            contentRect: NSRect(x: 0, y: 0, width: SukoonIsland.width + 40, height: 160),
            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = .statusBar
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        becomesKeyOnlyIfNeeded = true
        isMovable = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        appearance = NSAppearance(named: .darkAqua)
        title = "Ira · Sukoon"
    }

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

/// The island, with its size reported so its panel fits it, and the words it shows kept current.
struct IslandRoot: View {
    let island: SukoonIsland
    @ObservedObject var words: ModeWindowModel
    let resized: (CGSize) -> Void

    /// The island's margins for its shadow: little above and to the right, so the panel sits
    /// close under the menu bar.
    static let top: CGFloat = 6
    static let trailing: CGFloat = 14

    var body: some View {
        island.withWords(hotKey: words.hotKey, wakePhrase: words.wakePhrase)
            .fixedSize()
            .background(GeometryReader { geometry in
                Color.clear.preference(key: IslandSize.self, value: geometry.size)
            })
            .onPreferenceChange(IslandSize.self) { size in resized(size) }
            // Pinned to the panel's top right: if the panel is a frame behind a taller island (an
            // urgent alert arriving), the cut falls on the shadow margin below, not on the words.
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
    }
}

struct IslandSize: PreferenceKey {
    static let defaultValue = CGSize.zero
    static func reduce(value: inout CGSize, nextValue: () -> CGSize) { value = nextValue() }
}

extension SukoonIsland {
    func withWords(hotKey: String, wakePhrase: String?) -> SukoonIsland {
        var copy = self
        copy.hotKey = hotKey
        copy.wakePhrase = wakePhrase
        return copy
    }
}
