import AppKit
import Foundation
import IraKit

/// One line of a category's own conversation: a question asked from inside it, or Ira's
/// answer with the items it was given (`cites`).
struct FeedTalkLine: Identifiable, Equatable {
    enum Role { case you, ira, note }
    let id = UUID()
    let role: Role
    var text: String
    var cites: [Int] = []
}

/// A category's conversation, as this window has it.
struct FeedTalk: Equatable {
    var lines: [FeedTalkLine] = []
    var busy = false
    var loaded = false
}

/// Your feed in this app (docs/api.md, "Your feed"): the categories and their counts, the
/// items of the one on screen, live arrivals from the device connection, the read marks kept
/// on the server, "Theek hai" to a high item, and asking Ira from inside a category.
///
/// Only the feed's owner has a feed: while `/v1/me/feed/categories` answers 404 (or before
/// it has answered), `available` is false and nothing of it shows anywhere.
@MainActor
final class FeedModel: ObservableObject {
    @Published private(set) var available = false
    @Published private(set) var book = FeedBook()
    /// The category on screen in the window, and its section (nil: All).
    @Published private(set) var category: String?
    @Published private(set) var section: String?
    /// Its items, newest first.
    @Published private(set) var items: [FeedItem] = []
    @Published private(set) var hasMore = false
    @Published private(set) var loading = false
    @Published var problem: String?
    /// Unread when the category was opened (the newest of each section the counts named).
    @Published private(set) var unreadIDs: Set<Int> = []
    /// Arrived live while it was open: shown as "now" for a while.
    @Published private(set) var arrivedIDs: [Int: Date] = [:]
    @Published var expanded: Set<Int> = []
    /// An item to bring into view (a cite was clicked).
    @Published var focus: Int?
    @Published private(set) var talks: [String: FeedTalk] = [:]
    @Published private(set) var answering: Set<Int> = []

    /// The window shows `category` now (open, on screen, not minimised): reads count.
    var onScreen: (String) -> Bool = { _ in false }
    /// A new item, for the modes: how loudly it arrives is theirs to show.
    var onArrival: ((FeedArrival) -> Void)?
    /// A high item was answered, here or on another client.
    var onAnswered: ((Int) -> Void)?
    /// The categories were read: an unanswered high item may be waiting.
    var onCategories: (([FeedCategory]) -> Void)?

    /// The server's HTTP API with this Mac's key; nil until paired.
    var client: () -> AskClient? = { nil }
    private var loadTask: Task<Void, Never>?
    private var refreshing: Task<Void, Never>?
    private static let page = 50

    var categories: [FeedCategory] { book.categories }

    var current: FeedCategory? { category.flatMap(book.category) }

    func talk(_ name: String) -> FeedTalk { talks[name] ?? FeedTalk() }

    // MARK: Reading the server

    /// Read the categories: whether there is a feed for this person at all, and its counts.
    func refresh() async {
        if let refreshing {
            await refreshing.value
            return
        }
        let task = Task { await read() }
        refreshing = task
        await task.value
        refreshing = nil
    }

    private func read() async {
        guard let client = client() else {
            hide()
            return
        }
        do {
            let categories = try await client.feedCategories()
            book = FeedBook(categories)
            available = true
            onCategories?(categories)
        } catch let failure as AskClient.Failure where failure.status == 404 || failure.status == 401 || failure.status == 403 {
            // No feed for this person (or this key may not ask): nothing of it shows.
            hide()
        } catch {
            // Offline: what is here stays until the connection is back.
        }
    }

    private func hide() {
        if available { IraLog.shared.info("no feed for this account: hidden") }
        available = false
        book = FeedBook()
        items = []
        category = nil
        section = nil
    }

    /// The connection is back: read the counts again, and what arrived meanwhile.
    func reconnected() async {
        await refresh()
        if let category, available { load(category: category, section: section, keepMarks: true) }
    }

    // MARK: Opening

    /// Show a category (and a section of it): its items are read, and it is marked read on
    /// the server when the window shows it.
    func open(_ name: String, section: String? = nil) {
        guard available, book.category(name) != nil else { return }
        let sameCategory = name == category
        category = name
        self.section = section
        if !sameCategory {
            arrivedIDs = [:]
            expanded = []
            focus = nil
        }
        load(category: name, section: section, keepMarks: false)
        if !talk(name).loaded { Task { await loadTalk(name) } }
    }

    /// The window came forward on the category: what is in it now is read.
    func viewed() {
        guard let category, onScreen(category) else { return }
        markRead()
    }

    func close() {
        category = nil
        section = nil
        items = []
        loadTask?.cancel()
    }

    private func load(category name: String, section: String?, keepMarks: Bool) {
        loadTask?.cancel()
        // The unread dots come from the counts before this look marks them read.
        let before = book.category(name)
        loading = true
        problem = nil
        loadTask = Task { [weak self] in
            guard let self, let client = self.client() else { return }
            do {
                let page = try await client.feed(category: name, section: section, limit: FeedModel.page)
                guard !Task.isCancelled, self.category == name, self.section == section else { return }
                self.items = page.items
                self.hasMore = page.hasMore
                if !keepMarks, let before {
                    self.unreadIDs = FeedBook.unreadIDs(page.items, in: before)
                }
                self.loading = false
                if self.onScreen(name) { self.markRead() }
            } catch let failure as AskClient.Failure where failure.status == 404 {
                self.loading = false
                self.hide()
            } catch {
                guard !Task.isCancelled else { return }
                self.loading = false
                self.problem = "The feed did not load: \(error.localizedDescription)"
            }
        }
    }

    /// The next page, older than the last item shown.
    func loadOlder() async {
        guard let name = category, hasMore, !loading, let last = items.last, let client = client() else { return }
        let section = self.section
        loading = true
        defer { loading = false }
        do {
            let page = try await client.feed(category: name, section: section, before: last, limit: FeedModel.page)
            guard category == name, self.section == section else { return }
            let known = Set(items.map(\.id))
            items += page.items.filter { !known.contains($0.id) }
            hasMore = page.hasMore
        } catch {
            problem = "Older items did not load: \(error.localizedDescription)"
        }
    }

    /// Read the category on screen (or its section) up to its newest item.
    private func markRead() {
        guard let name = category, let mark = book.markRead(category: name, section: section) else { return }
        guard let client = client() else { return }
        Task {
            do {
                if let counts = try await client.markFeedRead(mark) { apply(counts) }
            } catch {
                IraLog.shared.info("the feed's read mark was not saved: \(error.localizedDescription)")
                await refresh()
            }
        }
    }

    // MARK: Live, from the device connection

    func handle(_ frame: FeedFrame) {
        guard available else {
            // A frame reaches only the feed's owner: the feed exists after all.
            Task { await refresh() }
            return
        }
        switch frame {
        case .arrived(let arrival): arrived(arrival)
        case .read(let counts): apply(counts)
        case .answered(let id, let counts):
            markAnswered(id)
            if let counts { apply(counts) }
        }
    }

    private func arrived(_ arrival: FeedArrival) {
        let item = arrival.item
        if !book.arrived(arrival) {
            Task { await refresh() }  // a new name: the server's order
        }
        if item.category == category, section == nil || section == item.section, !items.contains(where: { $0.id == item.id }) {
            let at = items.firstIndex { $0.at < item.at || ($0.at == item.at && $0.id < item.id) } ?? items.count
            items.insert(item, at: at)
            arrivedIDs[item.id] = Date()
            if onScreen(item.category) {
                markRead()
            } else {
                unreadIDs.insert(item.id)
            }
        }
        onArrival?(arrival)
    }

    private func apply(_ counts: FeedCounts) {
        if !book.apply(counts) { Task { await refresh() } }
    }

    private func markAnswered(_ id: Int) {
        if let index = items.firstIndex(where: { $0.id == id }) { items[index].acked = true }
        onAnswered?(id)
    }

    // MARK: Theek hai

    /// Answer a high item: it stops waiting here and on every client.
    func answer(_ id: Int) async {
        guard !answering.contains(id), let client = client() else { return }
        answering.insert(id)
        defer { answering.remove(id) }
        do {
            let counts = try await client.ackFeed(id)
            if let item = items.first(where: { $0.id == id }), counts == nil { book.answered(item) }
            markAnswered(id)
            if let counts { apply(counts) }
        } catch let failure as AskClient.Failure where failure.status == 404 {
            markAnswered(id)  // gone (kept 30 days): nothing left to answer
        } catch {
            problem = "“Theek hai” did not reach your Ira: \(error.localizedDescription)"
        }
    }

    // MARK: Asking from inside a category

    /// The category's conversation so far (`GET /v1/conversations/feed-market`; 404 until the
    /// first question).
    private func loadTalk(_ name: String) async {
        guard let id = book.category(name)?.conversationID, let client = client() else { return }
        var talk = self.talk(name)
        do {
            let lines = try await client.conversation(id)
            guard !self.talk(name).busy else { return }
            talk.lines = lines.suffix(12).map { line in
                switch line.kind {
                case .person: return FeedTalkLine(role: .you, text: line.text)
                case .ira: return FeedTalkLine(role: .ira, text: line.text)
                case .note: return FeedTalkLine(role: .note, text: line.text)
                }
            }
        } catch {
            // 404: nobody asked here yet.
        }
        talk.loaded = true
        talks[name] = talk
    }

    /// Ask Ira from inside the category on screen: the answer stays in its conversation.
    func ask(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let name = category, !text.isEmpty, !talk(name).busy, let client = client() else { return }
        let section = self.section
        var talk = self.talk(name)
        talk.lines.append(FeedTalkLine(role: .you, text: text))
        talk.lines.append(FeedTalkLine(role: .ira, text: ""))
        talk.busy = true
        talks[name] = talk
        Task {
            var answer = ""
            var cites: [Int] = []
            var failure: String?
            do {
                for try await event in client.askStream(text, conversationID: nil, category: name, section: section) {
                    switch event["type"]?.stringValue {
                    case "delta":
                        answer += event["text"]?.stringValue ?? ""
                        setAnswer(name, answer, cites: [])
                    case "error":
                        failure = event["message"]?.stringValue
                    case "done":
                        if let full = event["text"]?.stringValue, !full.isEmpty { answer = full }
                        cites = (event["cites"]?.arrayValue ?? []).compactMap(\.intValue)
                    default:
                        break
                    }
                }
            } catch {
                failure = error.localizedDescription
            }
            if answer.isEmpty { answer = failure.map { "Ira could not answer: \($0)" } ?? "Ira had nothing to say." }
            setAnswer(name, answer, cites: cites)
            talks[name]?.busy = false
        }
    }

    private func setAnswer(_ name: String, _ text: String, cites: [Int]) {
        guard var talk = talks[name], let last = talk.lines.indices.last, talk.lines[last].role == .ira else { return }
        talk.lines[last].text = text
        talk.lines[last].cites = cites
        talks[name] = talk
    }

    /// Bring a cited item into view: switch to All if it is not in the section shown, and read
    /// older pages (a few) until it is there.
    func show(_ id: Int) async {
        guard let name = category else { return }
        if !items.contains(where: { $0.id == id }) && section != nil {
            open(name, section: nil)
            await loadTask?.value
        }
        var pages = 0
        while !items.contains(where: { $0.id == id }), hasMore, pages < 4 {
            await loadOlder()
            pages += 1
        }
        guard items.contains(where: { $0.id == id }) else {
            problem = "That item is older than what is loaded here."
            return
        }
        expanded.insert(id)
        focus = id
    }

    /// The cited item, if this window has it: for its chip's label.
    func item(_ id: Int) -> FeedItem? { items.first { $0.id == id } }

    /// Sample lines for the snapshots (ModeSnapshot), never the app: a category as if read.
    func picture(_ book: FeedBook, category: String, section: String? = nil, items: [FeedItem], unread: Set<Int>, arrived: Set<Int>, expanded: Set<Int>, talk: FeedTalk) {
        available = true
        self.book = book
        self.category = category
        self.section = section
        self.items = items
        unreadIDs = unread
        arrivedIDs = Dictionary(uniqueKeysWithValues: arrived.map { ($0, Date()) })
        self.expanded = expanded
        talks[category] = talk
        hasMore = false
        loading = false
    }
}
