import AppKit
import Combine
import IraKit
import SwiftUI

/// Ira's three modes on the Mac (docs/design/modes.md): which look is on screen, the change
/// between them, and keeping the server and this Mac in step.
///
/// * Sukoon is an island near the menu bar; Kaam and Market are one window, either look.
/// * A change is one object travelling and changing shape between its places (an overlay
///   carries it), while the old look leaves and the new one spreads from the object.
/// * Ira opens in Sukoon and tells the server; it follows the server's `mode` frames and a
///   reply that switched; a server without modes (404) is left alone and nothing is said.
/// * Prices are read only while a look that shows them is on screen.
@MainActor
final class ModeController: NSObject {
    let stage = ModeStage()
    let deck = ModeDeck()
    let docks = ModeDocks()
    let windowModel = ModeWindowModel()
    private(set) var machine = ModeMachine()
    private let model: AppModel
    private let keys = PassthroughSubject<Character, Never>()

    /// The main Ira window is the one in front: the island does not echo what it shows.
    var mainWindowInFront: () -> Bool = { false }
    /// Open the main window on Chat.
    var openChat: () -> Void = {}
    /// Open the main window on a category of the feed.
    var openCategory: (String) -> Void = { _ in }
    /// The main window shows this category now.
    var showingCategory: (String) -> Bool = { _ in false }
    /// The person's feed: "Theek hai" to a high item is sent through it.
    weak var feed: FeedModel?
    /// The shortcut that brings Ira forward, as text ("⌥Space").
    var hotKeyText: () -> String = { "⌥Space" }

    private var islandPanel: IslandPanel?
    private var islandHost: NSHostingView<IslandRoot>?
    private var windowController: ModeWindowController?
    private let overlay = ObjectOverlay()
    private var ticker: Timer?
    private var startedAt: CFTimeInterval = 0
    private var fromWasShown = false
    private var queued: (mode: IraMode, activate: Bool)?
    private var islandHold = Date.distantPast
    private var islandHover = false
    private var islandShown = false
    private var islandRecheck: DispatchWorkItem?
    private var marketLoop: Task<Void, Never>?
    private var housekeeping: Timer?
    private var housekeepingTicks = 0
    private var lastRead = Date.distantPast
    /// When the person last chose a mode here: a read sent before it is older news.
    private var lastChoice = Date.distantPast
    private var keyMonitor: Any?
    private var watchers: Set<AnyCancellable> = []
    private var observers: [NSObjectProtocol] = []

    init(model: AppModel) {
        self.model = model
        super.init()
    }

    var actions: ModeActions {
        ModeActions(
            choose: { [weak self] in self?.choose($0) },
            send: { [weak self] in self?.send($0) },
            toggleMic: { [weak self] in self?.model.conversation.toggleListening() },
            accept: { [weak self] in self?.accept(daily: $0) },
            dismissSuggestion: { [weak self] in self?.dismissSuggestion() },
            dismissUrgent: { [weak self] in self?.dismissUrgent() },
            stopTask: { [weak self] id in Task { await self?.model.stopTask(id) } },
            openChat: { [weak self] in self?.openChat() },
            openCategory: { [weak self] in self?.openCategory($0) },
            hoverIsland: { [weak self] in self?.hover($0) },
            closeIsland: { [weak self] in self?.holdIsland(0) })
    }

    // MARK: Starting

    /// Ira opens in Sukoon, and tells the server so.
    func start() {
        watch()
        run(machine.open(), activate: false)
        holdIsland(7)
    }

    private func watch() {
        let conversation = model.conversation
        conversation.$busy.removeDuplicates().dropFirst().sink { [weak self] busy in
            // An answer came: Sukoon shows it on the island for a while.
            DispatchQueue.main.async {
                guard let self else { return }
                if !busy && self.stage.shown == .sukoon { self.holdIsland(12) }
                if !busy { self.refreshLog() }
                self.updateIsland()
            }
        }.store(in: &watchers)
        Publishers.Merge4(
            conversation.$listening.map { _ in () }.eraseToAnyPublisher(),
            conversation.$mode.map { _ in () }.eraseToAnyPublisher(),
            conversation.$entries.map { _ in () }.eraseToAnyPublisher(),
            deck.$urgent.combineLatest(deck.$suggestion).map { _ in () }.eraseToAnyPublisher()
        )
        .receive(on: RunLoop.main)
        .sink { [weak self] in self?.updateIsland() }
        .store(in: &watchers)
        // Kaam's meter follows the voice, about 30 times a second at most.
        conversation.$level.combineLatest(conversation.$speechLevel, conversation.$mode)
            .throttle(for: .milliseconds(33), scheduler: RunLoop.main, latest: true)
            .sink { [weak self] level, speech, mode in
                guard let self else { return }
                let value: Double?
                switch mode {
                case .speaking: value = min(1, Double(speech) * 10)
                case .listening, .hearing: value = min(1, Double(level) * 10)
                default: value = nil
                }
                if self.deck.level != value { self.deck.level = value }
            }
            .store(in: &watchers)
        model.$deviceState.receive(on: RunLoop.main).sink { [weak self] state in
            guard let self else { return }
            if case .connected = state { self.windowModel.connected = true } else { self.windowModel.connected = false }
            self.windowModel.status = ConnectionStatus(state, paired: self.model.paired).words
        }.store(in: &watchers)
        model.$wakeListening.receive(on: RunLoop.main).sink { [weak self] _ in self?.refreshWords() }.store(in: &watchers)
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.cameBack() }
        })
        observers.append(NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.cameBack(force: true) }
        })
        // A display added, removed or rearranged: the island moves to the new top right.
        observers.append(center.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.refitIsland() }
        })
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self else { return event }
            let consumed = MainActor.assumeIsolated { self.key(event) }
            return consumed ? nil : event
        }
        refreshWords()
    }

    func refreshWords() {
        windowModel.hotKey = hotKeyText()
        windowModel.wakePhrase = model.settings.wakeWord ? model.wake.phrase : nil
    }

    // MARK: What changes the mode

    /// By hand: the switcher, a menu, a shortcut, Haan.
    func choose(_ mode: IraMode) {
        if mode == stage.shown && stage.change == nil {
            // Already this mode: bring its look forward (the window may have been closed).
            mode == .sukoon ? holdIsland(8) : showWindow(activate: true)
            return
        }
        lastChoice = Date()
        if stage.change != nil {
            queued = (mode, true)
            return
        }
        run(machine.choose(mode), activate: true)
    }

    /// The server's word: a `mode` frame from another device or the context.
    func follow(_ state: ModeState) {
        if let daily = state.marketDaily { deck.marketDaily = daily }
        follow(state.mode)
    }

    /// A reply that switched ("Ira, kaam shuru" → "Kaam mode on.").
    func follow(_ mode: IraMode) {
        if stage.change != nil {
            queued = (mode, false)
            return
        }
        run(machine.follow(mode), activate: false)
    }

    func suggest(_ offer: ModeSuggestion) {
        guard machine.suggest(offer) else { return }
        deck.suggestion = machine.suggestion
        if stage.shown == .sukoon { holdIsland(30) }
    }

    func accept(daily: Bool) {
        lastChoice = Date()
        run(machine.accept(daily: daily), activate: true)
    }

    func dismissSuggestion() {
        machine.dismiss()
        deck.suggestion = nil
    }

    /// An event from one of the person's devices. Urgent ones break through every mode.
    func event(_ event: DeviceEvent) {
        deck.events.insert(event, at: 0)
        if deck.events.count > 30 { deck.events.removeLast(deck.events.count - 30) }
        if event.urgent {
            deck.urgent = event
            Notifier.post(title: event.title.isEmpty ? "Urgent" : event.title, body: event.text)
            // It breaks through: Kaam's and Market's window comes forward, without taking the keyboard.
            if stage.shown != .sukoon, stage.change == nil { showWindow(activate: false) }
        } else if stage.shown == .sukoon {
            holdIsland(10)
        }
        updateIsland()
    }

    /// "Theek hai": a feed item's answer goes to the server, so it stops waiting everywhere.
    func dismissUrgent() {
        if let id = deck.urgent?.feedID, let feed { Task { await feed.answer(id) } }
        deck.urgent = nil
    }

    // MARK: The feed

    /// A new feed item, arriving as loudly as the server said for the person's mode. A high
    /// one breaks through every mode and waits for "Theek hai"; on a locked screen a notice
    /// names only its category and section.
    func feedArrived(_ arrival: FeedArrival) {
        let item = arrival.item
        let place = "\(item.category) · \(item.section)"
        if item.waiting {
            deck.urgent = DeviceEvent(
                event: "feed_alert", title: item.title, text: item.body.components(separatedBy: "\n").first ?? "", at: item.at,
                urgent: true, feedID: item.id, category: item.category, section: item.section)
            Notifier.post(title: place, body: ScreenLock.shared.locked ? "High" : item.title)
            if stage.shown != .sukoon, stage.change == nil { showWindow(activate: false) }
            updateIsland()
            return
        }
        guard arrival.deliver != .quiet else { return }
        deck.events.insert(DeviceEvent(event: "feed", title: place, text: item.title, at: item.at, category: item.category, section: item.section), at: 0)
        if deck.events.count > 30 { deck.events.removeLast(deck.events.count - 30) }
        guard arrival.deliver == .now else { return }  // batch: shown where the look lists them, not announced
        // At once: a notice, unless Ira's window shows that category or a mode window is in front.
        let seen = showingCategory(item.category) || (NSApp.isActive && (windowController?.window.isKeyWindow ?? false))
        if !seen {
            Notifier.post(title: place, body: ScreenLock.shared.locked ? "New in \(item.category)" : item.title)
        }
        if stage.shown == .sukoon { holdIsland(8) }
    }

    /// A high item was answered here or on another client: its alert goes.
    func feedAnswered(_ id: Int) {
        if deck.urgent?.feedID == id { deck.urgent = nil }
    }

    /// The categories were read: an unanswered high item still waits (from before Ira opened,
    /// or while it was offline), so it shows, without a notice.
    func feedWaiting(_ categories: [FeedCategory]) {
        guard deck.urgent == nil, let category = categories.first(where: { $0.urgent != nil }), let urgent = category.urgent else { return }
        deck.urgent = DeviceEvent(
            event: "feed_alert", title: urgent.title, text: "", at: urgent.at, urgent: true,
            feedID: urgent.id, category: category.name, section: urgent.section)
        updateIsland()
    }

    /// The connection to the server is back: send it what it missed, or read what changed.
    func reconnected() {
        run(machine.reconnected(), activate: false)
        refreshDevices()
    }

    /// A turn on live voice ended without saying whether it switched (its `done` does not
    /// carry the mode yet): read it.
    func readAfterTurn() {
        guard machine.serverKnowsModes else { return }
        run([.read], activate: false)
    }

    /// Ira came back to the front, or the Mac woke: not an opening. The mode on screen stays,
    /// unless the server says it changed meanwhile.
    private func cameBack(force: Bool = false) {
        guard force || Date().timeIntervalSince(lastRead) > 20 else { return }
        run(machine.reconnected(), activate: false)
    }

    /// "Hey Ira" was heard: Sukoon listens on the island, Kaam and Market in their window.
    func heardWake() {
        if stage.shown == .sukoon {
            holdIsland(8)
        } else {
            showWindow(activate: false)
        }
    }

    /// ⌥Space in Kaam or Market: the window, ready to type; again while in front, Ira hides.
    func toggleWindow() {
        guard let controller = windowController, controller.shown, NSApp.isActive, controller.window.isKeyWindow else {
            showWindow(activate: true)
            DispatchQueue.main.async { NotificationCenter.default.post(name: .iraFocusModeAsk, object: nil) }
            return
        }
        NSApp.hide(nil)
    }

    /// Roz khud karo, from Settings.
    func setMarketDaily(_ on: Bool) {
        run([.putDaily(on)], activate: false)
    }

    var islandOnScreen: Bool { islandShown }
    var windowOnScreen: Bool { windowController?.shown ?? false }

    private func send(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        model.conversation.send(text)
    }

    // MARK: Effects

    private func run(_ effects: [ModeMachine.Effect], activate: Bool) {
        for effect in effects {
            switch effect {
            case .show(let mode): showStill(mode)
            case .play(let from, let to): play(from: from, to: to, activate: activate)
            case .put(let mode): put(mode)
            case .putDaily(let on): putDaily(on)
            case .read: read()
            }
        }
        deck.suggestion = machine.suggestion
    }

    private func put(_ mode: IraMode) {
        guard let client = model.serverClient() else { return }  // not paired: sent once it is
        Task {
            do {
                let state = try await client.setMode(mode)
                machine.sent(mode)
                if let daily = state.marketDaily { deck.marketDaily = daily }
            } catch let failure as AskClient.Failure {
                if failure.status == 404 { IraLog.shared.info("this Ira has no modes yet: they stay on this Mac") }
                machine.failed(status: failure.status)
            } catch {
                machine.failed(status: nil)
            }
        }
    }

    private func putDaily(_ on: Bool) {
        guard let client = model.serverClient() else { return }
        Task {
            do {
                try await client.setMarketDaily(on)
                deck.marketDaily = on
            } catch {
                IraLog.shared.info("Roz khud karo was not saved: \(error.localizedDescription)")
            }
        }
    }

    private func read() {
        guard let client = model.serverClient() else { return }
        let asked = Date()
        lastRead = asked
        Task {
            do {
                let state = try await client.mode()
                if let daily = state.marketDaily { deck.marketDaily = daily }
                guard asked > lastChoice else { return }  // the person chose since it was asked
                follow(state.mode)
            } catch let failure as AskClient.Failure where failure.status == 404 {
                machine.failed(status: 404)
            } catch {
                // Offline: the mode on screen stays.
            }
        }
    }

    // MARK: The looks

    /// A look straight away, nothing played: the opening.
    private func showStill(_ mode: IraMode) {
        stage.show(mode)
        if mode == .sukoon {
            windowController?.hide()
            updateIsland()
        } else {
            setIsland(false, animated: false)
            showWindow(activate: false)
        }
        updatePolling()
    }

    private func makeWindow() -> ModeWindowController {
        if let windowController { return windowController }
        let view = ModeWindowView(
            stage: stage, deck: deck, conversation: model.conversation, approvals: model.approvals, model: windowModel,
            docks: docks, actions: actions, keys: keys.eraseToAnyPublisher())
        let controller = ModeWindowController(content: view)
        controller.onVisibility = { [weak self] shown in
            guard let self else { return }
            self.deck.windowShown = shown
            self.updatePolling()
        }
        windowController = controller
        return controller
    }

    private func showWindow(activate: Bool) {
        guard stage.shown != .sukoon else { return }
        let controller = makeWindow()
        controller.title(for: stage.shown)
        controller.window.alphaValue = 1
        controller.bringForward(activate: activate)
        deck.windowShown = controller.shown
        updatePolling()
    }

    private func makeIsland() -> IslandPanel {
        if let islandPanel { return islandPanel }
        let panel = IslandPanel()
        let root = IslandRoot(
            island: SukoonIsland(
                stage: stage, deck: deck, conversation: model.conversation, approvals: model.approvals, docks: docks,
                actions: actions, hotKey: hotKeyText(), wakePhrase: nil),
            words: windowModel,
            resized: { [weak self] size in self?.fitIsland(size) })
        let host = NSHostingView(rootView: root)
        // The island's own size, so `fittingSize` is the real one. With no sizing options it is
        // always zero, and the panel stayed at its first frame: 560 by 160 at the screen's bottom
        // left, the cards cut. The panel's frame is still set only by `fitIsland`.
        host.sizingOptions = [.intrinsicContentSize]
        panel.contentView = host
        islandHost = host
        islandPanel = panel
        // The pearl moves only while the island can be seen.
        observers.append(NotificationCenter.default.addObserver(
            forName: NSWindow.didChangeOcclusionStateNotification, object: panel, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.islandDrawn() }
        })
        refitIsland()
        return panel
    }

    /// The island measured as it is laid out now, and placed.
    private func refitIsland() {
        guard let host = islandHost else { return }
        host.layoutSubtreeIfNeeded()
        fitIsland(host.fittingSize)
    }

    /// The island's top right just under the menu bar, near Ira's icon in it.
    private func fitIsland(_ size: CGSize) {
        guard let panel = islandPanel, size.width > 10, size.height > 10 else { return }
        let screen = NSScreen.main ?? NSScreen.screens.first
        guard let visible = screen?.visibleFrame else { return }
        let frame = NSRect(
            x: visible.maxX - size.width + IslandRoot.trailing - 12, y: visible.maxY - size.height + IslandRoot.top - 8,
            width: size.width, height: size.height)
        if panel.frame != frame { panel.setFrame(frame, display: true) }
    }

    private func islandDrawn() {
        let drawn = islandShown && (islandPanel?.occlusionState.contains(.visible) ?? false)
        if deck.islandShown != drawn { deck.islandShown = drawn }
    }

    private func hover(_ inside: Bool) {
        islandHover = inside
        if !inside { holdIsland(3) } else { updateIsland() }
    }

    /// Keep the island up for `seconds` more (0: let it go now, if nothing else holds it).
    private func holdIsland(_ seconds: TimeInterval) {
        let until = Date().addingTimeInterval(seconds)
        islandHold = seconds == 0 ? .distantPast : max(islandHold, until)
        updateIsland()
    }

    private var islandWanted: Bool {
        guard stage.shown == .sukoon, stage.change == nil else { return false }
        let conversation = model.conversation
        if deck.urgent != nil || deck.suggestion != nil { return true }
        // Chatting in Ira's own window: the island does not echo it (an approval shows there too).
        if mainWindowInFront() { return false }
        if conversation.waiting != nil { return true }
        if conversation.listening || conversation.busy || conversation.mode == .speaking || islandHover { return true }
        return Date() < islandHold
    }

    private func updateIsland() {
        guard stage.change == nil else { return }
        setIsland(islandWanted, animated: true)
        islandRecheck?.cancel()
        if islandShown, islandHold > Date() {
            let work = DispatchWorkItem { [weak self] in self?.updateIsland() }
            islandRecheck = work
            DispatchQueue.main.asyncAfter(deadline: .now() + islandHold.timeIntervalSinceNow + 0.05, execute: work)
        }
    }

    private func setIsland(_ on: Bool, animated: Bool) {
        guard on != islandShown || (on && islandPanel?.isVisible != true) else { return }
        islandShown = on
        deck.islandShown = on
        if on {
            let panel = makeIsland()
            refitIsland()
            if !panel.isVisible { panel.alphaValue = 0 }
            panel.orderFrontRegardless()
            fade(panel, to: 1, animated: animated)
            // Measured again once SwiftUI has laid out what made the island show (an urgent alert is
            // taller than the island was): the first measure can be a layout behind.
            DispatchQueue.main.async { [weak self] in self?.refitIsland() }
        } else if let panel = islandPanel, panel.isVisible {
            fade(panel, to: 0, animated: animated) { [weak self] in
                guard let self, !self.islandShown, self.stage.change == nil else { return }
                panel.orderOut(nil)
            }
        }
    }

    private func fade(_ window: NSWindow, to alpha: CGFloat, animated: Bool, then: (() -> Void)? = nil) {
        guard animated else {
            window.alphaValue = alpha
            then?()
            return
        }
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.22
            window.animator().alphaValue = alpha
        } completionHandler: {
            MainActor.assumeIsolated { then?() }
        }
    }

    // MARK: The change

    private func surface(_ look: IraMode) -> NSWindow? {
        look == .sukoon ? islandPanel : windowController?.window
    }

    private func play(from: IraMode, to: IraMode, activate: Bool) {
        if stage.change != nil { finish() }
        let reduced = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        IraLog.shared.info("mode \(from.rawValue) → \(to.rawValue)")
        fromWasShown = from == .sukoon ? islandShown : windowOnScreen
        // The new look, on screen unseen, so its place is known.
        if to == .sukoon {
            let panel = makeIsland()
            refitIsland()
            if !panel.isVisible { panel.alphaValue = 0 }
            panel.orderFrontRegardless()
            islandShown = true
            deck.islandShown = true
        } else {
            let controller = makeWindow()
            controller.title(for: to)
            let crossing = from == .sukoon
            if crossing || !controller.window.isVisible { controller.prepare() }
            if activate {
                NSApp.activate(ignoringOtherApps: true)
                controller.window.makeKeyAndOrderFront(nil)
            } else {
                controller.window.orderFrontRegardless()
            }
            controller.closedByPerson = false
            if from == .sukoon { setIslandFlag(fromWasShown) }
        }
        stage.begin(from: from, to: to, reduced: reduced)
        // The object leaves its old look now; it is drawn by the overlay from here.
        if !reduced {
            let a = dockOnScreen(from)
            overlay.show(over: overlayFrame(around: dockOnScreen(to)))
            overlay.draw(
                IraObject.shape(from, t: ObjectClock.ms(), palette: palette), t: ObjectClock.ms(), centre: NSPoint(x: a.midX, y: a.midY),
                size: CGFloat(IraObject.canvas(for: from, width: Double(a.width))), warm: deck.urgent != nil)
        }
        startedAt = CACurrentMediaTime()
        // One turn of the run loop, so the new look is laid out and its place known.
        DispatchQueue.main.async { [weak self] in
            guard let self, self.stage.change != nil else { return }
            if let window = self.surface(to), let content = window.contentView {
                let start = self.dockOnScreen(from)
                let local = self.local(NSPoint(x: start.midX, y: start.midY), in: window)
                let corners = [CGPoint.zero, CGPoint(x: content.bounds.width, y: 0), CGPoint(x: 0, y: content.bounds.height),
                               CGPoint(x: content.bounds.width, y: content.bounds.height)]
                self.stage.spreadSize[to] = (corners.map { hypot($0.x - local.x, $0.y - local.y) }.max() ?? 1400) + 60
            }
            let timer = Timer(timeInterval: 1.0 / 60, target: self, selector: #selector(self.tick), userInfo: nil, repeats: true)
            RunLoop.main.add(timer, forMode: .common)
            self.ticker = timer
            self.tick()
        }
    }

    private func setIslandFlag(_ on: Bool) {
        // Leaving Sukoon: the island goes with the change, whatever it showed.
        islandShown = false
        deck.islandShown = false
        if !on { islandPanel?.alphaValue = 0 }
    }

    private var palette: [IraObject.RGB] { deck.urgent != nil ? IraObject.warm : IraObject.pearl }

    @objc private func tick() {
        guard let change = stage.change else {
            ticker?.invalidate()
            ticker = nil
            return
        }
        let ms = (CACurrentMediaTime() - startedAt) * 1000
        if ms >= ModeSwitch.duration(reduced: change.reduced) {
            finish()
            return
        }
        stage.advance(ms)
        let crossing = change.crossing
        // In the one window (Kaam and Market), a window that was closed fades in as it comes.
        let appearing = crossing || !fromWasShown
        if change.reduced {
            let b = CGFloat(ModeSwitch.fade(ms))
            if crossing { surface(change.from)?.alphaValue = fromWasShown ? 1 - b : 0 }
            if appearing { surface(change.to)?.alphaValue = b }
            return
        }
        let t = ObjectClock.ms()
        let frame = ChangeFrame.at(
            ms, from: change.from, to: change.to, fromDock: dockOnScreen(change.from), toDock: dockOnScreen(change.to),
            fromWasShown: fromWasShown, t: t, palette: palette)
        overlay.draw(frame.state, t: t, centre: frame.centre, size: frame.size, warm: deck.urgent != nil)
        if let window = surface(change.to) { stage.spreadFrom[change.to] = local(frame.centre, in: window) }
        if crossing { surface(change.from)?.alphaValue = frame.fromAlpha }
        if appearing { surface(change.to)?.alphaValue = frame.toAlpha }
    }

    private func finish() {
        ticker?.invalidate()
        ticker = nil
        guard let change = stage.change else { return }
        overlay.hide()
        if change.crossing {
            if change.from == .sukoon {
                islandPanel?.orderOut(nil)
                islandPanel?.alphaValue = 1
            } else {
                windowController?.hide()
            }
        }
        surface(change.to)?.alphaValue = 1
        surface(change.to)?.invalidateShadow()
        stage.end()
        if change.to == .sukoon {
            islandShown = true
            deck.islandShown = true
            holdIsland(6)
        } else {
            deck.windowShown = windowOnScreen
            // macOS says a window is visible a moment after it is: look again then.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
                guard let self, self.stage.change == nil, self.stage.shown != .sukoon else { return }
                self.deck.windowShown = self.windowOnScreen
                self.updatePolling()
            }
        }
        updatePolling()
        if let next = queued {
            queued = nil
            next.activate ? choose(next.mode) : follow(next.mode)
        }
    }

    /// Where a look's object sits on screen; until its look has been laid out, where it will be.
    private func dockOnScreen(_ look: IraMode) -> NSRect {
        if let window = surface(look), let content = window.contentView, let rect = docks.rects[look], rect.width > 0 {
            let flipped = NSRect(x: rect.minX, y: content.bounds.height - rect.maxY, width: rect.width, height: rect.height)
            return window.convertToScreen(flipped)
        }
        switch look {
        case .sukoon:
            let visible = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1512, height: 945)
            return NSRect(x: visible.maxX - 12 - 520 + 22 + 6, y: visible.maxY - 8 - 18 - 62, width: 56, height: 56)
        case .kaam:
            let frame = windowController?.window.frame ?? NSRect(x: 0, y: 0, width: 1040, height: 594)
            return NSRect(x: frame.minX + 33, y: frame.maxY - 34 - 98, width: 34, height: 34)
        case .market:
            let frame = windowController?.window.frame ?? NSRect(x: 0, y: 0, width: 1040, height: 594)
            return NSRect(x: frame.midX - 142, y: frame.midY - 142, width: 284, height: 284)
        }
    }

    /// A screen point in a window's own coordinates, top-left, as SwiftUI's are.
    private func local(_ point: NSPoint, in window: NSWindow) -> CGPoint {
        CGPoint(x: point.x - window.frame.minX, y: window.frame.maxY - point.y)
    }

    /// The screen the object arrives on (a window shows on one display at a time).
    private func overlayFrame(around dock: NSRect) -> NSRect {
        let centre = NSPoint(x: dock.midX, y: dock.midY)
        let screen = NSScreen.screens.first { $0.frame.contains(centre) } ?? NSScreen.main ?? NSScreen.screens.first
        return screen?.frame ?? NSRect(x: 0, y: 0, width: 1512, height: 982)
    }

    // MARK: Reading the server while a look shows it

    private func updatePolling() {
        let window = deck.windowShown && stage.shown != .sukoon
        if window && marketLoop == nil && model.paired {
            marketLoop = Task { [weak self] in await self?.pollMarket() }
        } else if !window {
            marketLoop?.cancel()
            marketLoop = nil
        }
        if window && housekeeping == nil {
            housekeepingTicks = 0
            refreshTasks()
            refreshDevices()
            refreshLog()
            let timer = Timer(timeInterval: 2, repeats: true) { [weak self] _ in
                MainActor.assumeIsolated { self?.keepUp() }
            }
            RunLoop.main.add(timer, forMode: .common)
            housekeeping = timer
        } else if !window {
            housekeeping?.invalidate()
            housekeeping = nil
        }
    }

    /// Every 3 s while the market is open, every minute otherwise; a server with no feed is
    /// asked again in ten minutes, a feed that is down in fifteen seconds.
    private func pollMarket() async {
        while !Task.isCancelled {
            var wait: Double = 60
            if let client = model.serverClient() {
                do {
                    let feed = try await client.market()
                    deck.market = .fresh(feed)
                    wait = feed.pollSeconds
                } catch let failure as AskClient.Failure where failure.status == 404 {
                    deck.market = .notSetUp
                    wait = 600
                } catch {
                    if Task.isCancelled { return }
                    deck.market = deck.market.feed.map(MarketReading.stale) ?? .down
                    wait = 15
                }
            }
            try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
        }
    }

    private func keepUp() {
        housekeepingTicks += 1
        refreshTasks()
        if housekeepingTicks % 15 == 0 { refreshDevices() }
        if housekeepingTicks % 10 == 0, stage.shown == .kaam { refreshLog() }
    }

    private func refreshTasks() {
        let rows = model.codeJobs.map(TaskRow.init).sorted { $0.started > $1.started }
        if rows != deck.tasks { deck.tasks = rows }
    }

    private func refreshDevices() {
        guard let client = model.serverClient() else { return }
        Task {
            if let devices = try? await client.devices() { deck.devices = devices }
        }
    }

    private func refreshLog() {
        guard deck.windowShown, let client = model.serverClient() else { return }
        Task {
            if let rows = try? await client.activity(limit: 12) { deck.log = rows }
        }
    }

    // MARK: Keys

    /// Kaam's keys, typed in its window when the ask line does not have the keyboard.
    private func key(_ event: NSEvent) -> Bool {
        guard let window = windowController?.window, event.window === window, stage.shown == .kaam, stage.change == nil else { return false }
        guard event.modifierFlags.intersection([.command, .control, .option]).isEmpty else { return false }
        let editing = window.firstResponder is NSText
        if event.keyCode == 53 {  // esc: the keys come back
            guard editing else { return false }
            window.makeFirstResponder(nil)
            return true
        }
        guard !editing, let key = event.charactersIgnoringModifiers?.lowercased().first, "ynsdlmkhraxo".contains(key) else { return false }
        keys.send(key)
        return true
    }
}
