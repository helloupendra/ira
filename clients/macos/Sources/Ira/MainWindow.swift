import AppKit
import IraKit
import SwiftUI

/// The parts of Ira's window, in its sidebar.
enum Pane: String, CaseIterable, Identifiable {
    case chat, drop, thisMac, settings

    var id: String { rawValue }

    var title: String {
        switch self {
        case .chat: return "Chat"
        case .drop: return "Drop"
        case .thisMac: return "This Mac"
        case .settings: return "Settings"
        }
    }

    var icon: String {
        switch self {
        case .chat: return "bubble.left.and.bubble.right"
        case .drop: return "tray.and.arrow.down"
        case .thisMac: return "laptopcomputer"
        case .settings: return "gearshape"
        }
    }
}

/// What the sidebar has selected: a part of the window, one of today's conversations, or a
/// category of the person's feed.
enum SidebarItem: Hashable {
    case pane(Pane)
    case conversation(String)
    case category(String)
}

/// The window's own state: the part shown, kept for the next launch.
@MainActor
final class WindowState: ObservableObject {
    private static let key = "windowPane"
    private static let categoryKey = "windowFeedCategory"

    private let defaults: UserDefaults

    @Published var selection: SidebarItem? {
        didSet {
            switch selection {
            case .pane(let pane):
                defaults.set(pane.rawValue, forKey: WindowState.key)
            case .category(let name):
                defaults.set("feed", forKey: WindowState.key)
                defaults.set(name, forKey: WindowState.categoryKey)
            default:
                break
            }
        }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        let saved = defaults.string(forKey: WindowState.key)
        if saved == "feed", let name = defaults.string(forKey: WindowState.categoryKey) {
            selection = .category(name)
        } else {
            selection = .pane(saved.flatMap(Pane.init(rawValue:)) ?? .chat)
        }
    }

    var pane: Pane {
        if case .pane(let pane) = selection { return pane }
        return .chat
    }

    /// The feed category shown, if one is.
    var category: String? {
        if case .category(let name) = selection { return name }
        return nil
    }
}

/// Ira's one window: a sidebar (Chat, Drop, This Mac, Settings and today's conversations) and the part chosen.
/// Before this Mac is paired, the whole window is the first-run setup.
struct AppWindowView: View {
    @ObservedObject var model: AppModel
    @ObservedObject var conversation: Conversation
    @ObservedObject var feed: FeedModel
    @ObservedObject var state: WindowState
    let hotKeyChanged: () -> Void

    var body: some View {
        Group {
            switch model.screen {
            case .setup:
                SetupView(model: model, conversation: conversation)
                    .frame(maxWidth: 560, maxHeight: .infinity, alignment: .top)
                    .frame(maxWidth: .infinity)
            case .keyProblem:
                KeyProblemView(model: model)
                    .frame(maxWidth: 560, maxHeight: .infinity, alignment: .top)
                    .frame(maxWidth: .infinity)
            case .chat:
                NavigationSplitView {
                    Sidebar(conversation: conversation, drop: model.drop, feed: model.feed, state: state)
                        .navigationSplitViewColumnWidth(min: 190, ideal: 220, max: 300)
                        .scrollContentBackground(.hidden)
                        .background(Presence.bg)
                } detail: {
                    Group {
                        if let name = state.category, feed.available, feed.book.category(name) != nil {
                            FeedPane(feed: feed, name: name, assistant: model.assistant)
                        } else {
                            switch state.pane {
                            case .chat: ChatView(model: model, conversation: conversation, openPane: { state.selection = .pane($0) })
                        case .drop: DropPane(drop: model.drop)
                        case .thisMac: ThisMacPane(model: model, conversation: conversation)
                            case .settings:
                                SettingsView(model: model, conversation: conversation, hotKeyChanged: hotKeyChanged)
                                    .navigationTitle("Settings")
                            }
                        }
                    }
                    .clipped()
                    .overlay(alignment: .top) { Rectangle().fill(Presence.line).frame(height: 1) }
                    .background(Presence.bg.ignoresSafeArea())
                }
                .toolbarBackground(.hidden, for: .windowToolbar)
                .tint(Presence.green)
            }
        }
        .frame(minWidth: 760, minHeight: 520)
        .background(Presence.bg)
    }
}

struct Sidebar: View {
    @ObservedObject var conversation: Conversation
    @ObservedObject var drop: DropBox
    @ObservedObject var feed: FeedModel
    @ObservedObject var state: WindowState

    var body: some View {
        List(selection: $state.selection) {
            Section {
                // Chat, then the feed's categories beside it (only for the feed's owner), then the rest.
                Label(Pane.chat.title, systemImage: Pane.chat.icon).tag(SidebarItem.pane(.chat))
                if feed.available {
                    ForEach(feed.categories) { category in
                        CategoryRow(category: category).tag(SidebarItem.category(category.name))
                    }
                }
                ForEach(Pane.allCases.filter { $0 != .chat }) { pane in
                    Label(pane.title, systemImage: pane.icon)
                        .badge(pane == .drop ? drop.unseen : 0)
                        .tag(SidebarItem.pane(pane))
                }
            }
            Section {
                if conversation.today.isEmpty {
                    Text("No conversations yet today")
                        .font(Presence.secondary)
                        .foregroundStyle(Presence.faint)
                }
                ForEach(conversation.today) { row in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.title)
                            .font(Presence.secondary)
                            .foregroundStyle(Presence.ink)
                            .lineLimit(1)
                            .fontWeight(row.id == conversation.conversationID ? .semibold : .regular)
                        Text("\(row.turns) \(row.turns == 1 ? "turn" : "turns") · \(row.lastAt.formatted(date: .omitted, time: .shortened))")
                            .font(.system(size: 11))
                            .foregroundStyle(Presence.faint)
                    }
                    .tag(SidebarItem.conversation(row.id))
                    .help(row.title)
                }
            } header: {
                Text("TODAY").font(Presence.label).tracking(1.1).foregroundStyle(Presence.faint)
            }
        }
        .listStyle(.sidebar)
        .onChange(of: state.selection) { _, selection in
            guard case .conversation(let id) = selection else { return }
            state.selection = .pane(.chat)
            Task { await conversation.open(id) }
        }
        .onChange(of: conversation.busy) { _, busy in
            if !busy { Task { await conversation.loadToday() } }
        }
        .task { await conversation.loadToday() }
    }
}

/// A category in the sidebar: its name, and what waits there. A red count while a high item
/// waits for "Theek hai", else the unread count.
struct CategoryRow: View {
    let category: FeedCategory

    static func counts(_ category: FeedCategory) -> String {
        var parts: [String] = []
        if category.unread > 0 { parts.append("\(category.unread) unread") }
        if category.high > 0 { parts.append(category.high == 1 ? "1 high item waits for your answer" : "\(category.high) high items wait for your answer") }
        return parts.joined(separator: " · ")
    }

    static func icon(_ name: String) -> String {
        switch name.lowercased() {
        case "market": return "chart.bar.xaxis"
        case "github": return "arrow.triangle.branch"
        default: return "tray.full"
        }
    }

    var body: some View {
        HStack(spacing: 6) {
            Label(category.name, systemImage: CategoryRow.icon(category.name))
            Spacer(minLength: 4)
            // One count: what is unread (or, all read, what still waits), red while a high item waits.
            let count = category.unread > 0 ? category.unread : category.high
            if count > 0 {
                Text("\(count)")
                    .font(.system(size: 11, weight: category.high > 0 ? .bold : .semibold, design: .rounded))
                    .foregroundStyle(category.high > 0 ? Color.white : Presence.green)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1)
                    .background(Capsule().fill(category.high > 0 ? Color(hex: 0xC2412F) : Color.clear))
                    .help(CategoryRow.counts(category))
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(category.name)" + (category.unread > 0 ? ", \(category.unread) unread" : "") + (category.high > 0 ? ", \(category.high) waiting" : ""))
    }
}

/// The window: one per run, kept when closed (Ira goes on working without it), its frame
/// remembered. It follows the person to the Space they are on, a full-screen app's too.
@MainActor
final class MainWindowController: NSObject, NSWindowDelegate {
    let window: NSWindow
    let state = WindowState()
    /// The window was closed: the microphone stops with it.
    var onClose: (() -> Void)?

    init(model: AppModel, hotKeyChanged: @escaping () -> Void) {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 980, height: 660),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false)
        super.init()
        window.title = "Ira"
        window.backgroundColor = NSColor(Presence.bg)
        // No band of its own: the header sits on the window's background, and each pane is cut
        // off below it (`clipped`), so messages never scroll through it.
        window.titlebarAppearsTransparent = true
        window.toolbarStyle = .unified  // one height on every pane, so the sidebar never jumps
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 760, height: 520)
        window.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        window.contentView = NSHostingView(rootView: AppWindowView(
            model: model, conversation: model.conversation, feed: model.feed, state: state, hotKeyChanged: hotKeyChanged))
        window.delegate = self
        if !window.setFrameUsingName(MainWindowController.frameName) { window.center() }
        window.setFrameAutosaveName(MainWindowController.frameName)
    }

    static let frameName = "IraMain"

    var isShown: Bool { window.isVisible && !window.isMiniaturized }

    /// Bring the window forward on [pane]; on Chat, with the Ask field taking the keyboard.
    func show(_ pane: Pane? = nil) {
        if let pane { state.selection = .pane(pane) }
        NSApp.activate(ignoringOtherApps: true)
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        if state.category == nil && state.pane == .chat {
            // After the pane is drawn, so its Ask field is there to take the keyboard.
            DispatchQueue.main.async { NotificationCenter.default.post(name: .iraFocusInput, object: nil) }
        }
    }

    /// Bring the window forward on a category of the feed.
    func show(category name: String) {
        state.selection = .category(name)
        show()
    }

    /// The window is on screen and shows `name`: what arrives there is read.
    func showing(category name: String) -> Bool {
        isShown && window.occlusionState.contains(.visible) && state.category == name
    }

    func windowWillClose(_ notification: Notification) {
        onClose?()
    }
}
