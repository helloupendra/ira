import Foundation
import Testing
@testable import IraKit

@Suite("Feed frames and items")
struct FeedFrameTests {
    static let item = #"{"id":412,"category":"Market","section":"Risk","title":"Strategy stopped · Sniper · BANKNIFTY","body":"Reason: Stop loss hit","text":"🔴 <b>Strategy stopped</b> · Sniper · BANKNIFTY\nReason: Stop loss hit","severity":"high","acked":false,"at":1764481260.5,"received_at":1764481261.0}"#
    static let counts = #""category":"Market","unread":3,"high":1,"urgent":{"id":412,"at":1764481260.5,"section":"Risk","title":"Strategy stopped · Sniper · BANKNIFTY"},"sections":{"Trades":{"unread":2,"high":0},"Risk":{"unread":1,"high":1}}"#

    @Test func aNewItemWithHowToArriveAndTheCounts() throws {
        let frame = try DeviceProtocol.decode(#"{"type":"feed","item":"# + FeedFrameTests.item + #","deliver":"now","unread":{"# + FeedFrameTests.counts + "}}")
        guard case .feed(let arrival) = frame else {
            Issue.record("not a feed frame: \(frame)")
            return
        }
        #expect(arrival.deliver == .now)
        #expect(arrival.item == FeedItem(
            id: 412, category: "Market", section: "Risk", title: "Strategy stopped · Sniper · BANKNIFTY", body: "Reason: Stop loss hit",
            text: "🔴 <b>Strategy stopped</b> · Sniper · BANKNIFTY\nReason: Stop loss hit", severity: .high, acked: false, at: 1764481260.5))
        #expect(arrival.item.waiting)
        let counts = try #require(arrival.unread)
        #expect(counts.category == "Market" && counts.unread == 3 && counts.high == 1)
        #expect(counts.urgent == FeedUrgent(id: 412, at: 1764481260.5, section: "Risk", title: "Strategy stopped · Sniper · BANKNIFTY"))
        #expect(counts.sections["Trades"] == FeedCounts.Entry(unread: 2, high: 0))
        #expect(counts.sections["Risk"] == FeedCounts.Entry(unread: 1, high: 1))
    }

    @Test func eachDeliveryWordAndAnUnknownOneIsQuiet() throws {
        for word in ["now", "batch", "quiet"] {
            let frame = try DeviceProtocol.decode(#"{"type":"feed","deliver":""# + word + #"","item":"# + FeedFrameTests.item + "}")
            guard case .feed(let arrival) = frame else { throw BadTest() }
            #expect(arrival.deliver.rawValue == word)
            #expect(arrival.unread == nil)
        }
        guard case .feed(let odd) = try DeviceProtocol.decode(#"{"type":"feed","deliver":"shout","item":"# + FeedFrameTests.item + "}") else {
            throw BadTest()
        }
        #expect(odd.deliver == .quiet)
    }

    @Test func aFeedFrameWithoutAnItemItCanReadIsIgnoredNotRefused() throws {
        #expect(try DeviceProtocol.decode(#"{"type":"feed","deliver":"now"}"#) == .other("feed"))
        #expect(try DeviceProtocol.decode(#"{"type":"feed","item":{"id":"x"}}"#) == .other("feed"))
        #expect(try DeviceProtocol.decode(#"{"type":"feed_read"}"#) == .other("feed_read"))
        #expect(try DeviceProtocol.decode(#"{"type":"feed_ack","category":"Market"}"#) == .other("feed_ack"))
    }

    @Test func aReadAndAnAnswerOnAnotherClient() throws {
        let read = try DeviceProtocol.decode(#"{"type":"feed_read","# + FeedFrameTests.counts + "}")
        guard case .feedRead(let counts) = read else { throw BadTest() }
        #expect(counts.unread == 3 && counts.sections.count == 2)
        let ack = try DeviceProtocol.decode(#"{"type":"feed_ack","id":412,"category":"GitHub","unread":0,"high":0,"urgent":null,"sections":{}}"#)
        #expect(ack == .feedAck(id: 412, counts: FeedCounts(category: "GitHub", unread: 0, high: 0)))
    }

    @Test func anOlderServerWithoutATitleGetsTheFirstLineWithWords() throws {
        let json = try #require(JSONValue.parse(#"{"id":7,"category":"Market","section":"System","text":"🟢\n<b>Dhan</b> signed in by itself\nToken valid until 23:59 IST","severity":"loud","at":1}"#))
        let item = try #require(FeedItem(json))
        #expect(item.title == "Dhan signed in by itself")
        #expect(item.body == "Token valid until 23:59 IST")
        #expect(item.severity == .info)
        #expect(!item.acked && !item.waiting)
    }

    @Test func theCategoriesInTheServersOrder() throws {
        let json = try #require(JSONValue.parse(#"""
            [{"name":"Market","count":120,"last_at":1764481260,"last_id":412,"unread":3,"high":1,
              "urgent":{"id":412,"at":1764481260,"section":"Risk","title":"Strategy stopped"},"conversation_id":"feed-market",
              "sections":[{"name":"Trades","count":40,"last_at":1764481200,"last_id":410,"unread":2,"high":0},
                          {"name":"Risk","count":3,"last_at":1764481260,"last_id":412,"unread":1,"high":1}]},
             {"name":"GitHub","count":0,"last_at":0,"last_id":0,"unread":0,"high":0,"urgent":null,"conversation_id":"feed-github","sections":[]}]
            """#))
        let categories = FeedCategory.list(json)
        #expect(categories.map(\.name) == ["Market", "GitHub"])
        #expect(categories[0].conversationID == "feed-market")
        #expect(categories[0].urgent?.id == 412)
        #expect(categories[0].sections.map(\.name) == ["Trades", "Risk"])
        #expect(categories[0].section("Trades")?.unread == 2)
        #expect(categories[1].urgent == nil && categories[1].sections.isEmpty)
    }

    @Test func theDeviceClientPassesThemOn() async throws {
        let channel = FakeChannel()
        let frames = EventLog<FeedFrame>()
        let client = DeviceClient(
            url: DeviceClientTests.url, token: { "irad_test" }, tools: ScriptedTools(), label: "Studio Mac",
            connector: FakeConnector(channel: channel), log: IraLog(directory: nil))
        client.onFeed = { frames.add($0) }
        let run = Task { await client.runOnce(token: "irad_test") }
        #expect(await channel.waitFor { $0.count == 1 })
        channel.push(["type": "welcome", "deviceId": 3, "skills": []])
        channel.push(try #require(JSONValue.parse(#"{"type":"feed","deliver":"batch","item":"# + FeedFrameTests.item + "}")))
        channel.push(["type": "feed_read", "category": "Market", "unread": 0, "high": 1, "urgent": nil, "sections": [:]])
        channel.push(["type": "feed_ack", "id": 412, "category": "Market", "unread": 0, "high": 0, "urgent": nil, "sections": [:]])
        #expect(await frames.waitFor { $0.count == 3 })
        let seen = frames.all
        if case .arrived(let arrival) = seen.first { #expect(arrival.item.id == 412 && arrival.deliver == .batch) } else { Issue.record("no arrival") }
        #expect(seen.dropFirst().first == .read(FeedCounts(category: "Market", unread: 0, high: 1)))
        #expect(seen.last == .answered(id: 412, counts: FeedCounts(category: "Market", unread: 0, high: 0)))
        channel.close(code: 1000)
        _ = await run.value
    }

    @Test func theQueryEscapesWhatNamesMayHold() {
        #expect(AskClient.query([("section", "P&L + Risk = 1/2"), ("limit", "50")]) == "section=P%26L%20%2B%20Risk%20%3D%201%2F2&limit=50")
        let before = FeedItem(id: 9, category: "Market", section: "Trades", title: "t", at: 1764481260.25)
        let pairs = AskClient.feedQuery(category: "Market", section: nil, before: before, limit: 50)
        #expect(pairs.map(\.0) == ["limit", "category", "before", "before_id"])
        #expect(pairs[2].1 == "1764481260.25" && pairs[3].1 == "9")
    }
}

@Suite("Feed read marks")
struct FeedBookTests {
    static func book() -> FeedBook {
        FeedBook([
            FeedCategory(
                name: "Market", count: 10, lastAt: 500, lastID: 50, unread: 3, high: 1, conversationID: "feed-market",
                sections: [
                    FeedSection(name: "Trades", count: 6, lastAt: 480, lastID: 48, unread: 2),
                    FeedSection(name: "Risk", count: 2, lastAt: 500, lastID: 50, unread: 1, high: 1),
                    FeedSection(name: "System", count: 2, lastAt: 300, lastID: 30),
                ]),
            FeedCategory(name: "GitHub", conversationID: "feed-github"),
        ])
    }

    @Test func openingACategoryReadsItAllUpToItsNewest() throws {
        var book = FeedBookTests.book()
        let first = book.markRead(category: "Market", section: nil)
        let mark = try #require(first)
        #expect(mark == FeedReadMark(category: "Market", section: nil, uptoID: 50))
        #expect(mark.json == ["category": "Market", "upto_id": 50])
        #expect(book.category("Market")?.unread == 0)
        #expect(book.category("Market")?.sections.allSatisfy { $0.unread == 0 } == true)
        // Reading never answers a high item.
        #expect(book.category("Market")?.high == 1)
        // Nothing left to read: nothing to send.
        let again = book.markRead(category: "Market", section: nil)
        #expect(again == nil)
    }

    @Test func openingASectionReadsOnlyThatSection() throws {
        var book = FeedBookTests.book()
        let first = book.markRead(category: "Market", section: "Trades")
        let mark = try #require(first)
        #expect(mark == FeedReadMark(category: "Market", section: "Trades", uptoID: 48))
        #expect(mark.json == ["category": "Market", "section": "Trades", "upto_id": 48])
        #expect(book.category("Market")?.section("Trades")?.unread == 0)
        #expect(book.category("Market")?.section("Risk")?.unread == 1)
        #expect(book.category("Market")?.unread == 1)
        let system = book.markRead(category: "Market", section: "System")
        let github = book.markRead(category: "GitHub", section: nil)
        let nowhere = book.markRead(category: "Nowhere", section: nil)
        #expect(system == nil && github == nil && nowhere == nil)
    }

    @Test func aReadOnAnotherDeviceSetsTheCounts() {
        var book = FeedBookTests.book()
        let known = book.apply(FeedCounts(category: "Market", unread: 0, high: 1, sections: [
            "Trades": .init(unread: 0, high: 0), "Risk": .init(unread: 0, high: 1),
        ]))
        #expect(known)
        #expect(book.category("Market")?.unread == 0)
        #expect(book.category("Market")?.section("Risk")?.high == 1)
        #expect(book.unread == 0 && book.high == 1)
        // A section it never heard of: read the categories again.
        let newSection = book.apply(FeedCounts(category: "Market", unread: 1, high: 0, sections: ["Levels": .init(unread: 1, high: 0)]))
        let newCategory = book.apply(FeedCounts(category: "Weather", unread: 1, high: 0))
        #expect(!newSection && !newCategory)
    }

    @Test func aNewItemIsCountedAndTheServersCountsWin() {
        var book = FeedBookTests.book()
        let item = FeedItem(id: 51, category: "Market", section: "Trades", title: "Breaker · NIFTY · 1 leg opened", at: 510)
        let known = book.arrived(FeedArrival(item: item, deliver: .now, unread: FeedCounts(category: "Market", unread: 4, high: 1, sections: [
            "Trades": .init(unread: 3, high: 0), "Risk": .init(unread: 1, high: 1), "System": .init(unread: 0, high: 0),
        ])))
        #expect(known)
        let market = book.category("Market")
        #expect(market?.count == 11 && market?.lastID == 51 && market?.lastAt == 510)
        #expect(market?.section("Trades")?.count == 7 && market?.section("Trades")?.lastID == 51)
        #expect(market?.unread == 4 && market?.section("Trades")?.unread == 3)
        // Opened now: the mark reaches the new item.
        var after = book
        let mark = after.markRead(category: "Market", section: "Trades")
        #expect(mark?.uptoID == 51)
    }

    @Test func aNewItemWithoutCountsIsUnreadAndAHighOneWaits() {
        var book = FeedBookTests.book()
        book.arrived(FeedArrival(item: FeedItem(id: 60, category: "GitHub", section: "CI", title: "ira · main · CI failed", severity: .high, at: 600), deliver: .now))
        let github = book.category("GitHub")
        #expect(github?.sections.map(\.name) == ["CI"])
        #expect(github?.unread == 1 && github?.high == 1 && github?.section("CI")?.high == 1)
    }

    @Test func aNewCategoryOrSectionAsksForTheServersOrder() {
        var book = FeedBookTests.book()
        let levels = book.arrived(FeedArrival(item: FeedItem(id: 70, category: "Market", section: "Levels", title: "x", at: 700), deliver: .quiet))
        #expect(!levels)
        #expect(book.category("Market")?.sections.last?.name == "Levels")
        let home = book.arrived(FeedArrival(item: FeedItem(id: 71, category: "Home", section: "Door", title: "y", at: 701), deliver: .quiet))
        #expect(!home)
        #expect(book.categories.map(\.name) == ["Market", "GitHub", "Home"])
    }

    @Test func answeringAHighItemStopsItCounting() {
        var book = FeedBookTests.book()
        book.answered(FeedItem(id: 50, category: "Market", section: "Risk", title: "stop", severity: .high, at: 500))
        #expect(book.category("Market")?.high == 0 && book.category("Market")?.section("Risk")?.high == 0)
        // Its unread count is a different thing.
        #expect(book.category("Market")?.section("Risk")?.unread == 1)
    }

    @Test func theUnreadItemsAreTheNewestOfEachSection() throws {
        let market = try #require(FeedBookTests.book().category("Market"))
        let items = [
            FeedItem(id: 50, category: "Market", section: "Risk", title: "a", at: 500),
            FeedItem(id: 48, category: "Market", section: "Trades", title: "b", at: 480),
            FeedItem(id: 47, category: "Market", section: "Trades", title: "c", at: 470),
            FeedItem(id: 46, category: "Market", section: "Trades", title: "d", at: 460),
            FeedItem(id: 45, category: "Market", section: "Risk", title: "e", at: 450),
            FeedItem(id: 30, category: "Market", section: "System", title: "f", at: 300),
        ]
        #expect(FeedBook.unreadIDs(items, in: market) == [50, 48, 47])
        #expect(FeedBook.unreadIDs(items, in: FeedCategory(name: "Market")).isEmpty)
    }
}

@Suite("Telegram text: an allow-list")
struct TelegramTextTests {
    @Test func theAllowedTagsBecomeStyles() {
        let runs = TelegramText.runs("<b>BUY</b> <i>2</i> <u>lots</u> <s>old</s> at <code>112.5</code><pre>x</pre>")
        #expect(runs == [
            TelegramRun("BUY", .bold), TelegramRun(" "), TelegramRun("2", .italic), TelegramRun(" "), TelegramRun("lots", .underline),
            TelegramRun(" "), TelegramRun("old", .strike), TelegramRun(" at "), TelegramRun("112.5", .code), TelegramRun("x", .pre),
        ])
        // Telegram's other names for them, and nesting.
        #expect(TelegramText.runs("<strong><em>a</em></strong><del>b</del><ins>c</ins>") == [
            TelegramRun("a", [.bold, .italic]), TelegramRun("b", .strike), TelegramRun("c", .underline),
        ])
    }

    @Test func anyOtherTagIsDroppedAndItsWordsKept() {
        #expect(TelegramText.plain(#"<script>alert(1)</script><img src=x onerror="alert(2)"><iframe src="https://x">hi</iframe>"#) == "alert(1)hi")
        #expect(TelegramText.runs(#"<b onclick="steal()" style="color:red">bold</b>"#) == [TelegramRun("bold", .bold)])
        #expect(TelegramText.runs("<div><p>para</p></div>") == [TelegramRun("para")])
    }

    @Test func aLinkGoesOnlyToHttpHttpsOrMailto() {
        #expect(TelegramText.runs(#"<a href="https://github.com/helloupendra/ira/pull/9">PR #9</a>"#)
            == [TelegramRun("PR #9", link: URL(string: "https://github.com/helloupendra/ira/pull/9"))])
        #expect(TelegramText.runs("<a href='http://example.com/a?b=1&amp;c=2'>x</a>").first?.link == URL(string: "http://example.com/a?b=1&c=2"))
        #expect(TelegramText.runs("<a href=mailto:me@example.com>mail</a>").first?.link == URL(string: "mailto:me@example.com"))
        for bad in ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html;base64,PGI+eDwvYj4=", "file:///etc/passwd", "/relative", "http:/nohost", "vbscript:x", "java&#115;cript:alert(1)"] {
            let runs = TelegramText.runs(#"<a href=""# + bad + #"">click</a>"#)
            #expect(runs.allSatisfy { $0.link == nil }, "\(bad) must not be a link")
            #expect(TelegramText.plain(#"<a href=""# + bad + #"">click</a>"#) == "click")
        }
        #expect(TelegramText.runs("<a>bare</a>") == [TelegramRun("bare")])
        // A tag inside an address ends nothing: the "<a" is words, and nothing links.
        #expect(TelegramText.runs(#"<a href="data:text/html,<b>x</b>">y</a>"#).allSatisfy { $0.link == nil })
    }

    @Test func entitiesBreaksAndALoneLessThan() {
        #expect(TelegramText.plain("P&amp;L &lt;= &#8722;4,000 &#x20B9; &bogus; &amp") == "P&L <= −4,000 ₹ &bogus; &amp")
        #expect(TelegramText.plain("a<br>b<br/>c<BR />d") == "a\nb\nc\nd")
        #expect(TelegramText.plain("P&L < -4000 and 3 <5") == "P&L < -4000 and 3 <5")
        // An entity never makes a tag.
        #expect(TelegramText.runs("&lt;b&gt;not bold&lt;/b&gt;") == [TelegramRun("<b>not bold</b>")])
    }

    @Test func aClosingTagClosesWhatIsOpenInsideIt() {
        #expect(TelegramText.runs("<b>a<i>b</b>c") == [TelegramRun("a", .bold), TelegramRun("b", [.bold, .italic]), TelegramRun("c")])
        #expect(TelegramText.runs("</b>stray") == [TelegramRun("stray")])
        let deep = String(repeating: "<b>", count: 40) + "x"
        #expect(TelegramText.plain(deep) == "x")
    }

    @Test func theBodyIsWhatComesAfterTheTitleLine() {
        let runs = TelegramText.runs("🔴 <b>Strategy stopped</b> · Sniper\n\nReason: <code>P&amp;L −4,035</code>\n2 trades closed\n")
        #expect(TelegramText.afterTitle(runs) == [TelegramRun("Reason: "), TelegramRun("P&L −4,035", .code), TelegramRun("\n2 trades closed")])
        // An emoji line first does not count as the title.
        #expect(TelegramText.plain(runs: TelegramText.afterTitle(TelegramText.runs("🟢\nDhan signed in\nvalid till 23:59"))) == "valid till 23:59")
        #expect(TelegramText.afterTitle(TelegramText.runs("<b>Only a title</b>")).isEmpty)
    }
}

struct BadTest: Error {}

extension TelegramText {
    static func plain(runs: [TelegramRun]) -> String { runs.map(\.text).joined() }
}
