import AppKit
import IraKit
import SwiftUI

/// The feed drawn into PNGs with the modes' snapshots (`IRA_SNAPSHOT_MODES`): a category in
/// Ira's window, light and dark, and how the island and Kaam show it. Sample lines in
/// OpenFNO's own wording; the prices and times are made up. No server, no Keychain.
extension ModeSnapshot {
    static func feed(_ scene: Scene, into folder: URL) {
        let defaults = UserDefaults(suiteName: suite)!
        let settings = AppSettings(defaults: defaults)
        let feed = FeedModel()
        let drop = DropBox(settings: settings, secrets: MemorySecretStore())
        let state = WindowState(defaults: defaults)
        state.selection = .category("Market")
        let book = feedBook
        let items = feedItems
        var talk = FeedTalk(loaded: true)
        talk.lines = [
            FeedTalkLine(role: .you, text: "Sentinel ne kya bola?"),
            FeedTalkLine(role: .ira, text: "Subah 09:29 par NIFTY ticks 4.2 s late the; 09:31 tak theek.", cites: [9401]),
            FeedTalkLine(role: .you, text: "Aaj kitne trades hue?"),
            FeedTalkLine(
                role: .ira,
                text: "Aaj **teen trades** band hue. Opener ne +₹1,865.50 kamaye; Sniper apne day stop par −₹4,035 neeche ruka. Kul −₹2,169.50. Breaker ki ek position khuli hai.",
                cites: [9418, 9421, 9425]),
        ]
        feed.picture(book, category: "Market", items: items, unread: [9425, 9421], arrived: [9425], expanded: [9421], talk: talk)

        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
        window.titlebarAppearsTransparent = true
        window.toolbarStyle = .unified
        window.contentView = NSHostingView(rootView: NavigationSplitView {
            Sidebar(conversation: scene.conversation, drop: drop, feed: feed, state: state)
                .navigationSplitViewColumnWidth(min: 190, ideal: 220, max: 300)
                .scrollContentBackground(.hidden)
                .background(Presence.bg)
        } detail: {
            FeedPane(feed: feed, name: "Market", assistant: "Ira")
                .overlay(alignment: .top) { Rectangle().fill(Presence.line).frame(height: 1) }
        }
        .toolbarBackground(.hidden, for: .windowToolbar)
        .tint(Presence.green)
        .frame(minWidth: 760, minHeight: 520))
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        window.orderFrontRegardless()
        for dark in [false, true] {
            window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            window.backgroundColor = NSColor(Presence.bg)
            settle(1)
            saveWindow(window, to: folder, "feed-market-\(dark ? "dark" : "light").png")
        }
        // A section, with the high item answered.
        var answered = items
        if let at = answered.firstIndex(where: { $0.id == 9421 }) { answered[at].acked = true }
        feed.picture(book, category: "Market", section: "Risk", items: answered.filter { $0.section == "Risk" }, unread: [], arrived: [], expanded: [], talk: FeedTalk(loaded: true))
        window.appearance = NSAppearance(named: .aqua)
        settle(1)
        saveWindow(window, to: folder, "feed-market-risk-light.png")
        // An empty category.
        state.selection = .category("GitHub")
        feed.picture(book, category: "GitHub", items: [], unread: [], arrived: [], expanded: [], talk: FeedTalk(loaded: true))
        window.contentView = NSHostingView(rootView: NavigationSplitView {
            Sidebar(conversation: scene.conversation, drop: drop, feed: feed, state: state)
                .navigationSplitViewColumnWidth(min: 190, ideal: 220, max: 300)
                .scrollContentBackground(.hidden)
                .background(Presence.bg)
        } detail: {
            FeedPane(feed: feed, name: "GitHub", assistant: "Ira")
        }
        .toolbarBackground(.hidden, for: .windowToolbar)
        .frame(minWidth: 760, minHeight: 520))
        window.appearance = NSAppearance(named: .darkAqua)
        settle(1)
        saveWindow(window, to: folder, "feed-github-empty-dark.png")
        window.orderOut(nil)

        // The island: a high Market item waits for Theek hai; then the counts under the words.
        sample(scene, answer: answers[.sukoon]!)
        scene.conversation.entries = []
        scene.conversation.mode = .idle
        scene.deck.feed = book.categories
        scene.deck.urgent = DeviceEvent(
            event: "feed_alert", title: "Strategy stopped · Sniper · BANKNIFTY", text: "Reason: Stop loss hit: P&L −4,035 ≤ −4,000",
            at: items[1].at, urgent: true, feedID: 9421, category: "Market", section: "Risk")
        scene.stage.show(.sukoon)
        settle()
        save(islandImage(scene), to: folder, "feed-island-high.png")
        scene.deck.urgent = DeviceEvent(
            event: "feed_alert", title: "ira · main · CI failed", text: "clients / windows · 2 tests failed",
            at: items[1].at, urgent: true, feedID: 9430, category: "GitHub", section: "CI")
        settle()
        save(islandImage(scene), to: folder, "feed-island-github-high.png")
        scene.deck.urgent = nil
        settle()
        save(islandImage(scene), to: folder, "feed-island-counts.png")

        // Kaam: the categories pane, and a feed item in the log.
        sample(scene, answer: answers[.kaam]!)
        scene.deck.feed = book.categories
        scene.deck.events = [DeviceEvent(event: "feed", title: "Market · Trades", text: "Breaker · NIFTY · 1 leg opened", at: items[0].at, category: "Market", section: "Trades")]
        scene.deck.urgent = DeviceEvent(
            event: "feed_alert", title: "ira · main · CI failed", text: "clients / windows · 2 tests failed",
            at: items[1].at, urgent: true, feedID: 9430, category: "GitHub", section: "CI")
        scene.stage.show(.kaam)
        settle()
        save(windowImage(scene), to: folder, "feed-kaam.png")
        scene.deck.events.insert(DeviceEvent(event: "feed", title: "Market · Risk", text: "Opener · NIFTY · 1 leg closed", at: items[2].at, category: "Market", section: "Trades"), at: 1)
        scene.stage.show(.market)
        settle()
        save(windowImage(scene), to: folder, "feed-market-mode.png")
        scene.deck.urgent = nil
        scene.deck.events = []
        scene.deck.feed = []
    }

    private static func saveWindow(_ window: NSWindow, to folder: URL, _ name: String) {
        guard let frame = window.contentView?.superview else { return }
        frame.layoutSubtreeIfNeeded()
        guard let bitmap = frame.bitmapImageRepForCachingDisplay(in: frame.bounds) else { return }
        frame.cacheDisplay(in: frame.bounds, to: bitmap)
        try? bitmap.representation(using: .png, properties: [:])?.write(to: folder.appendingPathComponent(name))
        print("saved \(name)")
    }

    private static let monday: Double = DateComponents(
        calendar: Calendar(identifier: .gregorian), timeZone: TimeZone(identifier: "Asia/Kolkata"),
        year: 2026, month: 11, day: 30, hour: 11, minute: 42).date!.timeIntervalSince1970

    static var feedBook: FeedBook {
        FeedBook([
            FeedCategory(
                name: "Market", count: 142, lastAt: monday, lastID: 9425, unread: 2, high: 1, conversationID: "feed-market",
                sections: [
                    FeedSection(name: "Trades", count: 38, lastAt: monday, lastID: 9425, unread: 1),
                    FeedSection(name: "Risk", count: 4, lastAt: monday - 660, lastID: 9421, unread: 1, high: 1),
                    FeedSection(name: "System", count: 31, lastAt: monday - 3660, lastID: 9409),
                    FeedSection(name: "Sentinel", count: 22, lastAt: monday - 5000, lastID: 9400),
                    FeedSection(name: "Patterns", count: 40, lastAt: monday - 4320, lastID: 9406),
                    FeedSection(name: "Indicators", count: 5, lastAt: monday - 90000, lastID: 9100),
                    FeedSection(name: "Pager", count: 2, lastAt: monday - 95000, lastID: 9090),
                ]),
            FeedCategory(
                name: "GitHub", count: 0, unread: 1, high: 1, conversationID: "feed-github",
                sections: [FeedSection(name: "CI", count: 1, lastAt: monday - 1320, lastID: 9430, unread: 1, high: 1)]),
        ])
    }

    static var feedItems: [FeedItem] {
        [
            FeedItem(
                id: 9425, category: "Market", section: "Trades", title: "Breaker · NIFTY · 1 leg opened",
                body: "BUY NIFTY 25650 CE · 1 lot × 65 = 65 @ 118.40", text: "🟢 <b>Breaker</b> · NIFTY · 1 leg opened\nBUY NIFTY 25650 CE · 1 lot × 65 = 65 @ 118.40", at: monday),
            FeedItem(
                id: 9421, category: "Market", section: "Risk", title: "Strategy stopped · Sniper · BANKNIFTY",
                body: "Reason: Stop loss hit: P&L −4,035 ≤ −4,000\n2 trades closed · ran for 1h 44m",
                text: "🔴 <b>Strategy stopped</b> · Sniper · BANKNIFTY\n\nReason: <code>Stop loss hit: P&amp;L −4,035 ≤ −4,000</code>\n2 trades closed · ran for <i>1h 44m</i>\n<a href=\"https://openfno.com/console/strategies\">Open in OpenFNO</a>",
                severity: .high, at: monday - 660),
            FeedItem(
                id: 9418, category: "Market", section: "Trades", title: "Opener · NIFTY · 1 leg closed",
                body: "BUY NIFTY 25700 PE · 1 lot × 65 = 65 · 142.50 → 171.20 · +₹1,865.50", text: "Opener · NIFTY · 1 leg closed\nBUY NIFTY 25700 PE · 1 lot × 65 = 65 · 142.50 → 171.20 · +₹1,865.50", at: monday - 1440),
            FeedItem(
                id: 9409, category: "Market", section: "System", title: "Dhan signed in by itself",
                body: "Signed in with the PIN and a TOTP code; token valid until 23:59 IST.", text: "Dhan signed in by itself\nSigned in with the PIN and a TOTP code; token valid until 23:59 IST.", at: monday - 3660),
            FeedItem(
                id: 9406, category: "Market", section: "Patterns", title: "BANKNIFTY 15m doji at 10:30 IST · neutral",
                body: "open 63,010, close 63,014, range 96", text: "BANKNIFTY 15m doji at 10:30 IST · neutral\nopen 63,010, close 63,014, range 96", at: monday - 4320),
            FeedItem(
                id: 9401, category: "Market", section: "Sentinel", title: "Feed lag 4.2 s on NIFTY ticks",
                body: "Above the 3 s line for 2 minutes; back under it at 09:31.", text: "⚠️ Feed lag 4.2 s on NIFTY ticks\nAbove the 3 s line for 2 minutes; back under it at 09:31.", severity: .warn, at: monday - 7860),
            FeedItem(
                id: 9100, category: "Market", section: "Indicators", title: "Morning plan 26/26 live",
                body: "Every account's runs are up for Monday.", text: "Morning plan 26/26 live\nEvery account's runs are up for Monday.", at: monday - 90000),
        ]
    }
}
