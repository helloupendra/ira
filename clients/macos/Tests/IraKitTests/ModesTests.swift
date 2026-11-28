import Foundation
import Testing
@testable import IraKit

@Suite("Mode frames")
struct ModeFrameTests {
    @Test func aModeFrame() throws {
        let frame = try DeviceProtocol.decode(#"{"type":"mode","mode":"kaam","source":"voice","since":1764380000.0,"until":null}"#)
        #expect(frame == .mode(ModeState(mode: .kaam, source: "voice", since: 1764380000, until: nil)))
    }

    @Test func aModeThisVersionDoesNotKnowIsIgnoredNotRefused() throws {
        #expect(try DeviceProtocol.decode(#"{"type":"mode","mode":"party"}"#) == .other("mode"))
        #expect(try DeviceProtocol.decode(#"{"type":"mode"}"#) == .other("mode"))
    }

    @Test func aSuggestionWithAndWithoutRozKhudKaro() throws {
        let offer = try DeviceProtocol.decode(
            #"{"type":"mode_suggestion","mode":"market","text":"Market khulne wala hai. Market mode on karun?","daily":true}"#)
        #expect(offer == .modeSuggestion(ModeSuggestion(mode: .market, text: "Market khulne wala hai. Market mode on karun?", daily: true)))
        let back = try DeviceProtocol.decode(
            #"{"type":"mode_suggestion","mode":"kaam","text":"Aaj ki trading poori. Wapas Kaam mode mein chalein?","daily":false}"#)
        #expect(back == .modeSuggestion(ModeSuggestion(mode: .kaam, text: "Aaj ki trading poori. Wapas Kaam mode mein chalein?")))
        // daily left out: no Roz khud karo
        let plain = try DeviceProtocol.decode(#"{"type":"mode_suggestion","mode":"sukoon","text":"Bas?"}"#)
        #expect(plain == .modeSuggestion(ModeSuggestion(mode: .sukoon, text: "Bas?", daily: false)))
        // A card needs its words and a mode it can switch to.
        #expect(try DeviceProtocol.decode(#"{"type":"mode_suggestion","mode":"market"}"#) == .other("mode_suggestion"))
        #expect(try DeviceProtocol.decode(#"{"type":"mode_suggestion","mode":"disco","text":"x"}"#) == .other("mode_suggestion"))
    }

    @Test func eventsAreNormalUnlessTheySayUrgent() throws {
        let urgent = try DeviceProtocol.decode(
            #"{"type":"event","event":"stop_hit","title":"Sniper ka stop lag gaya.","text":"Position closed","at":1764400000,"urgency":"urgent"}"#)
        #expect(urgent == .event(DeviceEvent(event: "stop_hit", title: "Sniper ka stop lag gaya.", text: "Position closed", at: 1764400000, urgent: true)))
        let normal = try DeviceProtocol.decode(#"{"type":"event","event":"task_done","title":"Task done","text":"t1"}"#)
        #expect(normal == .event(DeviceEvent(event: "task_done", title: "Task done", text: "t1")))
        let odd = try DeviceProtocol.decode(#"{"type":"event","event":"x","title":"y","text":"z","urgency":"whenever"}"#)
        #expect(odd == .event(DeviceEvent(event: "x", title: "y", text: "z")))
    }

    @Test func theDeviceClientPassesThemOn() async throws {
        let channel = FakeChannel()
        let modes = EventLog<ModeState>()
        let offers = EventLog<ModeSuggestion>()
        let events = EventLog<DeviceEvent>()
        let client = DeviceClient(
            url: DeviceClientTests.url, token: { "irad_test" }, tools: ScriptedTools(), label: "Studio Mac",
            connector: FakeConnector(channel: channel), log: IraLog(directory: nil))
        client.onMode = { modes.add($0) }
        client.onModeSuggestion = { offers.add($0) }
        client.onEvent = { events.add($0) }
        let run = Task { await client.runOnce(token: "irad_test") }
        #expect(await channel.waitFor { $0.count == 1 })
        channel.push(["type": "welcome", "deviceId": 3, "skills": []])
        channel.push(["type": "mode", "mode": "market", "source": "hand", "since": 1764380000.0, "until": nil])
        channel.push(["type": "mode_suggestion", "mode": "market", "text": "Market khulne wala hai.", "daily": true])
        channel.push(["type": "event", "event": "server_down", "title": "Server down", "text": "api", "urgency": "urgent"])
        #expect(await modes.waitFor { $0 == [ModeState(mode: .market, source: "hand", since: 1764380000)] })
        #expect(await offers.waitFor { $0 == [ModeSuggestion(mode: .market, text: "Market khulne wala hai.", daily: true)] })
        #expect(await events.waitFor { $0.first?.urgent == true })
        channel.close(code: 1000)
        _ = await run.value
    }
}

@Suite("The mode on screen")
struct ModeMachineTests {
    @Test func iraAlwaysOpensInSukoonAndSaysSo() {
        var machine = ModeMachine()
        let r1 = machine.open()
        #expect(r1 == [.show(.sukoon), .put(.sukoon)])
        #expect(machine.shown == .sukoon && machine.unsent == .sukoon)
        machine.sent(.sukoon)
        #expect(machine.unsent == nil)
    }

    @Test func byHandItPlaysAndTellsTheServer() {
        var machine = ModeMachine()
        _ = machine.open()
        machine.sent(.sukoon)
        let r2 = machine.choose(.kaam)
        #expect(r2 == [.play(from: .sukoon, to: .kaam), .put(.kaam)])
        #expect(machine.choose(.kaam) == [])  // already there
        let r3 = machine.choose(.market)
        #expect(r3 == [.play(from: .kaam, to: .market), .put(.market)])
        #expect(machine.shown == .market)
    }

    @Test func fromTheServerItOnlyPlays() {
        var machine = ModeMachine()
        _ = machine.open()
        machine.sent(.sukoon)
        let r4 = machine.follow(.market)
        #expect(r4 == [.play(from: .sukoon, to: .market)])
        #expect(machine.follow(.market) == [])  // the push after the done of the same switch
        let r5 = machine.follow(.sukoon)
        #expect(r5 == [.play(from: .market, to: .sukoon)])
    }

    @Test func whatThisMacChoseStandsUntilTheServerHasIt() {
        var machine = ModeMachine()
        _ = machine.open()
        machine.failed(status: nil)  // offline at launch
        #expect(machine.unsent == .sukoon)
        // An older word from the server (it still says Market) does not undo the opening.
        let r6 = machine.follow(.market)
        #expect(r6 == [])
        #expect(machine.shown == .sukoon)
        let r7 = machine.reconnected()
        #expect(r7 == [.put(.sukoon)])
        machine.sent(.sukoon)
        let r8 = machine.reconnected()
        #expect(r8 == [.read])
        let r9 = machine.follow(.kaam)
        #expect(r9 == [.play(from: .sukoon, to: .kaam)])
    }

    @Test func anOldServerIsLeftAloneAndTheSwitcherStillWorks() {
        var machine = ModeMachine()
        _ = machine.open()
        machine.failed(status: 404)
        #expect(!machine.serverKnowsModes && machine.unsent == nil)
        #expect(machine.choose(.market) == [.play(from: .sukoon, to: .market)])  // no PUT
        let r10 = machine.reconnected()
        #expect(r10 == [])
    }

    @Test func aSuggestionChangesNothingUntilHaan() {
        var machine = ModeMachine()
        _ = machine.open()
        machine.sent(.sukoon)
        let offer = ModeSuggestion(mode: .market, text: "Market khulne wala hai. Market mode on karun?", daily: true)
        let r11 = machine.suggest(offer)
        #expect(r11)
        #expect(machine.shown == .sukoon && machine.suggestion == offer)
        let r12 = machine.accept()
        #expect(r12 == [.play(from: .sukoon, to: .market), .put(.market)])
        #expect(machine.suggestion == nil)
    }

    @Test func rozKhudKaroAlsoMakesItDaily() {
        var machine = ModeMachine()
        _ = machine.open()
        machine.sent(.sukoon)
        machine.suggest(ModeSuggestion(mode: .market, text: "Market khulne wala hai.", daily: true))
        let r13 = machine.accept(daily: true)
        #expect(r13 == [.play(from: .sukoon, to: .market), .put(.market), .putDaily(true)])
        // A step-back offer has no Roz khud karo: daily is never set from it.
        machine.suggest(ModeSuggestion(mode: .sukoon, text: "Aaj ki trading poori.", daily: false))
        let r14 = machine.accept(daily: true)
        #expect(r14 == [.play(from: .market, to: .sukoon), .put(.sukoon)])
    }

    @Test func abhiNahiAndOffersForTheModeOnScreen() {
        var machine = ModeMachine()
        _ = machine.open()
        let here = machine.suggest(ModeSuggestion(mode: .sukoon, text: "Already here"))
        #expect(!here)
        let other = machine.suggest(ModeSuggestion(mode: .kaam, text: "Kaam?"))
        #expect(other)
        machine.dismiss()
        let none = machine.accept()
        #expect(machine.suggestion == nil && none == [])
        // Switching to the offered mode another way takes the card away too.
        machine.suggest(ModeSuggestion(mode: .kaam, text: "Kaam?"))
        machine.sent(.sukoon)
        _ = machine.follow(.kaam)
        #expect(machine.suggestion == nil)
    }

    @Test func labels() {
        #expect(IraMode.allCases.map(\.label) == ["Sukoon", "Kaam", "Market"])
        #expect(IraMode.allCases.map(\.mood) == ["normal", "work", "trading"])
    }
}

@Suite("Market prices")
struct MarketTests {
    static let feed = #"""
        {"state":"weekend","chip":"Fri close","sessionDate":"2026-11-27",
         "indices":[{"key":"NIFTY","name":"NIFTY 50","price":25607.2,"change":-277.3,"changePercent":-1.07,"live":false,"intraday":[1,2]},
                    {"key":"BANKNIFTY","name":"BANK NIFTY","price":63040.9,"change":-495.2,"changePercent":-0.78,"live":false},
                    {"key":"SENSEX","name":"SENSEX","price":null,"change":null,"changePercent":null,"live":false}],
         "gift":{"name":"GIFT Nifty","price":25650.5,"changePercent":0.12,"live":true}}
        """#

    @Test func theFeedAsItComes() throws {
        let json = try #require(JSONValue.parse(MarketTests.feed))
        let feed = try #require(MarketFeed.parse(json))
        #expect(feed.state == "weekend" && feed.chip == "Fri close" && feed.sessionDate == "2026-11-27")
        #expect(feed.indices.map(\.key) == ["NIFTY", "BANKNIFTY", "SENSEX"])
        #expect(feed.indices[0] == MarketQuote(key: "NIFTY", name: "NIFTY 50", price: 25607.2, change: -277.3, changePercent: -1.07))
        #expect(feed.indices[2].price == nil)
        #expect(feed.gift == MarketQuote(key: "GIFT", name: "GIFT Nifty", price: 25650.5, changePercent: 0.12, live: true))
        #expect(feed.indices.map(\.terminalName) == ["nifty50", "banknifty", "sensex"])
        #expect(MarketFeed.parse(["state": "open"]) == nil)  // no indices: not a feed
    }

    @Test func pollingFollowsTheSession() {
        #expect(MarketFeed(state: "open", chip: nil, indices: []).pollSeconds == 3)
        for state in ["preopen", "evening", "weekend", "holiday", ""] {
            #expect(MarketFeed(state: state, chip: nil, indices: []).pollSeconds == 60)
        }
    }

    @Test func neverTheWordClosed() {
        #expect(MarketFeed(state: "open", chip: nil, indices: []).corner == "live")
        #expect(MarketFeed(state: "weekend", chip: "Fri close", indices: []).corner == "Fri close")
        #expect(MarketFeed(state: "evening", chip: "Market closed", indices: []).corner == "Market close")
        #expect(MarketFeed(state: "preopen", chip: nil, indices: []).corner == "pre-open")
        #expect(MarketFeed(state: "holiday", chip: "  ", indices: []).corner == "holiday")
        for state in ["open", "preopen", "evening", "weekend", "holiday", "closed"] {
            #expect(!MarketFeed(state: state, chip: "CLOSED", indices: []).corner.lowercased().contains("closed"))
            #expect(!MarketFeed(state: state, chip: nil, indices: []).corner.lowercased().contains("closed"))
        }
    }

    @Test(arguments: [
        (25607.2, "25,607.20"), (63040.9, "63,040.90"), (83339.26, "83,339.26"), (123456.789, "1,23,456.79"),
        (12345678.5, "1,23,45,678.50"), (999.999, "1,000.00"), (0, "0.00"), (-1234567.5, "-12,34,567.50"), (5, "5.00"),
    ])
    func indianDigitGrouping(value: Double, text: String) {
        #expect(MarketText.price(value) == text)
    }

    @Test func signsAndMissingNumbers() {
        #expect(MarketText.percent(-1.07) == "-1.07%")
        #expect(MarketText.percent(0.42) == "+0.42%")
        #expect(MarketText.percent(-0.001) == "0.00%")
        #expect(MarketText.percent(nil) == "—")
        #expect(MarketText.price(nil) == "—")
        #expect(MarketText.price(.nan) == "—")
        #expect(MarketText.price(25607.2, decimals: 0) == "25,607")
        #expect(MarketText.change(-277.3) == "-277.30")
        #expect(MarketText.change(123456) == "+1,23,456.00")
        #expect(MarketText.direction(-1.07) == -1 && MarketText.direction(0.42) == 1 && MarketText.direction(0.001) == 0)
        #expect(MarketText.direction(nil) == 0)
    }
}

@Suite("Devices and activity")
struct PersonStateTests {
    @Test func pairedDevices() throws {
        let json = try #require(JSONValue.parse(#"""
            [{"id":3,"kind":"android","label":"Pixel Ear","user_id":1,"created_at":1,"last_seen_at":1764400000,"connected":true,"tools":[],"skills":[]},
             {"id":4,"kind":"mac","label":"","user_id":1,"created_at":1,"last_seen_at":null,"connected":false,"tools":[],"skills":[]}]
            """#))
        let devices = PairedDevice.parse(json)
        #expect(devices == [
            PairedDevice(id: 3, kind: "android", label: "Pixel Ear", connected: true, lastSeenAt: 1764400000),
            PairedDevice(id: 4, kind: "mac", label: "", connected: false),
        ])
        #expect(devices.map(\.name) == ["Pixel Ear", "Mac"])
        #expect(devices.map(\.terminalName) == ["pixel-ear", "mac"])
        #expect(devices[0].status() == "connected" && devices[1].status() == "not seen yet")
        let away = PairedDevice(id: 5, kind: "ios", label: "Phone", connected: false, lastSeenAt: 1_000_000)
        #expect(away.status(now: Date(timeIntervalSince1970: 1_000_000 + 600)) == "seen 10 min ago")
        #expect(away.status(now: Date(timeIntervalSince1970: 1_000_000 + 7200)) == "seen 2 h ago")
    }

    @Test func activityRows() throws {
        let json = try #require(JSONValue.parse(#"""
            [{"id":9,"at":1764400000,"channel":"api","tool":"files_find","device_id":4,"device":"Studio Mac","tier":0,"outcome":"ok","seconds":0.42},
             {"id":8,"at":1764399000,"channel":"web","tool":"code_task_push","tier":3,"outcome":"proposed","seconds":null},
             {"id":7,"tool":"broken"}]
            """#))
        let rows = ServerActivity.parse(json)
        #expect(rows.count == 2)
        #expect(rows[0].line == "files find · studio mac" && rows[0].note == "0.4 s")
        #expect(rows[1].line == "code task push" && rows[1].note == "waiting")
    }

    @Test func anAnswersReceipts() {
        #expect(Receipts.seconds("files find · 0.4 s") == 0.4)
        #expect(Receipts.seconds("web search · 12 s") == 12)
        #expect(Receipts.seconds("odd") == nil)
        #expect(Receipts.summary(["files find · 0.4 s", "file read · 1.5 s"]) == "2 tools · 1.9 s")
        #expect(Receipts.summary(["files find · 0.4 s"]) == "1 tool · 0.4 s")
        #expect(Receipts.summary([]) == nil)
        #expect(Receipts.line("files_find", seconds: 0.44) == "files find · 0.4 s")
    }
}

@Suite("The modes over HTTP")
struct ModeEndpointTests {
    @Test func readSwitchAndRozKhudKaro() async throws {
        let host = "modes1.example.com"
        let session = StubProtocol.session(host: host) { request, body in
            switch (request.httpMethod, request.url?.path) {
            case ("GET", "/v1/me/mode"):
                return .init(status: 200, body: Data(#"{"mode":"kaam","source":"voice","since":1764380000.0,"until":null,"market_daily":true}"#.utf8))
            case ("PUT", "/v1/me/mode"):
                let mode = body.flatMap(JSONValue.parse)?["mode"]?.stringValue ?? "?"
                return .init(status: 200, body: Data(#"{"mode":"\#(mode)","source":"hand","since":1764380100.0,"until":null}"#.utf8))
            case ("PUT", "/v1/me/mode/daily"):
                return .init(status: 200, body: Data(#"{"mode":"market","source":"hand","market_daily":true}"#.utf8))
            default:
                return .init(status: 404, body: Data(#"{"detail":"Not Found"}"#.utf8))
            }
        }
        let client = AskClient(server: "https://\(host)", session: session, token: { "irad_test" })
        #expect(try await client.mode() == ModeState(mode: .kaam, source: "voice", since: 1764380000, marketDaily: true))
        #expect(try await client.setMode(.market) == ModeState(mode: .market, source: "hand", since: 1764380100))
        try await client.setMarketDaily(true)
        let sent = StubProtocol.requests(host)
        #expect(sent[1].1.flatMap(JSONValue.parse) == ["mode": "market"])
        #expect(sent[2].1.flatMap(JSONValue.parse) == ["market": true])
        #expect(sent.allSatisfy { $0.0.value(forHTTPHeaderField: "Authorization") == "Bearer irad_test" })
    }

    @Test func anOldServerAnswers404() async {
        let host = "modes2.example.com"
        let session = StubProtocol.session(host: host) { _, _ in .init(status: 404, body: Data(#"{"detail":"Not Found"}"#.utf8)) }
        let client = AskClient(server: "https://\(host)", session: session, token: { "irad_test" })
        await #expect(throws: AskClient.Failure("Not Found", status: 404)) { try await client.mode() }
        await #expect(throws: AskClient.Failure("Not Found", status: 404)) { _ = try await client.setMode(.kaam) }
    }

    @Test func marketDevicesAndActivity() async throws {
        let host = "modes3.example.com"
        let session = StubProtocol.session(host: host) { request, _ in
            switch request.url?.path {
            case "/v1/me/market": return .init(status: 200, body: Data(MarketTests.feed.utf8))
            case "/v1/me/devices": return .init(status: 200, body: Data(#"[{"id":3,"kind":"android","label":"Pixel","connected":true}]"#.utf8))
            case "/v1/me/activity":
                #expect(request.url?.query == "limit=8")
                return .init(status: 200, body: Data(#"[{"id":1,"at":1764400000,"tool":"web_search","outcome":"ok","seconds":1.9}]"#.utf8))
            default: return .init(status: 404, body: Data())
            }
        }
        let client = AskClient(server: "https://\(host)", session: session, token: { "irad_test" })
        #expect(try await client.market().indices.count == 3)
        #expect(try await client.devices() == [PairedDevice(id: 3, kind: "android", label: "Pixel", connected: true)])
        #expect(try await client.activity(limit: 8).map(\.note) == ["1.9 s"])
    }

    @Test func noFeedAndAFeedThatIsDown() async {
        let none = StubProtocol.session(host: "modes4.example.com") { _, _ in
            .init(status: 404, body: Data(#"{"detail":"market feed not set up"}"#.utf8))
        }
        let down = StubProtocol.session(host: "modes6.example.com") { _, _ in
            .init(status: 502, body: Data(#"{"detail":"the market feed answered 500"}"#.utf8))
        }
        await #expect(throws: AskClient.Failure("market feed not set up", status: 404)) {
            _ = try await AskClient(server: "https://modes4.example.com", session: none, token: { "irad_test" }).market()
        }
        await #expect(throws: AskClient.Failure("the market feed answered 500", status: 502)) {
            _ = try await AskClient(server: "https://modes6.example.com", session: down, token: { "irad_test" }).market()
        }
    }

    @Test func aReplyThatSwitchedSaysSoBeforeItsDone() async throws {
        let host = "modes5.example.com"
        let session = StubProtocol.session(host: host) { request, _ in
            switch request.url?.path {
            case "/v1/info": return .init(status: 200, body: Data(#"{"name":"Ira","permissions":["ask"]}"#.utf8))
            case "/v1/ask/stream":
                let lines = [
                    #"{"type":"start","conversation_id":"c1"}"#,
                    #"{"type":"delta","text":"Kaam mode on."}"#,
                    #"{"type":"done","text":"Kaam mode on.","model":null,"mode":"kaam","conversation_id":"c1"}"#,
                ]
                return .init(status: 200, body: Data(lines.map { "data: \($0)\n\n" }.joined().utf8), headers: ["Content-Type": "text/event-stream"])
            default: return .init(status: 404, body: Data())
            }
        }
        let http = HTTPVoiceTransport(client: AskClient(server: "https://\(host)", session: session, token: { "irad_test" }), speakReplies: { false })
        let events = EventLog<TalkEvent>()
        try await http.start(conversationID: nil) { events.add($0) }
        http.text("Ira, kaam shuru")
        #expect(await events.waitFor { $0.contains(.done(turn: 1, text: "Kaam mode on.")) })
        let all = events.all
        let mode = try #require(all.firstIndex(of: .mode(.kaam)))
        let done = try #require(all.firstIndex(of: .done(turn: 1, text: "Kaam mode on.")))
        #expect(mode < done)
        http.close()
    }

    @Test func liveVoiceToo() throws {
        let done = try LiveProtocol.decode(#"{"type":"done","turn":2,"text":"Market mode on.","mode":"market"}"#)
        #expect(done == .done(turn: 2, text: "Market mode on.", messageID: nil, timings: nil, mode: .market))
        let plain = try LiveProtocol.decode(#"{"type":"done","turn":2,"text":"Theek hai."}"#)
        #expect(plain == .done(turn: 2, text: "Theek hai.", messageID: nil, timings: nil, mode: nil))
    }
}

/// The port of the approved engine.js, against numbers engine.js itself printed (node, at
/// t = 4200 ms, the design's still moment): Fixtures/engine-golden.json.
@Suite("Ira's object")
struct ObjectTests {
    struct Golden {
        let json: JSONValue

        init() throws {
            let url = try #require(Bundle.module.url(forResource: "engine-golden", withExtension: "json", subdirectory: "Fixtures"))
            json = try #require(JSONValue.parse(try Data(contentsOf: url)))
        }
    }

    static let picked = [0, 7, 15, 31, 44, 59]
    static let modes: [String: IraMode] = ["w": .sukoon, "c": .kaam, "h": .market]

    func close(_ a: Double, _ b: Double) -> Bool { abs(a - b) < 2e-6 }

    func matches(_ state: IraObject.State, _ golden: JSONValue) -> Bool {
        guard let strokes = golden["strokes"]?.arrayValue, let disc = golden["disc"]?.arrayValue?.compactMap(\.doubleValue) else { return false }
        for (n, index) in ObjectTests.picked.enumerated() {
            let s = state.strokes[index]
            guard let g = strokes[n].arrayValue, let colour = g[5].arrayValue?.compactMap(\.doubleValue) else { return false }
            let numbers = [s.x1, s.y1, s.x2, s.y2, s.width, s.alpha]
            let expected = [0, 1, 2, 3, 4, 6].compactMap { g[$0].doubleValue }
            guard zip(numbers, expected).allSatisfy({ close($0, $1) }),
                close(s.colour.r, colour[0]), close(s.colour.g, colour[1]), close(s.colour.b, colour[2])
            else { return false }
        }
        let d = state.disc
        return zip([d.radius, d.hole, d.pearl, d.glow, d.alpha], disc).allSatisfy { close($0, $1) }
            && close(state.furniture, golden["furniture"]?.doubleValue ?? -1)
    }

    @Test func theStrokesAreRankedAsEngineJSRanksThem() throws {
        let golden = try Golden()
        #expect(IraObject.rank == golden.json["rank"]?.arrayValue?.compactMap(\.intValue))
        #expect(Set(IraObject.rank) == Set(0..<60))
    }

    @Test func easeAndWobble() throws {
        let golden = try Golden()
        let ease = [0, 0.1, 0.25, 0.5, 0.75, 0.9, 1].map(IraObject.ease)
        #expect(zip(ease, golden.json["ease"]?.arrayValue?.compactMap(\.doubleValue) ?? []).allSatisfy { close($0, $1) })
        let wobble = [(0, 0.0), (7, 1234.0), (59, 4200.0)].map { IraObject.wobble($0.0, $0.1) }
        #expect(zip(wobble, golden.json["wobble"]?.arrayValue?.compactMap(\.doubleValue) ?? []).allSatisfy { close($0, $1) })
    }

    @Test func eachShape() throws {
        let golden = try Golden()
        for (key, mode) in ObjectTests.modes {
            let expected = try #require(golden.json["shapes"]?[key])
            #expect(matches(IraObject.shape(mode, t: 4200), expected), "shape \(key)")
        }
        let warm = IraObject.shape(.sukoon, t: 4200, palette: IraObject.warm)
        let expected = try #require(golden.json["warm"]?.arrayValue)
        #expect(expected[0].arrayValue?[5] == [255, 122, 104] && warm.strokes[0].colour == IraObject.RGB(255, 122, 104))
        #expect(warm.strokes[30].colour == IraObject.RGB(255, 96, 128))
    }

    @Test func everyChangeAtFivePoints() throws {
        let golden = try Golden()
        for pair in ["wh", "hc", "cw", "wc", "ch", "hw"] {
            let from = try #require(ObjectTests.modes[String(pair.prefix(1))])
            let to = try #require(ObjectTests.modes[String(pair.suffix(1))])
            for p in ["0.17", "0.33", "0.5", "0.67", "0.83"] {
                let progress = try #require(Double(p))
                let state = IraObject.blend(IraObject.shape(from, t: 4200), IraObject.shape(to, t: 4200), progress)
                let expected = try #require(golden.json["blends"]?[pair]?[p])
                #expect(matches(state, expected), "\(pair) at \(p)")
            }
        }
    }

    @Test func theEndsOfAChangeAreTheShapesThemselves() {
        let a = IraObject.shape(.sukoon, t: 0), b = IraObject.shape(.market, t: 0)
        #expect(IraObject.blend(a, b, 0) == a && IraObject.blend(a, b, 1) == b)
        #expect(IraObject.blend(a, b, -1) == a && IraObject.blend(a, b, 2) == b)
    }

    @Test func kaamsBarsFollowTheVoice() {
        let quiet = IraObject.shape(.kaam, t: 1000, energy: 0)
        let loud = IraObject.shape(.kaam, t: 1000, energy: 1)
        let height = { (s: IraObject.State) in s.strokes.map { $0.y2 - $0.y1 }.max() ?? 0 }
        #expect(height(loud) > height(quiet))
        #expect(height(loud) <= 150 + 1e-9)
    }

    @Test func aDockSaysHowBigTheDrawingIs() {
        #expect(IraObject.canvas(for: .sukoon, width: 56) == 120)
        #expect(abs(IraObject.canvas(for: .market, width: 284) - 300) < 1e-9)
        #expect(IraObject.canvas(for: .kaam, width: 52) == 100)
    }

    @Test func theTimings() {
        #expect(ModeSwitch.duration(reduced: false) == 900 && ModeSwitch.duration(reduced: true) == 220)
        #expect(ModeSwitch.shape(380) == 0.5 && ModeSwitch.shape(900) == 1)
        #expect(ModeSwitch.travel(0) == 0 && ModeSwitch.travel(760) == 1)
        #expect(ModeSwitch.spread(350) == 0.5 && ModeSwitch.spread(700) == 1)
        // Old content is gone in 180 ms, rising a little as it goes.
        #expect(ModeSwitch.leaving(0) == (1, 0) && ModeSwitch.leaving(90) == (0.5, -3) && ModeSwitch.leaving(180) == (0, -6))
        // New blocks rise from 280 ms, 50 ms apart, 320 ms each.
        #expect(ModeSwitch.arriving(0, 280) == (0, 12) && ModeSwitch.arriving(0, 600) == (1, 0))
        #expect(ModeSwitch.arriving(2, 380).opacity == 0 && ModeSwitch.arriving(2, 700).opacity == 1)
        #expect(ModeSwitch.arriving(5, 900).opacity == 1)  // the sixth block is in place by the end
        // Less motion: the old shape fades out, then the new one in, in place.
        #expect(ModeSwitch.fadedObject(0, from: .sukoon, to: .market) == (.sukoon, 1))
        #expect(ModeSwitch.fadedObject(55, from: .sukoon, to: .market) == (.sukoon, 0.5))
        #expect(ModeSwitch.fadedObject(165, from: .sukoon, to: .market) == (.market, 0.5))
        #expect(ModeSwitch.fade(220) == 1)
    }
}
