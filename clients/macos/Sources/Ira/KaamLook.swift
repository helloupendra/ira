import AppKit
import Combine
import IraKit
import SwiftUI

/// Kaam on the Mac: "ira — kaam", a terminal that listens. Voice, the transcript, this Mac and
/// the person's devices, the market, what needs a y, what runs, what is done and the log; every
/// line from the server or this Mac. Panes with nothing to show are left out.
struct KaamLook: View {
    @ObservedObject var stage: ModeStage
    @ObservedObject var deck: ModeDeck
    @ObservedObject var conversation: Conversation
    @ObservedObject var approvals: ApprovalMonitor
    let docks: ModeDocks
    let actions: ModeActions
    /// This Mac's own connection, for SYSTEMS before the server's list is read.
    var connected: Bool
    var wakePhrase: String?
    var hotKey: String
    /// y / n / d / s / l, typed in the window when its ask line does not have the keyboard.
    var keys: AnyPublisher<Character, Never>
    @StateObject private var flow = ApprovalFlow()
    @StateObject private var state = KaamState()
    @FocusState private var pinFocused: Bool
    @FocusState private var askFocused: Bool
    @Environment(\.modePicture) private var picture

    enum Palette {
        static let bg = Color(hex: 0x0A0D0B)
        static let pane = Color(hex: 0x0E1310)
        static let ink = Color(hex: 0xCFE3D4)
        static let bright = Color.white
        static let dim = Color(hex: 0x6F8577)
        static let line = Color(hex: 0x1F2B23)
        static let green = Color(hex: 0x7EE787)
        static let amber = Color(hex: 0xF2C14E)
        static let red = Color(hex: 0xFF7B72)
        static let bar = Color(hex: 0x111612)
        static let foot = Color(hex: 0x121A14)
        static let warnEdge = Color(hex: 0x6B5417)
        static let warnHead = Color(hex: 0x17130A)
        static let warnRule = Color(hex: 0x3B3012)
    }

    static func mono(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font { .system(size: size, weight: weight, design: .monospaced) }
    static let body = mono(11.5)

    var body: some View {
        ZStack(alignment: .top) {
            ground.modeGround(stage, .kaam)
            VStack(spacing: 0) {
                titleBar
                GeometryReader { geometry in
                    // The design's columns: 1.05 : 1 : 1.
                    let unit = max(0, geometry.size.width - 24 - 20) / 3.05
                    HStack(alignment: .top, spacing: 10) {
                        first.frame(width: unit * 1.05)
                        second.frame(width: unit)
                        third.frame(width: unit)
                    }
                    .padding(.horizontal, 12)
                    .padding(.top, 8)
                    .frame(maxHeight: .infinity, alignment: .top)
                }
                footer
            }
        }
        .font(KaamLook.body)
        .foregroundStyle(Palette.ink)
        .environment(\.colorScheme, .dark)
        .allowsHitTesting(stage.interactive(.kaam))
        .onChange(of: conversation.waiting?.id) { _, _ in flow.follow(conversation.waiting) }
        .onAppear { flow.follow(conversation.waiting) }
        .onChange(of: askFocused) { _, typing in deck.typing = typing }
        .onReceive(keys) { key in press(key) }
    }

    private var ground: some View {
        VStack(spacing: 0) {
            Palette.bar.frame(height: 34)
            Palette.bg
            Palette.foot.frame(height: 26).overlay(alignment: .top) { Palette.line.frame(height: 1) }
        }
        .overlay(alignment: .top) {
            Text("ira — kaam")
                .font(KaamLook.mono(12.5, .medium))
                .foregroundStyle(Palette.ink.opacity(0.7))
                .frame(height: 34)
        }
        .ignoresSafeArea()
    }

    /// The window's own bar is drawn with the background; this keeps the space.
    private var titleBar: some View { Color.clear.frame(height: 34) }

    // MARK: Columns

    private var first: some View {
        VStack(spacing: 7) {
            HStack {
                Text("ira@mac").foregroundStyle(Palette.green)
                Spacer()
                TimelineView(.everyMinute) { context in
                    Text(KaamLook.clock(context.date)).foregroundStyle(Palette.dim)
                }
            }
            .font(KaamLook.mono(10.5))
            .padding(.horizontal, 4)
            .padding(.top, 6)
            .modeBlock(stage, .kaam, 0)
            voice.modeBlock(stage, .kaam, 1)
            transcript.modeBlock(stage, .kaam, 2)
            systems.modeBlock(stage, .kaam, 3)
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var second: some View {
        Scrolling { secondPanes }
    }

    private var secondPanes: some View {
        VStack(spacing: 7) {
            if let feed = deck.market.feed {
                market(feed).modeBlock(stage, .kaam, 1)
            } else if deck.market == .down {
                KaamPane(title: "openfno.market_summary", right: "feed down") {
                    Text("—").foregroundStyle(Palette.dim)
                }
                .modeBlock(stage, .kaam, 1)
            }
            if !deck.feed.isEmpty { categories.modeBlock(stage, .kaam, 2) }
            log.modeBlock(stage, .kaam, 2)
        }
    }

    /// The feed's categories: what is new in each, and what waits for an answer. A click opens
    /// the category in Ira's window.
    private var categories: some View {
        let new = deck.feed.reduce(0) { $0 + $1.unread }
        return KaamPane(title: "categories", right: new > 0 ? "\(new) new" : "") {
            VStack(alignment: .leading, spacing: 3) {
                ForEach(deck.feed) { category in
                    Button { actions.openCategory(category.name) } label: {
                        HStack(spacing: 0) {
                            Text(category.name.lowercased()).foregroundStyle(category.unread > 0 ? Palette.bright : Palette.ink)
                            Spacer(minLength: 8)
                            if category.high > 0 { Text("!\(category.high) ").foregroundStyle(Palette.red) }
                            Text(category.unread > 0 ? "\(category.unread)" : "·").foregroundStyle(category.unread > 0 ? Palette.green : Palette.dim)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Open \(category.name) in Ira's window")
                }
            }
        }
    }

    private var third: some View {
        Scrolling { thirdPanes }
    }

    private var thirdPanes: some View {
        VStack(spacing: 7) {
            if let urgent = deck.urgent { urgentPane(urgent).modeBlock(stage, .kaam, 1) }
            if let offer = deck.suggestion { suggestionPane(offer).modeBlock(stage, .kaam, 1) }
            approval.modeBlock(stage, .kaam, 2)
            if let banner = approvals.banner { controlPane(banner).modeBlock(stage, .kaam, 2) }
            ForEach(Array(deck.runningTasks.prefix(2).enumerated()), id: \.element.id) { index, task in
                running(task).modeBlock(stage, .kaam, 3 + index)
            }
            if !deck.doneToday.isEmpty { doneToday.modeBlock(stage, .kaam, 5) }
        }
    }

    // MARK: Panes

    private var voiceState: String {
        switch conversation.mode {
        case .listening: return "listening"
        case .hearing: return "hearing you"
        case .thinking: return "thinking"
        case .speaking: return "speaking"
        case .idle: return conversation.busy ? "thinking" : "idle"
        }
    }

    private var voice: some View {
        KaamPane(title: "voice", right: voiceState) {
            HStack(spacing: 12) {
                meter
                VStack(alignment: .leading, spacing: 1) {
                    Text(voiceState + (conversation.transportKind == "live" ? " · live voice" : conversation.transportKind == "http" ? " · typed" : ""))
                        .foregroundStyle(Palette.ink)
                    Text(wakePhrase.map { "wake: \"\($0.lowercased())\" · \(hotKey.lowercased())" } ?? "wake: off · \(hotKey.lowercased())")
                        .foregroundStyle(Palette.dim)
                }
                Spacer(minLength: 0)
            }
        }
    }

    /// The five bars, docked: Kaam's level meter. A click talks to Ira.
    private var meter: some View {
        let canvas = CGFloat(IraObject.canvas(for: .kaam, width: 34))
        return LiveObject(mode: .kaam, energy: deck.level, running: deck.windowShown && stage.change == nil)
            .frame(width: canvas, height: canvas)
            .frame(width: 34, height: 34)
            .opacity(stage.objectOpacity(.kaam))
            .modeDock(.kaam, docks)
            .contentShape(Rectangle())
            .onTapGesture { actions.toggleMic() }
            .help(conversation.listening ? "Stop listening" : "Talk to Ira")
    }

    private var transcript: some View {
        KaamPane(title: "transcript", right: conversation.listening ? "live" : conversation.busy ? "thinking" : "") {
            VStack(alignment: .leading, spacing: 6) {
                // What fits; a long conversation scrolls, kept at its end.
                ViewThatFits(in: .vertical) {
                    transcriptLines
                    Scrolling(anchor: .bottom) { transcriptLines }
                }
                if conversation.busy {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        let seconds = conversation.askedAt.map { Int(context.date.timeIntervalSince($0)) } ?? 0
                        Text("… " + (conversation.stalled ? "still waiting" : conversation.step.lowercased()) + (seconds >= 3 ? " \(seconds) s" : ""))
                            .foregroundStyle(Palette.dim)
                    }
                }
                if let notice = conversation.notice {
                    Text("! " + notice).foregroundStyle(Palette.amber)
                }
                ask
            }
            .textSelection(.enabled)
        }
    }

    private var transcriptLines: some View {
        VStack(alignment: .leading, spacing: 6) {
            let lines = KaamLook.lines(conversation.entries, last: 5)
            if lines.isEmpty && conversation.caption.isEmpty && !conversation.busy {
                Text("—").foregroundStyle(Palette.dim)
            }
            ForEach(lines) { line in
                switch line.role {
                case .you: Text("> " + line.text.lowercased()).foregroundStyle(Palette.bright).lineLimit(4)
                case .ira:
                    Text(AnswerText.attributed(line.text, down: Palette.red, up: Palette.green))
                        .foregroundStyle(Palette.ink)
                        .lineLimit(line.id == lines.last(where: { $0.role == .ira })?.id ? 14 : 3)
                case .note: Text(line.text).foregroundStyle(Palette.dim).lineLimit(2)
                }
            }
            if !conversation.caption.isEmpty {
                Text("> " + conversation.caption.lowercased()).foregroundStyle(Palette.dim)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .fixedSize(horizontal: false, vertical: true)
    }

    /// The prompt: type to Ira; esc gives the keys back.
    private var ask: some View {
        HStack(spacing: 6) {
            Text(">").foregroundStyle(Palette.green)
            if picture {
                Text("ask ira, or esc for keys").foregroundStyle(Palette.dim.opacity(0.7))
                Spacer(minLength: 0)
            } else {
                TextField("", text: $state.entry, prompt: Text("ask ira, or esc for keys").foregroundStyle(Palette.dim.opacity(0.7)))
                    .textFieldStyle(.plain)
                    .foregroundStyle(Palette.bright)
                    .focused($askFocused)
                    .onSubmit {
                        let text = state.entry
                        state.entry = ""
                        actions.send(text)
                    }
                    .onExitCommand { askFocused = false }
            }
        }
        .padding(.top, 4)
        .onReceive(NotificationCenter.default.publisher(for: .iraFocusModeAsk)) { _ in askFocused = true }
    }

    private var systems: some View {
        let devices = deck.devices
        let ok = devices.map { list in "\(list.filter(\.connected).count)/\(list.count) ok" } ?? ""
        return KaamPane(title: "systems", right: ok) {
            VStack(alignment: .leading, spacing: 3) {
                if let devices, !devices.isEmpty {
                    ForEach(devices) { device in
                        row(dot: device.connected ? Palette.green : Palette.dim, device.terminalName, device.status())
                    }
                } else {
                    row(dot: connected ? Palette.green : Palette.amber, "mac", connected ? "connected" : "connecting")
                }
                let jobs = deck.runningTasks.count
                if jobs > 0 {
                    row(dot: Palette.green, "tasks", "\(jobs) running on this mac")
                }
            }
        }
    }

    private func row(dot: Color, _ name: String, _ status: String) -> some View {
        HStack(spacing: 9) {
            Text("●").foregroundStyle(dot).font(KaamLook.mono(9))
            Text(name).foregroundStyle(Palette.ink).lineLimit(1)
            Spacer(minLength: 8)
            Text(status).foregroundStyle(Palette.dim).lineLimit(1)
        }
    }

    private func market(_ feed: MarketFeed) -> some View {
        let corner = deck.market == .stale(feed) ? "not updating" : feed.corner
        return KaamPane(title: "openfno.market_summary", right: corner) {
            VStack(spacing: 3) {
                ForEach(feed.indices) { quote in quoteRow(quote.terminalName, quote) }
                if let gift = feed.gift { quoteRow("gift nifty", gift) }
            }
        }
    }

    private func quoteRow(_ name: String, _ quote: MarketQuote) -> some View {
        HStack(spacing: 8) {
            Text(name).foregroundStyle(Palette.dim).frame(width: 92, alignment: .leading)
            Text(MarketText.price(quote.price)).foregroundStyle(Palette.ink).monospacedDigit()
            Spacer(minLength: 6)
            Text(MarketText.percent(quote.changePercent))
                .foregroundStyle(KaamLook.tone(quote.changePercent))
                .monospacedDigit()
        }
    }

    static func tone(_ change: Double?) -> Color {
        switch MarketText.direction(change) {
        case -1: return Palette.red
        case 1: return Palette.green
        default: return Palette.dim
        }
    }

    private var log: some View {
        let rows = KaamLook.logRows(deck.log, events: deck.events)
        let now = Date()
        return KaamPane(title: "log", right: KaamLook.logTitle(rows.prefix(12), now: now)) {
            VStack(spacing: 3) {
                if rows.isEmpty { Text("—").foregroundStyle(Palette.dim).frame(maxWidth: .infinity, alignment: .leading) }
                ForEach(rows.prefix(12), id: \.id) { row in
                    HStack(alignment: .firstTextBaseline, spacing: 9) {
                        Text(KaamLook.stamp(row.at, now: now)).foregroundStyle(Palette.dim)
                        Text(row.text).foregroundStyle(Palette.ink).lineLimit(1).truncationMode(.middle)
                        Spacer(minLength: 6)
                        Text(row.note).foregroundStyle(Palette.dim).lineLimit(1)
                    }
                }
            }
        }
    }

    private var approval: some View {
        Group {
            if let action = conversation.waiting {
                KaamPane(title: "approval required", right: "1", warn: true) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("$ " + action.summary).foregroundStyle(Palette.bright).fixedSize(horizontal: false, vertical: true)
                        if flow.details {
                            Text(ApprovalFlow.detail(action)).foregroundStyle(Palette.dim)
                        }
                        if flow.askingPin {
                            PinRow(
                                action: action, flow: flow, conversation: conversation, ink: Palette.bright, faint: Palette.dim,
                                line: Palette.line, accent: Palette.green, accentInk: .black, font: KaamLook.body, focus: $pinFocused)
                                .padding(.top, 4)
                        }
                        if let answer = flow.answer { Text(answer).foregroundStyle(Palette.ink) }
                        HStack(spacing: 0) {
                            KeyHintButton("y", "approve", lit: true) { yes(action) }
                            KeyHintButton("n", "deny") { flow.no(action, conversation) }
                            KeyHintButton("d", flow.details ? "less" : "details") { flow.details.toggle() }
                        }
                        .padding(.top, 4)
                        .opacity(deck.typing ? 0.5 : 1)
                        .help(deck.typing ? "Press esc first: the ask line has the keyboard" : "")
                    }
                }
            } else {
                KaamPane(title: "approval required", right: "0") {
                    Text("nothing waits for your y").foregroundStyle(Palette.dim).frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    private func yes(_ action: PendingAction) {
        flow.yes(action, conversation)
        if action.tier >= 3 { pinFocused = true }
    }

    private func controlPane(_ banner: String) -> some View {
        KaamPane(title: "control window", right: approvals.window.map { "\($0.steps) steps" } ?? "") {
            VStack(alignment: .leading, spacing: 4) {
                Text(banner.lowercased()).foregroundStyle(Palette.ink)
                KeyHintButton("x", "stop now") { Task { await approvals.stop() } }
            }
        }
    }

    private func running(_ task: TaskRow) -> some View {
        KaamPane(title: "running", right: task.count ?? task.status) {
            VStack(alignment: .leading, spacing: 3) {
                Text(task.title.lowercased()).foregroundStyle(Palette.ink).lineLimit(2)
                HStack(spacing: 6) {
                    if let done = task.done, let total = task.total, total > 0 {
                        KaamProgress(done: done, total: total).frame(width: 64, height: 12)
                        Text("\(done)/\(total) · mac").foregroundStyle(Palette.dim)
                    } else {
                        Text("\(task.status) · \(task.agentName) · mac").foregroundStyle(Palette.dim)
                    }
                }
                let steps = state.logsFor == task.id ? task.steps.suffix(12) : task.steps.suffix(2)
                ForEach(Array(steps.enumerated()), id: \.offset) { _, step in
                    Text(step.lowercased()).foregroundStyle(Palette.dim).lineLimit(1).truncationMode(.tail)
                }
                if let current = task.current, !steps.contains(current) {
                    Text(current.lowercased() + "…").foregroundStyle(Palette.dim).lineLimit(1)
                }
                HStack(spacing: 0) {
                    KeyHintButton("s", state.stopArmed == task.id ? "again to stop" : "stop", lit: state.stopArmed == task.id) { stop(task) }
                    KeyHintButton("l", state.logsFor == task.id ? "less" : "logs") { state.logsFor = state.logsFor == task.id ? nil : task.id }
                }
                .padding(.top, 4)
                .opacity(deck.typing ? 0.5 : 1)
            }
        }
    }

    private func stop(_ task: TaskRow) {
        if state.stopArmed == task.id {
            state.stopArmed = nil
            actions.stopTask(task.id)
        } else {
            state.arm(task.id)
        }
    }

    private var doneToday: some View {
        let done = deck.doneToday
        return KaamPane(title: "done today", right: "\(done.count)") {
            VStack(alignment: .leading, spacing: 3) {
                ForEach(done.prefix(4)) { task in
                    HStack(alignment: .firstTextBaseline, spacing: 9) {
                        Text("✓").foregroundStyle(Palette.green)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(task.title.lowercased()).foregroundStyle(Palette.ink).lineLimit(1)
                            Text(([task.repo] + (task.count.map { ["\($0) steps"] } ?? [])).joined(separator: " · "))
                                .foregroundStyle(Palette.dim).lineLimit(1)
                        }
                    }
                }
            }
        }
    }

    private func urgentPane(_ event: DeviceEvent) -> some View {
        KaamPane(title: event.place.map { "\($0) · high" } ?? "urgent", right: event.at.map { Date(timeIntervalSince1970: $0).formatted(date: .omitted, time: .shortened) } ?? "", warn: true) {
            VStack(alignment: .leading, spacing: 4) {
                Text(AnswerText.attributed(event.title.isEmpty ? event.text : event.title, down: Palette.red, up: Palette.green))
                    .foregroundStyle(Palette.bright)
                if !event.title.isEmpty && !event.text.isEmpty { Text(event.text).foregroundStyle(Palette.dim) }
                HStack(spacing: 0) {
                    if let category = event.category {
                        KeyHintButton("o", "dekho", lit: true) { actions.openCategory(category) }
                    } else {
                        KeyHintButton("m", "market mode kholo", lit: true) { actions.choose(.market) }
                    }
                    KeyHintButton("k", "theek hai") { actions.dismissUrgent() }
                }
                .padding(.top, 4)
            }
        }
    }

    private func suggestionPane(_ offer: ModeSuggestion) -> some View {
        KaamPane(title: "suggestion", right: offer.mode.rawValue) {
            VStack(alignment: .leading, spacing: 4) {
                Text(offer.text).foregroundStyle(Palette.bright).fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 0) {
                    KeyHintButton("h", "haan", lit: true) { actions.accept(false) }
                    KeyHintButton("a", "abhi nahi") { actions.dismissSuggestion() }
                    if offer.daily { KeyHintButton("r", "roz khud karo") { actions.accept(true) } }
                }
                .padding(.top, 4)
            }
        }
    }

    private var footer: some View {
        HStack(spacing: 0) {
            Text(footerText)
                .font(KaamLook.mono(10.5))
                .foregroundStyle(Palette.dim)
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 12)
            ModeSwitcher(
                current: stage.shown, choose: actions.choose, ink: Palette.green, faint: Palette.dim,
                pill: Color.white.opacity(0.03), raised: Palette.green.opacity(0.16), size: 16)
        }
        .padding(.horizontal, 13)
        .frame(height: 26)
        .modeBlock(stage, .kaam, 5)
    }

    private var footerText: String {
        var parts = ["ira never pushes, deploys or spends without y"]
        let tasks = deck.runningTasks.count
        if tasks > 0 { parts.append("\(tasks) \(tasks == 1 ? "task" : "tasks")") }
        parts.append("\(ModeKeys.describe(.sukoon)) sukoon · \(ModeKeys.describe(.market)) market")
        return parts.joined(separator: " · ")
    }

    // MARK: Keys

    private func press(_ key: Character) {
        if let action = conversation.waiting {
            switch key {
            case "y": yes(action); return
            case "n": flow.no(action, conversation); return
            case "d": flow.details.toggle(); return
            default: break
            }
        }
        if let task = deck.runningTasks.first {
            switch key {
            case "s": stop(task); return
            case "l": state.logsFor = state.logsFor == task.id ? nil : task.id; return
            default: break
            }
        }
        if let urgent = deck.urgent {
            switch key {
            case "m": actions.choose(.market); return
            case "o": if let category = urgent.category { actions.openCategory(category) }; return
            case "k": actions.dismissUrgent(); return
            default: break
            }
        }
        if key == "x", approvals.banner != nil {
            Task { await approvals.stop() }
            return
        }
        if deck.suggestion != nil {
            switch key {
            case "h": actions.accept(false)
            case "a": actions.dismissSuggestion()
            case "r": if deck.suggestion?.daily == true { actions.accept(true) }
            default: break
            }
        }
    }

    // MARK: What the panes say

    /// "20:14": a terminal's 24-hour time.
    static let time: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "HH:mm"
        return formatter
    }()

    static let day: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "EEE d MMM"
        return formatter
    }()

    static let shortDay: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "d MMM"
        return formatter
    }()

    /// A log line's time: "20:14" today, "8 nov" before, so an old line never passes for today's.
    static func stamp(_ date: Date, now: Date, calendar: Calendar = .current) -> String {
        calendar.isDate(date, inSameDayAs: now) ? time.string(from: date) : shortDay.string(from: date).lowercased()
    }

    /// The log's heading: "today" only when every line shown is from today.
    static func logTitle<Rows: Sequence>(_ rows: Rows, now: Date, calendar: Calendar = .current) -> String
    where Rows.Element == LogRow {
        rows.allSatisfy { calendar.isDate($0.at, inSameDayAs: now) } ? "today" : "recent"
    }

    /// "fri 27 nov · 20:14 ist".
    static func clock(_ date: Date, zone: TimeZone = .current) -> String {
        day.timeZone = zone
        time.timeZone = zone
        let name = zone.identifier == "Asia/Kolkata" ? "ist" : (zone.abbreviation(for: date)?.lowercased() ?? "")
        let text = "\(day.string(from: date).lowercased()) · \(time.string(from: date)) \(name)"
        time.timeZone = .current
        return text
    }

    struct Line: Identifiable {
        let id: UUID
        let role: Entry.Role
        let text: String
    }

    /// The transcript's last few lines: questions and answers, a note for an action.
    static func lines(_ entries: [Entry], last: Int = 6) -> [Line] {
        entries.suffix(last).map { entry in
            Line(id: entry.id, role: entry.action != nil ? .note : entry.role, text: entry.action.map { "? " + $0.summary } ?? entry.text)
        }
    }

    struct LogRow {
        let id: String
        let at: Date
        let text: String
        let note: String
    }

    /// The log: what Ira did (from the server) and what the devices announced, newest first.
    static func logRows(_ activity: [ServerActivity], events: [DeviceEvent]) -> [LogRow] {
        let done = activity.map { LogRow(id: "a\($0.id)", at: Date(timeIntervalSince1970: $0.at), text: $0.line, note: $0.note) }
        let said = events.enumerated().compactMap { index, event -> LogRow? in
            guard let at = event.at else { return nil }
            return LogRow(id: "e\(index)-\(at)", at: Date(timeIntervalSince1970: at), text: (event.title.isEmpty ? event.text : event.title).lowercased(), note: event.urgent ? "urgent" : "")
        }
        return (done + said).sorted { $0.at > $1.at }
    }
}

/// The Kaam look's own small state.
@MainActor
final class KaamState: ObservableObject {
    @Published var entry = ""
    /// The task whose whole log shows.
    @Published var logsFor: String?
    /// `s` once arms; again within 3 s stops.
    @Published var stopArmed: String?
    private var disarm: Task<Void, Never>?

    func arm(_ id: String) {
        stopArmed = id
        disarm?.cancel()
        disarm = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if !Task.isCancelled { self?.stopArmed = nil }
        }
    }
}

/// A pane: its name, a word on the right, and what is in it.
struct KaamPane<Content: View>: View {
    let title: String
    var right: String = ""
    var warn = false
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text(title.uppercased()).foregroundStyle(warn ? KaamLook.Palette.amber : KaamLook.Palette.green)
                Spacer()
                Text(right.uppercased()).foregroundStyle(KaamLook.Palette.dim)
            }
            .font(KaamLook.mono(9.5))
            .tracking(0.8)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(warn ? KaamLook.Palette.warnHead : Color.clear)
            .overlay(alignment: .bottom) { (warn ? KaamLook.Palette.warnRule : KaamLook.Palette.line).frame(height: 1) }
            content
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(RoundedRectangle(cornerRadius: 4).fill(KaamLook.Palette.pane))
        .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(warn ? KaamLook.Palette.warnEdge : KaamLook.Palette.line, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: 4))
    }
}

/// A key and what it does: "[y] approve". A click does the same.
struct KeyHintButton: View {
    let key: String
    let label: String
    var lit = false
    let action: () -> Void

    init(_ key: String, _ label: String, lit: Bool = false, action: @escaping () -> Void) {
        self.key = key
        self.label = label
        self.lit = lit
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Text(key)
                    .foregroundStyle(lit ? KaamLook.Palette.green : KaamLook.Palette.ink)
                    .frame(minWidth: 16)
                    .padding(.horizontal, 2)
                    .overlay(RoundedRectangle(cornerRadius: 3).strokeBorder(lit ? KaamLook.Palette.green : KaamLook.Palette.line, lineWidth: 1))
                Text(label).foregroundStyle(KaamLook.Palette.dim)
            }
            .padding(.trailing, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(label) (\(key))")
    }
}

/// A task's progress as the design draws it: solid green for what is done, hatched for the rest.
struct KaamProgress: View {
    let done: Int
    let total: Int

    var body: some View {
        Canvas { context, size in
            let part = size.width * CGFloat(min(done, total)) / CGFloat(max(total, 1))
            context.fill(Path(CGRect(x: 0, y: 0, width: part, height: size.height)), with: .color(KaamLook.Palette.green))
            var hatch = Path()
            var x = part + 1
            while x < size.width {
                hatch.addRect(CGRect(x: x, y: 0, width: 1, height: size.height))
                x += 2.5
            }
            context.fill(hatch, with: .color(KaamLook.Palette.green.opacity(0.35)))
        }
    }
}

extension Notification.Name {
    /// The mode window's ask line takes the keyboard (⌥Space in Kaam or Market).
    static let iraFocusModeAsk = Notification.Name("in.ira.mac.focusModeAsk")
}
