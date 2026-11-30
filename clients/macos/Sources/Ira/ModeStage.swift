import AppKit
import IraKit
import SwiftUI

/// The look on screen and the change being played to another, frame by frame: every view
/// that moves in a change reads it here (docs/design/modes.md; the timings are `ModeSwitch`).
@MainActor
final class ModeStage: ObservableObject {
    struct Change: Equatable {
        let from: IraMode
        let to: IraMode
        /// Less motion asked for: a 220 ms cross-fade, nothing travels.
        let reduced: Bool

        /// Between the island and the window: their own fading carries the looks, so the looks'
        /// blocks need not fade as well under less motion.
        var crossing: Bool { (from == .sukoon) != (to == .sukoon) }
    }

    @Published private(set) var shown: IraMode = .sukoon
    @Published private(set) var change: Change?
    /// Milliseconds into the change.
    @Published private(set) var ms: Double = 0
    /// Where the object is now in each look's own coordinates (top-left), while it travels:
    /// the new look's background spreads from there.
    @Published var spreadFrom: [IraMode: CGPoint] = [:]
    /// How far the spread must reach to cover each look, points.
    @Published var spreadSize: [IraMode: CGFloat] = [:]

    func show(_ mode: IraMode) {
        change = nil
        ms = 0
        shown = mode
    }

    func begin(from: IraMode, to: IraMode, reduced: Bool) {
        change = Change(from: from, to: to, reduced: reduced)
        ms = 0
        shown = to
    }

    func advance(_ ms: Double) {
        self.ms = ms
    }

    func end() {
        change = nil
        ms = 0
        spreadFrom = [:]
    }

    /// Whether a look is drawn at all now.
    func present(_ look: IraMode) -> Bool {
        look == shown || change?.from == look || change?.to == look
    }

    /// The `index`th block of a look: how much of it shows and how far it is from its place.
    func block(_ look: IraMode, _ index: Int) -> (opacity: Double, offset: Double) {
        guard let change else { return look == shown ? (1, 0) : (0, 0) }
        if change.reduced {
            if change.crossing { return look == change.to || look == change.from ? (1, 0) : (0, 0) }
            let b = ModeSwitch.fade(ms)
            return look == change.to ? (b, 0) : look == change.from ? (1 - b, 0) : (0, 0)
        }
        if look == change.to { return ModeSwitch.arriving(index, ms) }
        if look == change.from { return ModeSwitch.leaving(ms) }
        return (0, 0)
    }

    /// The look's own object: drawn at rest; carried by the overlay while it travels; faded
    /// in place under less motion.
    func objectOpacity(_ look: IraMode) -> Double {
        guard let change else { return look == shown ? 1 : 0 }
        guard change.reduced else { return 0 }
        let faded = ModeSwitch.fadedObject(ms, from: change.from, to: change.to)
        return faded.mode == look ? faded.opacity : 0
    }

    enum Ground: Equatable {
        case hidden
        case full
        case faded(Double)
        /// The new background inside a soft circle growing from the object.
        case spreading(centre: CGPoint, reach: CGFloat)
    }

    /// The look's background now.
    func ground(_ look: IraMode) -> Ground {
        guard let change else { return look == shown ? .full : .hidden }
        if look == change.from { return .full }
        guard look == change.to else { return .hidden }
        if change.reduced { return change.crossing ? .full : .faded(ModeSwitch.fade(ms)) }
        guard ms < ModeSwitch.background, let centre = spreadFrom[look] else { return .full }
        return .spreading(centre: centre, reach: CGFloat(ModeSwitch.spread(ms)) * (spreadSize[look] ?? 1400))
    }

    /// The look takes clicks: not while it leaves.
    func interactive(_ look: IraMode) -> Bool {
        guard let change else { return look == shown }
        return look == change.to
    }
}

/// One frame of a change between two places: where the object is, how big, its shape, and
/// how much of the old and new surfaces (the island, the window) shows. Any coordinates, as
/// long as both docks use the same; the controller plays it on screen, a picture draws it.
struct ChangeFrame {
    let centre: CGPoint
    /// The drawing's 300-unit square, in points.
    let size: CGFloat
    let state: IraObject.State
    /// The surfaces, when the change goes between the island and the window.
    let fromAlpha: CGFloat
    let toAlpha: CGFloat

    static func at(
        _ ms: Double, from: IraMode, to: IraMode, fromDock a: CGRect, toDock b: CGRect, fromWasShown: Bool,
        t: Double, palette: [IraObject.RGB] = IraObject.pearl
    ) -> ChangeFrame {
        let state = IraObject.blend(IraObject.shape(from, t: t, palette: palette), IraObject.shape(to, t: t, palette: palette), ModeSwitch.shape(ms))
        let travel = CGFloat(ModeSwitch.travel(ms))
        let centre = CGPoint(x: a.midX + (b.midX - a.midX) * travel, y: a.midY + (b.midY - a.midY) * travel)
        let start = CGFloat(IraObject.canvas(for: from, width: Double(a.width)))
        let end = CGFloat(IraObject.canvas(for: to, width: Double(b.width)))
        let spread = CGFloat(ModeSwitch.spread(ms))
        return ChangeFrame(
            centre: centre, size: start + (end - start) * travel, state: state,
            fromAlpha: fromWasShown ? 1 - spread : 0, toAlpha: min(1, spread * 1.6))
    }
}

/// A look's content block: it leaves in 180 ms, and arrives in its turn.
struct ModeBlock: ViewModifier {
    @ObservedObject var stage: ModeStage
    let look: IraMode
    let index: Int

    func body(content: Content) -> some View {
        let state = stage.block(look, index)
        content
            .opacity(state.opacity)
            .offset(y: state.offset)
    }
}

/// A look's background: whole, faded, or spreading from the object in a soft circle.
struct ModeGround: ViewModifier {
    @ObservedObject var stage: ModeStage
    let look: IraMode

    func body(content: Content) -> some View {
        switch stage.ground(look) {
        case .hidden:
            content.opacity(0)
        case .full:
            content
        case .faded(let amount):
            content.opacity(amount)
        case .spreading(let centre, let reach):
            content.mask {
                GeometryReader { geometry in
                    let edge = max(reach, 1)
                    RadialGradient(
                        stops: [
                            .init(color: .black, location: max(0, (edge - 60) / edge)),
                            .init(color: .clear, location: 1),
                        ],
                        center: UnitPoint(x: centre.x / max(geometry.size.width, 1), y: centre.y / max(geometry.size.height, 1)),
                        startRadius: 0, endRadius: edge)
                }
            }
        }
    }
}

extension View {
    func modeBlock(_ stage: ModeStage, _ look: IraMode, _ index: Int) -> some View {
        modifier(ModeBlock(stage: stage, look: look, index: index))
    }

    func modeGround(_ stage: ModeStage, _ look: IraMode) -> some View {
        modifier(ModeGround(stage: stage, look: look))
    }

    /// Where this look's object sits: its frame is kept so a change knows where to travel.
    func modeDock(_ look: IraMode, _ docks: ModeDocks) -> some View {
        background(GeometryReader { geometry in
            let frame = geometry.frame(in: .global)
            Color.clear
                .onAppear { docks.rects[look] = frame }
                .onChange(of: frame) { _, frame in docks.rects[look] = frame }
        })
    }
}

/// Where each look's object sits, in its window's coordinates (top-left, as SwiftUI's global
/// space is): not published, so moving a window never redraws a look.
final class ModeDocks {
    var rects: [IraMode: CGRect] = [:]
}

/// How the price feed is doing, for the looks.
enum MarketReading: Equatable {
    /// Not asked yet.
    case unknown
    /// The server has no feed (404): the market pane is left out.
    case notSetUp
    case fresh(MarketFeed)
    /// The feed stopped answering; this is the last it said.
    case stale(MarketFeed)
    /// The feed is down and nothing came before.
    case down

    var feed: MarketFeed? {
        switch self {
        case .fresh(let feed), .stale(let feed): return feed
        default: return nil
        }
    }
}

/// A coding task on this Mac, as the looks show it.
struct TaskRow: Identifiable, Equatable {
    let id: String
    let title: String
    let agent: String
    let repo: String
    let status: String
    let done: Int?
    let total: Int?
    let current: String?
    let steps: [String]
    let started: Date
    let finished: Date?
    let error: String

    var live: Bool { CodeTasks.live.contains(status) || status == "paused" }

    init(
        id: String, title: String, agent: String, repo: String, status: String, done: Int? = nil, total: Int? = nil,
        current: String? = nil, steps: [String] = [], started: Date, finished: Date? = nil, error: String = ""
    ) {
        self.id = id
        self.title = title
        self.agent = agent
        self.repo = repo
        self.status = status
        self.done = done
        self.total = total
        self.current = current
        self.steps = steps
        self.started = started
        self.finished = finished
        self.error = error
    }

    init(_ job: CodeTasks.Job) {
        let instruction = job.instruction.split(whereSeparator: \.isNewline).first.map(String.init) ?? job.instruction
        self.init(
            id: job.id, title: instruction.isEmpty ? job.label : instruction, agent: job.agent, repo: job.repo.name,
            status: job.status, done: job.done, total: job.total, current: job.current, steps: job.progress,
            started: job.started, finished: job.finished, error: job.error)
    }

    /// "3/5", when the agent keeps a task list.
    var count: String? {
        guard let done, let total, total > 0 else { return nil }
        return "\(done)/\(total)"
    }

    /// The agent's name as the looks say it: "claude code" for the default.
    var agentName: String {
        agent == "default" ? "claude code" : agent.replacingOccurrences(of: "_", with: " ")
    }
}

/// What the looks show beyond the conversation: all of it read from the server or this Mac.
@MainActor
final class ModeDeck: ObservableObject {
    @Published var market: MarketReading = .unknown
    /// nil: not read yet (or the server would not say).
    @Published var devices: [PairedDevice]?
    @Published var log: [ServerActivity] = []
    /// What the person's devices announced while Ira ran, newest first.
    @Published var events: [DeviceEvent] = []
    @Published var tasks: [TaskRow] = []
    @Published var suggestion: ModeSuggestion?
    @Published var urgent: DeviceEvent?
    /// Roz khud karo is on (from `GET /v1/me/mode`); nil: not known.
    @Published var marketDaily: Bool?
    /// The mode window and the island are on screen: the object keeps moving, prices are read.
    @Published var windowShown = false
    @Published var islandShown = false
    /// The voice's level for Kaam's meter, 0 to 1, while Ira hears or speaks.
    @Published var level: Double?
    /// The Kaam window's ask line has the keyboard (y / n / d are typed, not keys).
    @Published var typing = false
    /// The person's feed categories and their counts; empty when there is no feed for them.
    @Published var feed: [FeedCategory] = []

    var runningTasks: [TaskRow] { tasks.filter(\.live) }

    var doneToday: [TaskRow] {
        let calendar = Calendar.current
        return tasks.filter { $0.status == "done" && ($0.finished.map(calendar.isDateInToday) ?? false) }
    }
}

/// What a look's buttons do: the controller's, or nothing in a picture.
struct ModeActions {
    var choose: (IraMode) -> Void = { _ in }
    var send: (String) -> Void = { _ in }
    var toggleMic: () -> Void = {}
    /// Haan (false) or Roz khud karo (true).
    var accept: (Bool) -> Void = { _ in }
    var dismissSuggestion: () -> Void = {}
    var dismissUrgent: () -> Void = {}
    var stopTask: (String) -> Void = { _ in }
    var openChat: () -> Void = {}
    /// Open Ira's window on a category of the feed ("Dekho").
    var openCategory: (String) -> Void = { _ in }
    var hoverIsland: (Bool) -> Void = { _ in }
    var closeIsland: () -> Void = {}
}

/// An answer as the looks show it: the chat's markdown, with signed changes coloured, red
/// down and green up ("−1.07%", "+₹3,200"), as the design shows them.
enum AnswerText {
    static func attributed(_ text: String, down: Color, up: Color) -> AttributedString {
        var shown = ChatText.attributed(text)
        let plain = String(shown.characters)
        for change in ChatText.signedChanges(in: plain) {
            let start = shown.characters.index(shown.startIndex, offsetBy: change.offset)
            let end = shown.characters.index(start, offsetBy: change.length)
            shown[start..<end].foregroundColor = change.sign < 0 ? down : up
        }
        return shown
    }
}

/// The pending action in the conversation, and the latest question and answer.
extension Conversation {
    var waiting: PendingAction? { Conversation.waiting(in: entries) }
    var lastExchange: (question: String?, answer: Entry?) { Conversation.lastExchange(in: entries) }

    static func waiting(in entries: [Entry]) -> PendingAction? {
        entries.last(where: { $0.action?.status == "pending" })?.action
    }

    /// The latest answer and the question before it; a question asked after the last answer
    /// is the one on screen, with no answer yet.
    static func lastExchange(in entries: [Entry]) -> (question: String?, answer: Entry?) {
        let asked = entries.lastIndex(where: { $0.role == .you })
        guard let answered = entries.lastIndex(where: { $0.role == .ira }) else {
            return (asked.map { entries[$0].text }, nil)
        }
        if let asked, asked > answered { return (entries[asked].text, nil) }
        let question = entries[..<answered].last(where: { $0.role == .you })?.text
        return (question, entries[answered])
    }
}
