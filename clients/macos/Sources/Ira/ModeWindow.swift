import AppKit
import Combine
import IraKit
import SwiftUI

/// Kaam and Market are windows; one window holds both, so a change between them happens in
/// place: the new look's background spreads from the object over the old one.
struct ModeWindowView: View {
    @ObservedObject var stage: ModeStage
    @ObservedObject var deck: ModeDeck
    @ObservedObject var conversation: Conversation
    @ObservedObject var approvals: ApprovalMonitor
    @ObservedObject var model: ModeWindowModel
    let docks: ModeDocks
    let actions: ModeActions
    let keys: AnyPublisher<Character, Never>

    var body: some View {
        ZStack {
            if stage.present(.kaam) {
                KaamLook(
                    stage: stage, deck: deck, conversation: conversation, approvals: approvals, docks: docks, actions: actions,
                    connected: model.connected, wakePhrase: model.wakePhrase, hotKey: model.hotKey, keys: keys)
                    .zIndex(stage.change?.to == .kaam ? 1 : 0)
            }
            if stage.present(.market) {
                MarketLook(
                    stage: stage, deck: deck, conversation: conversation, approvals: approvals, docks: docks, actions: actions,
                    status: model.status, hotKey: model.hotKey)
                    .zIndex(stage.change?.to == .market ? 1 : 0)
            }
        }
        .frame(minWidth: 1020, minHeight: 560)
        .ignoresSafeArea()
    }
}

/// What the mode window shows of the app beyond the conversation: kept current by the controller.
@MainActor
final class ModeWindowModel: ObservableObject {
    @Published var connected = false
    @Published var status = "Offline"
    @Published var wakePhrase: String?
    @Published var hotKey = "⌥Space"
}

/// The object between two places while a change plays: a clear panel over everything, which
/// takes no clicks, drawing only the object.
@MainActor
final class ObjectOverlay {
    final class Model: ObservableObject {
        @Published var state = IraObject.shape(.sukoon, t: 0)
        @Published var t: Double = 0
        @Published var centre = CGPoint.zero
        @Published var size: CGFloat = 0
        @Published var warm = false
    }

    struct Drawing: View {
        @ObservedObject var model: Model

        var body: some View {
            ZStack(alignment: .topLeading) {
                Color.clear
                ObjectCanvas(state: model.state, t: model.t, warm: model.warm)
                    .frame(width: model.size, height: model.size)
                    .position(model.centre)
            }
        }
    }

    let model = Model()
    private(set) lazy var panel: NSPanel = {
        let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        panel.level = .popUpMenu
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.contentView = NSHostingView(rootView: Drawing(model: model))
        return panel
    }()

    /// Show the overlay over `frame` (screen coordinates).
    func show(over frame: NSRect) {
        panel.setFrame(frame, display: false)
        panel.orderFrontRegardless()
    }

    /// The object at `centre` (screen coordinates), `size` points across.
    func draw(_ state: IraObject.State, t: Double, centre: NSPoint, size: CGFloat, warm: Bool) {
        let frame = panel.frame
        model.state = state
        model.t = t
        model.warm = warm
        model.size = size
        model.centre = CGPoint(x: centre.x - frame.minX, y: frame.maxY - centre.y)
    }

    func hide() {
        panel.orderOut(nil)
    }
}

/// The window Kaam and Market live in: its frame kept between launches, closed without
/// quitting, and never the app's main Ira window (Chat, Drop, This Mac, Settings stay there).
@MainActor
final class ModeWindowController: NSObject, NSWindowDelegate {
    let window: NSWindow
    /// The person closed it: it stays closed until they ask for it or switch mode again.
    var closedByPerson = false
    var onVisibility: ((Bool) -> Void)?

    static let frameName = "IraModeWindow"

    init<Content: View>(content: Content) {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1040, height: 594),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false)
        super.init()
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.title = "Ira · Kaam"
        window.isOpaque = false
        window.backgroundColor = .clear
        window.appearance = NSAppearance(named: .darkAqua)
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 1020, height: 560)
        window.collectionBehavior = [.moveToActiveSpace, .fullScreenPrimary]
        window.isMovableByWindowBackground = false
        let host = NSHostingView(rootView: content)
        host.sizingOptions = []
        window.contentView = host
        window.delegate = self
        if !window.setFrameUsingName(ModeWindowController.frameName) { window.center() }
        window.setFrameAutosaveName(ModeWindowController.frameName)
        NotificationCenter.default.addObserver(
            self, selector: #selector(occlusionChanged), name: NSWindow.didChangeOcclusionStateNotification, object: window)
    }

    var shown: Bool {
        window.isVisible && !window.isMiniaturized && window.occlusionState.contains(.visible) && window.alphaValue > 0.01
    }

    @objc private func occlusionChanged() {
        onVisibility?(shown)
    }

    func title(for mode: IraMode) {
        window.title = "Ira · \(mode.label)"
    }

    /// On screen, unseen, laid out: so a change knows where the object goes.
    func prepare() {
        if !window.isVisible {
            window.alphaValue = 0
            window.orderFront(nil)
        }
        window.contentView?.layoutSubtreeIfNeeded()
    }

    func bringForward(activate: Bool) {
        closedByPerson = false
        if window.isMiniaturized { window.deminiaturize(nil) }
        if activate {
            NSApp.activate(ignoringOtherApps: true)
            window.makeKeyAndOrderFront(nil)
        } else {
            window.orderFrontRegardless()
        }
        onVisibility?(shown)
    }

    func hide() {
        window.orderOut(nil)
        window.alphaValue = 1
        onVisibility?(false)
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        closedByPerson = true
        hide()
        return false
    }

    func windowDidMiniaturize(_ notification: Notification) { onVisibility?(false) }
    func windowDidDeminiaturize(_ notification: Notification) { onVisibility?(shown) }
}
