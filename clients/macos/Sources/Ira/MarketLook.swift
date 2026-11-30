import AppKit
import IraKit
import SwiftUI

/// Market on the Mac: the dark window with the ring in the middle. The conversation and the
/// OpenFNO prices on the left, what needs a yes and what runs on the right, the person's
/// devices under the ring. Numbers first, and every one of them from the server.
struct MarketLook: View {
    @ObservedObject var stage: ModeStage
    @ObservedObject var deck: ModeDeck
    @ObservedObject var conversation: Conversation
    @ObservedObject var approvals: ApprovalMonitor
    let docks: ModeDocks
    let actions: ModeActions
    /// The connection in a word, for the ring's corner when Ira is idle.
    var status: String
    var hotKey: String
    @StateObject private var flow = ApprovalFlow()
    @StateObject private var form = FormState()
    @FocusState private var pinFocused: Bool
    @FocusState private var askFocused: Bool
    @Environment(\.modePicture) private var picture

    enum Palette {
        static let deep = Color(hex: 0x060B14)
        static let glow = Color(hex: 0x0E2238)
        static let bar = Color(hex: 0x0A111C)
        static let ink = Color(hex: 0xDFF3FF)
        static let cyan = Color(hex: 0x6EE7FF)
        static let dim = Color(hex: 0x7F9BB5)
        static let soft = Color(hex: 0xB7D3EA)
        static let answer = Color(hex: 0xD4E9F8)
        static let amber = Color(hex: 0xFFC46B)
        static let down = Color(hex: 0xFF8B8B)
        static let up = Color(hex: 0x5FF0B0)
        static let edge = Color(hex: 0x8CC8FF, opacity: 0.2)
    }

    static func label(_ size: CGFloat = 9.5) -> Font { .system(size: size, weight: .medium, design: .monospaced) }

    var body: some View {
        ZStack(alignment: .top) {
            ground.modeGround(stage, .market)
            VStack(spacing: 0) {
                Color.clear.frame(height: 34)
                HStack(alignment: .top, spacing: 22) {
                    left.frame(width: 300)
                    middle.frame(maxWidth: .infinity)
                    right.frame(width: 300)
                }
                .padding(.horizontal, 22)
                .padding(.vertical, 18)
                .frame(maxHeight: .infinity)
            }
        }
        .foregroundStyle(Palette.ink)
        .environment(\.colorScheme, .dark)
        .allowsHitTesting(stage.interactive(.market))
        .onChange(of: conversation.waiting?.id) { _, _ in flow.follow(conversation.waiting) }
        .onAppear { flow.follow(conversation.waiting) }
        .onChange(of: askFocused) { _, typing in deck.typing = typing }
        .onReceive(NotificationCenter.default.publisher(for: .iraFocusModeAsk)) { _ in
            if stage.shown == .market { askFocused = true }
        }
    }

    /// radial-gradient(120% 60% at 50% 34%, #0e2238, #060b14 62%), as the design paints it.
    private var ground: some View {
        ZStack(alignment: .top) {
            Canvas { context, size in
                let rx = size.width * 1.2, ry = size.height * 0.6
                context.fill(Path(CGRect(origin: .zero, size: size)), with: .color(Palette.deep))
                var inner = context
                inner.translateBy(x: size.width / 2, y: size.height * 0.34)
                inner.scaleBy(x: rx / ry, y: 1)
                inner.fill(
                    Path(CGRect(x: -ry, y: -ry, width: 2 * ry, height: 2 * ry)),
                    with: .radialGradient(
                        Gradient(stops: [.init(color: Palette.glow, location: 0), .init(color: Palette.deep, location: 0.62)]),
                        center: .zero, startRadius: 0, endRadius: ry))
            }
            Palette.bar.frame(height: 34)
            Text("Ira")
                .font(.system(size: 12.5, weight: .medium))
                .foregroundStyle(Palette.ink.opacity(0.7))
                .frame(height: 34)
        }
        .ignoresSafeArea()
    }

    // MARK: Left: the conversation and the prices

    private var left: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("CONVERSATION").font(MarketLook.label()).tracking(1.3).foregroundStyle(Palette.dim)
                .modeBlock(stage, .market, 0)
            // The words scroll; the prices stay in view under them, numbers first.
            ViewThatFits(in: .vertical) {
                exchangeBlock
                Scrolling { exchangeBlock }
            }
            .modeBlock(stage, .market, 1)
            Group {
                if let feed = deck.market.feed {
                    prices(feed)
                } else if deck.market == .down {
                    glass {
                        Text("OPENFNO · MARKET · FEED DOWN").font(MarketLook.label(8.5)).tracking(1.1).foregroundStyle(Palette.dim)
                        Text("—").foregroundStyle(Palette.dim)
                    }
                }
            }
            .padding(.top, 12)
            .modeBlock(stage, .market, 2)
            Spacer(minLength: 10)
            ask.modeBlock(stage, .market, 2)
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var exchangeBlock: some View {
        VStack(alignment: .leading, spacing: 12) { exchange }
            .padding(.top, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private var exchange: some View {
        let last = conversation.lastExchange
        if conversation.listening, !conversation.caption.isEmpty {
            Text(conversation.caption).font(.system(size: 16)).foregroundStyle(Palette.soft).lineSpacing(3)
        } else if let question = last.question {
            Text(question).font(.system(size: 16)).foregroundStyle(.white).lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
        }
        if let answer = last.answer, !answer.text.isEmpty {
            Text(AnswerText.attributed(answer.text, down: Palette.down, up: Palette.up))
                .font(.system(size: 14))
                .lineSpacing(5)
                .foregroundStyle(Palette.answer)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        } else if conversation.busy {
            Text(conversation.stalled ? "Still waiting…" : conversation.step).font(.system(size: 14)).foregroundStyle(Palette.dim)
        } else if last.question == nil && !conversation.listening {
            Text("Ask about the market, or anything.").font(.system(size: 14)).foregroundStyle(Palette.dim)
        }
        if let notice = conversation.notice {
            Text(notice).font(.system(size: 12)).foregroundStyle(Palette.amber).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func prices(_ feed: MarketFeed) -> some View {
        let corner = deck.market == .stale(feed) ? "NOT UPDATING" : feed.corner.uppercased()
        return glass {
            HStack(spacing: 6) {
                Image(systemName: "chart.bar.fill").font(.system(size: 8.5))
                Text("OPENFNO · MARKET" + (corner.isEmpty ? "" : " · \(corner)")).font(MarketLook.label(8.5)).tracking(1.1)
            }
            .foregroundStyle(Palette.dim)
            ForEach(feed.indices) { quote in priceRow(quote.name, quote) }
            if let gift = feed.gift { priceRow(gift.name, gift) }
        }
    }

    private func priceRow(_ name: String, _ quote: MarketQuote) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(name).foregroundStyle(Palette.soft).lineLimit(1)
            Spacer(minLength: 4)
            Text(MarketText.price(quote.price)).fontWeight(.medium).monospacedDigit()
            Text(MarketText.percent(quote.changePercent))
                .foregroundStyle(MarketText.direction(quote.changePercent) < 0 ? Palette.down : MarketText.direction(quote.changePercent) > 0 ? Palette.up : Palette.dim)
                .monospacedDigit()
                .frame(width: 62, alignment: .trailing)
        }
        .font(.system(size: 12.5))
        .padding(.top, 7)
    }

    private var ask: some View {
        HStack(spacing: 8) {
            if picture {
                Text("Ask Ira…").font(.system(size: 13)).foregroundStyle(Palette.dim)
                Spacer(minLength: 0)
            } else {
                TextField("", text: $form.entry, prompt: Text("Ask Ira…").foregroundStyle(Palette.dim))
                    .textFieldStyle(.plain)
                    .font(.system(size: 13))
                    .focused($askFocused)
                    .onSubmit(send)
            }
            Button {
                form.entry.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? actions.toggleMic() : send()
            } label: {
                Image(systemName: form.entry.isEmpty ? (conversation.listening ? "stop.fill" : "mic") : "arrow.up")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Palette.cyan)
                    .frame(width: 28, height: 28)
                    .background(Circle().fill(Palette.cyan.opacity(0.12)))
            }
            .buttonStyle(.plain)
            .help(form.entry.isEmpty ? "Talk to Ira (\(hotKey))" : "Send")
        }
        .padding(.leading, 14)
        .padding(.trailing, 5)
        .padding(.vertical, 5)
        .background(Capsule().fill(Palette.cyan.opacity(0.06)))
        .overlay(Capsule().strokeBorder(Palette.cyan.opacity(0.3), lineWidth: 1))
    }

    private func send() {
        let text = form.entry
        form.entry = ""
        actions.send(text)
    }

    // MARK: The middle: IRA, the ring, the devices

    private var middle: some View {
        ZStack {
            corners
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                Text("IRA")
                    .font(.system(size: 21, weight: .semibold))
                    .tracking(8.8)
                    .padding(.leading, 8.8)
                    .modeBlock(stage, .market, 0)
                orb.padding(.top, 16)
                chips.padding(.top, 26).modeBlock(stage, .market, 3)
                tape.padding(.top, 14).modeBlock(stage, .market, 3)
                Spacer(minLength: 0)
                ModeSwitcher(
                    current: stage.shown, choose: actions.choose, ink: Palette.cyan, faint: Palette.dim,
                    pill: Palette.cyan.opacity(0.05), raised: Palette.cyan.opacity(0.16), size: 18)
                    .padding(.bottom, 4)
                    .modeBlock(stage, .market, 4)
            }
        }
        .frame(maxHeight: .infinity)
    }

    private var corners: some View {
        GeometryReader { geometry in
            let w = geometry.size.width, h = geometry.size.height
            Path { path in
                for (x, y, dx, dy) in [(0.0, 0.0, 1.0, 1.0), (w, 0, -1, 1), (0, h, 1, -1), (w, h, -1, -1)] {
                    path.move(to: CGPoint(x: x, y: y + dy * 16))
                    path.addLine(to: CGPoint(x: x, y: y))
                    path.addLine(to: CGPoint(x: x + dx * 16, y: y))
                }
            }
            .stroke(Palette.cyan.opacity(0.45), lineWidth: 1)
        }
        .modeBlock(stage, .market, 0)
    }

    private var orb: some View {
        let size: CGFloat = 284
        let canvas = CGFloat(IraObject.canvas(for: .market, width: Double(size)))
        return ZStack {
            LiveObject(mode: .market, running: deck.windowShown && stage.change == nil)
                .frame(width: canvas, height: canvas)
                .opacity(stage.objectOpacity(.market))
                .allowsHitTesting(false)
        }
        .frame(width: size, height: size)
        .modeDock(.market, docks)
        .contentShape(Circle())
        .onTapGesture { actions.toggleMic() }
        .help(conversation.listening ? "Stop listening" : "Talk to Ira")
        .overlay(alignment: .topLeading) { telemetry(micText).offset(x: -18, y: -6) }
        .overlay(alignment: .topTrailing) { telemetry(conversation.transportKind == "live" ? "LIVE VOICE" : "").offset(x: 16, y: -6) }
        .overlay(alignment: .bottomLeading) { telemetry(toolsText).offset(x: -18, y: 6) }
        .overlay(alignment: .bottomTrailing) { telemetry(stateText).offset(x: 16, y: 6) }
    }

    private func telemetry(_ text: String) -> some View {
        Text(text)
            .font(MarketLook.label(8.5))
            .tracking(0.85)
            .foregroundStyle(Palette.dim)
            .fixedSize()
            .modeBlock(stage, .market, 2)
    }

    /// The microphone's level while it listens, in dB; nothing made up when it does not.
    private var micText: String {
        guard conversation.listening else { return "MIC OFF" }
        let level = Double(conversation.level)
        guard level > 0 else { return "MIC" }
        return "MIC \(Int((20 * log10(max(level, 0.00001))).rounded())) dB"
    }

    /// The last answer's tools and their time: "2 TOOLS · 1.9 s".
    private var toolsText: String {
        guard let receipts = conversation.lastExchange.answer?.receipts, let summary = Receipts.summary(receipts) else { return "" }
        return summary.replacingOccurrences(of: "tools", with: "TOOLS").replacingOccurrences(of: "tool", with: "TOOL")
    }

    private var stateText: String {
        switch conversation.mode {
        case .listening: return "LISTENING"
        case .hearing: return "HEARING"
        case .thinking: return "THINKING"
        case .speaking: return "SPEAKING"
        case .idle: return conversation.busy ? "THINKING" : status.uppercased()
        }
    }

    /// The feed's newest Market items, as a tape under the ring (they arrive at once in Market
    /// mode), and how many are new; a click opens Market in Ira's window.
    @ViewBuilder private var tape: some View {
        let items = Array(deck.events.filter { $0.event == "feed" && $0.category == "Market" }.prefix(2))
        let new = deck.feed.first { $0.name == "Market" }?.unread ?? 0
        if !items.isEmpty || new > 0 {
            Button { actions.openCategory("Market") } label: {
                VStack(spacing: 5) {
                    ForEach(Array(items.enumerated()), id: \.offset) { _, event in
                        HStack(spacing: 8) {
                            Text(event.at.map(FeedTime.time) ?? "").font(MarketLook.label(9.5)).foregroundStyle(Palette.dim)
                            Text((event.section ?? "").uppercased()).font(MarketLook.label(8.5)).tracking(0.8).foregroundStyle(Palette.cyan)
                            Text(event.text).font(.system(size: 12)).foregroundStyle(Palette.soft).lineLimit(1)
                        }
                    }
                    if new > 0 {
                        Text("MARKET · \(new) NEW").font(MarketLook.label(8.5)).tracking(1.1).foregroundStyle(Palette.dim)
                    }
                }
                .frame(maxWidth: 380)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("Open Market in Ira's window")
        }
    }

    @ViewBuilder private var chips: some View {
        if let devices = deck.devices, !devices.isEmpty {
            FlowChips(devices: Array(devices.prefix(6)))
        }
    }

    // MARK: Right: what needs a yes, what runs

    private var right: some View {
        VStack(alignment: .leading, spacing: 11) {
            Text("TASKS").font(MarketLook.label()).tracking(1.3).foregroundStyle(Palette.dim)
                .modeBlock(stage, .market, 0)
            Scrolling {
                VStack(alignment: .leading, spacing: 11) {
                    if let urgent = deck.urgent { urgentCard(urgent).modeBlock(stage, .market, 1) }
                    if let offer = deck.suggestion { suggestionCard(offer).modeBlock(stage, .market, 1) }
                    if let action = conversation.waiting { approvalCard(action).modeBlock(stage, .market, 2) }
                    if let banner = approvals.banner { controlCard(banner).modeBlock(stage, .market, 2) }
                    ForEach(Array(deck.runningTasks.prefix(3).enumerated()), id: \.element.id) { index, task in
                        runningCard(task).modeBlock(stage, .market, 3 + index)
                    }
                    if nothing {
                        Text("Nothing needs you.").font(.system(size: 12.5)).foregroundStyle(Palette.dim).padding(.top, 2)
                            .modeBlock(stage, .market, 2)
                    }
                }
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var nothing: Bool {
        deck.urgent == nil && deck.suggestion == nil && conversation.waiting == nil && approvals.banner == nil && deck.runningTasks.isEmpty
    }

    private func glass<Content: View>(warn: Bool = false, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 0) { content() }
            .padding(.horizontal, 14)
            .padding(.vertical, 13)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 13).fill(LinearGradient(
                colors: warn
                    ? [Palette.amber.opacity(0.12), Palette.amber.opacity(0.03)]
                    : [Color(hex: 0x82BEFF, opacity: 0.09), Color(hex: 0x82BEFF, opacity: 0.035)],
                startPoint: .top, endPoint: .bottom)))
            .overlay(RoundedRectangle(cornerRadius: 13).strokeBorder(warn ? Palette.amber.opacity(0.55) : Palette.edge, lineWidth: 1))
    }

    private func lab(_ icon: String, _ text: String, colour: Color = Palette.dim) -> some View {
        HStack(spacing: 6) {
            Image(systemName: icon).font(.system(size: 9))
            Text(text).font(MarketLook.label(8.5)).tracking(1.1)
        }
        .foregroundStyle(colour)
    }

    private func pill(_ title: String, icon: String? = nil, filled: Bool = false) -> some View {
        HStack(spacing: 6) {
            if let icon { Image(systemName: icon).font(.system(size: 9)) }
            Text(title).font(.system(size: 12, weight: filled ? .semibold : .regular))
        }
        .foregroundStyle(filled ? Color(hex: 0x1D1405) : Palette.ink)
        .padding(.horizontal, 14)
        .frame(height: 30)
        .background(Capsule().fill(filled ? Palette.amber : Color.clear))
        .overlay(Capsule().strokeBorder(filled ? Palette.amber : Color(hex: 0x8CC8FF, opacity: 0.3), lineWidth: 1))
        .contentShape(Capsule())
    }

    private func approvalCard(_ action: PendingAction) -> some View {
        glass(warn: true) {
            lab("shield", action.tier >= 3 ? "NEEDS YOUR YES · AND YOUR PIN" : "NEEDS YOUR YES", colour: Palette.amber)
            Text(action.summary)
                .font(.system(size: 15, weight: .medium))
                .lineSpacing(2)
                .padding(.top, 8)
                .fixedSize(horizontal: false, vertical: true)
            Text(ApprovalFlow.detail(action)).font(.system(size: 11.5)).foregroundStyle(Palette.dim).padding(.top, 4)
            if flow.askingPin {
                PinRow(
                    action: action, flow: flow, conversation: conversation, ink: Palette.ink, faint: Palette.dim,
                    line: Color(hex: 0x8CC8FF, opacity: 0.3), accent: Palette.amber, accentInk: Color(hex: 0x1D1405),
                    font: .system(size: 12), focus: $pinFocused)
                    .padding(.top, 10)
            } else {
                HStack(spacing: 8) {
                    Button { flow.yes(action, conversation); pinFocused = action.tier >= 3 } label: { pill("Approve", filled: true) }
                        .buttonStyle(.plain)
                    Button { flow.no(action, conversation) } label: { pill("Not now") }.buttonStyle(.plain)
                }
                .padding(.top, 10)
            }
            if let answer = flow.answer { Text(answer).font(.system(size: 12)).padding(.top, 6) }
        }
    }

    private func runningCard(_ task: TaskRow) -> some View {
        glass {
            lab("laptopcomputer", "RUNNING · \(task.agentName.uppercased()) · MAC")
            Text(task.title).font(.system(size: 15, weight: .medium)).lineLimit(2).padding(.top, 8)
                .fixedSize(horizontal: false, vertical: true)
            if let done = task.done, let total = task.total, total > 0 {
                HStack(spacing: 4) {
                    ForEach(0..<min(total, 12), id: \.self) { step in
                        Capsule()
                            .fill(step < done ? Palette.cyan : Color(hex: 0x8CC8FF, opacity: 0.18))
                            .frame(height: 3)
                            .shadow(color: step < done ? Palette.cyan.opacity(0.8) : .clear, radius: 3)
                    }
                    Text("\(done)/\(total)").font(MarketLook.label(9.5)).foregroundStyle(Palette.cyan).padding(.leading, 5)
                }
                .padding(.top, 9)
            }
            if let current = task.current ?? task.steps.last {
                Text(current).font(.system(size: 11.5)).foregroundStyle(Palette.dim).lineLimit(1).padding(.top, 5)
            }
            Button { actions.stopTask(task.id) } label: { pill("Stop", icon: "stop") }
                .buttonStyle(.plain)
                .padding(.top, 10)
        }
    }

    private func controlCard(_ banner: String) -> some View {
        glass {
            lab("hand.point.up.left", "CONTROLLING THIS MAC", colour: Palette.amber)
            Text(banner).font(.system(size: 12.5)).padding(.top, 7).fixedSize(horizontal: false, vertical: true)
            Button { Task { await approvals.stop() } } label: { pill("Stop", icon: "stop") }
                .buttonStyle(.plain)
                .padding(.top, 9)
        }
    }

    private func urgentCard(_ event: DeviceEvent) -> some View {
        glass(warn: true) {
            lab("exclamationmark.triangle", (event.place?.uppercased() ?? "URGENT") + (event.at.map { " · " + Date(timeIntervalSince1970: $0).formatted(date: .omitted, time: .shortened) } ?? ""), colour: Palette.amber)
            Text(AnswerText.attributed(event.title.isEmpty ? event.text : event.title, down: Palette.down, up: Palette.up))
                .font(.system(size: 15, weight: .medium)).padding(.top, 8).fixedSize(horizontal: false, vertical: true)
            if !event.title.isEmpty && !event.text.isEmpty {
                Text(event.text).font(.system(size: 11.5)).foregroundStyle(Palette.dim).padding(.top, 4)
            }
            HStack(spacing: 8) {
                if let category = event.category {
                    Button { actions.openCategory(category) } label: { pill("Dekho", filled: true) }.buttonStyle(.plain)
                }
                Button { actions.dismissUrgent() } label: { pill("Theek hai") }.buttonStyle(.plain)
            }
            .padding(.top, 10)
        }
    }

    private func suggestionCard(_ offer: ModeSuggestion) -> some View {
        glass {
            HStack(spacing: 6) {
                ModeGlyph(mode: offer.mode, size: 10)
                Text("\(offer.mode.label.uppercased()) · \(offer.mode.mood.uppercased())").font(MarketLook.label(8.5)).tracking(1.1)
            }
            .foregroundStyle(Palette.dim)
            Text(offer.text).font(.system(size: 14, weight: .medium)).padding(.top, 8).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Button { actions.accept(false) } label: { pill("Haan", filled: true) }.buttonStyle(.plain)
                Button { actions.dismissSuggestion() } label: { pill("Abhi nahi") }.buttonStyle(.plain)
                if offer.daily { Button { actions.accept(true) } label: { pill("Roz khud karo") }.buttonStyle(.plain) }
            }
            .padding(.top, 10)
        }
    }
}

/// The devices under the ring, as chips that wrap: each one's kind, its name, and a dot that
/// is lit while it is connected.
struct FlowChips: View {
    let devices: [PairedDevice]

    var body: some View {
        let rows = stride(from: 0, to: devices.count, by: 3).map { Array(devices[$0..<min($0 + 3, devices.count)]) }
        VStack(spacing: 7) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                HStack(spacing: 7) {
                    ForEach(row) { device in chip(device) }
                }
            }
        }
    }

    static func symbol(_ kind: String) -> String {
        switch kind {
        case "android", "ios": return "iphone"
        case "mac": return "laptopcomputer"
        case "windows": return "pc"
        default: return "circle.grid.2x2"
        }
    }

    private func chip(_ device: PairedDevice) -> some View {
        HStack(spacing: 6) {
            Image(systemName: FlowChips.symbol(device.kind)).font(.system(size: 10))
            Text(device.name).font(.system(size: 11.5)).lineLimit(1)
            Circle()
                .fill(device.connected ? MarketLook.Palette.up : MarketLook.Palette.dim.opacity(0.5))
                .frame(width: 5, height: 5)
                .shadow(color: device.connected ? MarketLook.Palette.up : .clear, radius: 3.5)
        }
        .foregroundStyle(Color(hex: 0xC9E3F7))
        .padding(.horizontal, 10)
        .frame(height: 26)
        .background(Capsule().fill(Color(hex: 0x78B4FF, opacity: 0.07)))
        .overlay(Capsule().strokeBorder(MarketLook.Palette.edge, lineWidth: 1))
        .help(device.status())
    }
}
