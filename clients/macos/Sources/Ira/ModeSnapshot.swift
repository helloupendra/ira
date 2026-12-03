import AppKit
import Combine
import IraKit
import SwiftUI

/// The modes drawn into PNGs, for reviews: `IRA_SNAPSHOT_MODES=<folder> Ira`. Each look at
/// rest, a few states of each, and every change frame by frame on a pretend desk, from sample
/// lines kept here and never shown in the app. Offscreen, then it quits. It reads no
/// Keychain, pairs with nothing and calls no server; its scratch settings are removed after.
@MainActor
enum ModeSnapshot {
    static let suite = "in.ira.mac.mode-snapshots"
    /// The pretend screen: a 13-inch MacBook's points, with its menu bar.
    static let desk = CGSize(width: 1512, height: 945)
    static let menuBar: CGFloat = 24

    @MainActor
    final class Scene {
        let stage = ModeStage()
        let deck = ModeDeck()
        let docks = ModeDocks()
        let words = ModeWindowModel()
        let conversation: Conversation
        let approvals: ApprovalMonitor
        let island = IslandPanel()
        var islandHost: NSHostingView<IslandRoot>!
        var window: ModeWindowController!

        init(settings: AppSettings, secrets: SecretStore) {
            conversation = Conversation(settings: settings, secrets: secrets)
            approvals = ApprovalMonitor(settings: settings, secrets: secrets)
        }
    }

    static func run(into folder: URL) {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        NSApp.appearance = NSAppearance(named: .darkAqua)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let defaults = UserDefaults(suiteName: suite)!
        let scene = Scene(settings: AppSettings(defaults: defaults), secrets: MemorySecretStore())
        build(scene)

        films(into: folder)
        looks(scene, into: folder)
        feed(scene, into: folder)
        changes(scene, into: folder)

        defaults.removePersistentDomain(forName: suite)
        try? FileManager.default.removeItem(at: FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Preferences/\(suite).plist"))
        print("Mode snapshots in \(folder.path)")
        exit(0)
    }

    // MARK: The scene

    static func build(_ scene: Scene) {
        scene.words.connected = true
        scene.words.status = "Connected"
        scene.words.hotKey = "⌥Space"
        scene.words.wakePhrase = "Hey Ira"
        let root = IslandRoot(
            island: SukoonIsland(
                stage: scene.stage, deck: scene.deck, conversation: scene.conversation, approvals: scene.approvals,
                docks: scene.docks, actions: ModeActions(), hotKey: "⌥Space", wakePhrase: "Hey Ira"),
            words: scene.words, resized: { _ in })
        scene.islandHost = NSHostingView(rootView: root)
        scene.island.contentView = scene.islandHost
        scene.island.alphaValue = 0
        scene.island.ignoresMouseEvents = true
        scene.island.orderFrontRegardless()
        scene.window = ModeWindowController(content: ModeWindowView(
            stage: scene.stage, deck: scene.deck, conversation: scene.conversation, approvals: scene.approvals,
            model: scene.words, docks: scene.docks, actions: ModeActions(), keys: Empty().eraseToAnyPublisher()))
        scene.window.window.setFrame(NSRect(x: 0, y: 0, width: 1040, height: 594), display: false)
        scene.window.window.alphaValue = 0
        scene.window.window.ignoresMouseEvents = true
        scene.window.window.orderFrontRegardless()
    }

    /// The design's moment: Friday 27 Nov 2026, 20:14. He has just asked about the market and
    /// the server; a coding task is on step 3 of 5; a push waits for his yes.
    static func sample(_ scene: Scene, answer: String) {
        let deck = scene.deck
        let friday = DateComponents(calendar: .current, timeZone: TimeZone(identifier: "Asia/Kolkata"), year: 2026, month: 11, day: 27, hour: 20, minute: 14).date!
        deck.market = .fresh(MarketFeed(
            state: "weekend", chip: "Fri close", sessionDate: "2026-11-27",
            indices: [
                MarketQuote(key: "NIFTY", name: "NIFTY 50", price: 25607.20, change: -277.30, changePercent: -1.07),
                MarketQuote(key: "BANKNIFTY", name: "BANK NIFTY", price: 63040.90, change: -495.20, changePercent: -0.78),
                MarketQuote(key: "SENSEX", name: "SENSEX", price: 83339.26, change: -985.10, changePercent: -1.17),
            ]))
        deck.devices = [
            PairedDevice(id: 3, kind: "android", label: "Pixel", connected: true),
            PairedDevice(id: 4, kind: "mac", label: "Mac", connected: true),
            PairedDevice(id: 7, kind: "windows", label: "Office PC", connected: false, lastSeenAt: friday.timeIntervalSince1970 - 7200),
        ]
        let at = friday.timeIntervalSince1970
        deck.log = [
            ServerActivity(id: 31, at: at, tool: "market_summary", outcome: "ok", seconds: 0.6),
            ServerActivity(id: 30, at: at - 60, tool: "code_task_status", device: "Mac", outcome: "ok", seconds: 0.2),
            ServerActivity(id: 29, at: at - 720, tool: "code_task_push", device: "Mac", outcome: "proposed"),
        ]
        deck.tasks = [
            TaskRow(
                id: "t2", title: "Hotmess store: admin panel prototype", agent: "default", repo: "hotmess-admin", status: "running",
                done: 3, total: 5, current: "Building the orders table", steps: ["Scaffolded /admin/orders", "Building the orders table"],
                started: friday.addingTimeInterval(-1500)),
            TaskRow(
                id: "t1", title: "OpenFNO price widgets: Apple build", agent: "default", repo: "openfno", status: "done",
                done: 2, total: 2, started: Date().addingTimeInterval(-7200), finished: Date().addingTimeInterval(-3600)),
        ]
        var reply = Entry(role: .ira, text: answer)
        reply.receipts = ["market summary · 0.6 s", "web search · 1.3 s"]
        let push = PendingAction(
            id: "push", summary: "Push 3 commits to GitHub?", tier: 2, status: "pending",
            expiresAt: Int(at) + 600, tool: "code_task_push")
        scene.conversation.entries = [
            Entry(role: .you, text: "Ira, aaj market kaisa raha aur AWS server theek hai?"),
            reply,
            Entry(role: .note, text: push.summary, action: push),
        ]
        scene.conversation.mode = .speaking
        scene.conversation.transportKind = "live"
        deck.suggestion = nil
        deck.urgent = nil
    }

    static let answers: [IraMode: String] = [
        .sukoon: "Market gira. NIFTY 25,607, −1.07%. Server theek hai.",
        .kaam: "Aaj market gira. NIFTY 25,607 par band hua, 1.07% neeche. Bank Nifty aur Sensex bhi laal rahe. Server theek hai.",
        .market: "Aaj market gira. NIFTY 25,607 par band hua, 1.07% neeche. Bank Nifty aur Sensex bhi laal rahe. AWS server theek hai, pichhle 24 ghante mein koi alert nahi.",
    ]

    // MARK: Each look

    static func looks(_ scene: Scene, into folder: URL) {
        for mode in IraMode.allCases {
            sample(scene, answer: answers[mode]!)
            scene.stage.show(mode)
            settle()
            save(compose(scene, island: mode == .sukoon ? 1 : 0, window: mode == .sukoon ? 0 : 1, object: nil), to: folder, "look-\(mode.rawValue).png")
            if mode == .sukoon {
                save(islandImage(scene), to: folder, "look-sukoon-island-only.png")
            } else {
                save(windowImage(scene), to: folder, "look-\(mode.rawValue)-window-only.png")
            }
        }

        // Sukoon: an urgent alert (warm pearl, Market mode kholo / Theek hai).
        sample(scene, answer: answers[.sukoon]!)
        scene.conversation.entries = []
        scene.conversation.mode = .idle
        scene.deck.urgent = DeviceEvent(
            event: "stop_hit", title: "Sniper ka stop lag gaya. −₹4,000.", text: "Position closed · NIFTY 25,540",
            at: Date().timeIntervalSince1970, urgent: true)
        scene.stage.show(.sukoon)
        settle()
        save(islandImage(scene), to: folder, "sukoon-urgent.png")

        // Sukoon: a long High item from the feed, filed yesterday (the owner's 4 Dec screenshot: the
        // header was cut off at the top and "9:32 AM" read as today).
        scene.deck.urgent = DeviceEvent(
            event: "feed", title: "PAGE 09:32 — runs-not-up: 6 runs planned, 0 live. (for 2 min). No phone call: no call service is set up.",
            text: "", at: Date().addingTimeInterval(-17 * 3600).timeIntervalSince1970, urgent: true,
            feedID: 1, category: "Market", section: "Pager")
        settle()
        save(islandImage(scene), to: folder, "sukoon-urgent-long-yesterday.png")

        // Sukoon: the context's offer, with Roz khud karo.
        scene.deck.urgent = nil
        scene.deck.suggestion = ModeSuggestion(mode: .market, text: "Market khulne wala hai. Market mode on karun?", daily: true)
        settle()
        save(islandImage(scene), to: folder, "sukoon-suggestion.png")

        // Sukoon on a cold start: nothing said yet.
        scene.deck.suggestion = nil
        settle()
        save(islandImage(scene), to: folder, "sukoon-opening.png")

        // Sukoon listening.
        scene.conversation.listening = true
        scene.conversation.mode = .hearing
        scene.conversation.caption = "Ira, kal subah nau baje yaad dilana"
        settle()
        save(islandImage(scene), to: folder, "sukoon-listening.png")
        scene.conversation.listening = false
        scene.conversation.caption = ""

        // A Tier 3 action in Market: the PIN step, as the chat has it.
        sample(scene, answer: answers[.market]!)
        let deploy = PendingAction(id: "deploy", summary: "Deploy hotmess-admin to the server?", tier: 3, status: "pending", expiresAt: nil, tool: "deploy")
        scene.conversation.entries[2] = Entry(role: .note, text: deploy.summary, action: deploy)
        scene.stage.show(.market)
        settle()
        save(windowImage(scene), to: folder, "market-tier3.png")

        // Kaam with a long conversation: the transcript keeps to its pane, at its end.
        sample(scene, answer: answers[.kaam]!)
        let long = String(repeating: "Kal subah 9 baje Hotmess wale client ki call hai, aur uske pehle invoice bhejna hai. ", count: 5)
        scene.conversation.entries = [
            Entry(role: .you, text: "Ira, kal ka plan kya hai?"), Entry(role: .ira, text: long),
            Entry(role: .you, text: "Aur server?"), Entry(role: .ira, text: long),
        ] + scene.conversation.entries
        scene.stage.show(.kaam)
        settle()
        save(windowImage(scene), to: folder, "kaam-long.png")

        // Kaam with nothing waiting, no feed on the server, no tasks: the panes are left out.
        sample(scene, answer: answers[.kaam]!)
        scene.conversation.entries.removeLast()
        scene.deck.market = .notSetUp
        scene.deck.tasks = []
        scene.deck.devices = nil
        scene.deck.log = []
        scene.conversation.mode = .idle
        scene.stage.show(.kaam)
        settle()
        save(windowImage(scene), to: folder, "kaam-quiet.png")

        // Market before the server answered anything: no prices, no chips.
        scene.conversation.entries = []
        scene.stage.show(.market)
        settle()
        save(windowImage(scene), to: folder, "market-quiet.png")
    }

    // MARK: The changes

    static func changes(_ scene: Scene, into folder: URL) {
        let pairs: [(IraMode, IraMode)] = [(.sukoon, .market), (.market, .kaam), (.kaam, .sukoon), (.sukoon, .kaam), (.kaam, .market), (.market, .sukoon)]
        let moments: [Double] = [0, 150, 300, 450, 600, 760, 900]
        for (from, to) in pairs {
            sample(scene, answer: answers[to]!)
            var frames: [CGImage] = []
            for ms in moments {
                if let frame = changeFrame(scene, from: from, to: to, ms: ms, reduced: false) { frames.append(frame) }
            }
            save(strip(frames, labels: moments.map { "\(Int($0)) ms" }), to: folder, "change-\(from.rawValue)-\(to.rawValue).png")
        }
        // Less motion: a 220 ms cross-fade, nothing travels.
        sample(scene, answer: answers[.kaam]!)
        var frames: [CGImage] = []
        let faded: [Double] = [0, 55, 110, 165, 220]
        for ms in faded {
            if let frame = changeFrame(scene, from: .sukoon, to: .kaam, ms: ms, reduced: true) { frames.append(frame) }
        }
        save(strip(frames, labels: faded.map { "\(Int($0)) ms" }), to: folder, "change-reduced-sukoon-kaam.png")
        scene.stage.end()
    }

    /// One moment of a change, on the desk: the surfaces as the controller sets them, the
    /// object where the overlay draws it.
    static func changeFrame(_ scene: Scene, from: IraMode, to: IraMode, ms: Double, reduced: Bool) -> CGImage? {
        // Each look at rest first, so both places are known.
        for look in [from, to] {
            scene.stage.show(look)
            settle(0.15)
        }
        let fromDock = deskDock(scene, from), toDock = deskDock(scene, to)
        scene.stage.begin(from: from, to: to, reduced: reduced)
        scene.stage.advance(ms)
        let crossing = (from == .sukoon) != (to == .sukoon)
        let t = 4200.0
        let frame = ChangeFrame.at(ms, from: from, to: to, fromDock: fromDock, toDock: toDock, fromWasShown: true, t: t)
        let surfaceRect = to == .sukoon ? islandRect(scene) : windowRect()
        let local = CGPoint(x: frame.centre.x - surfaceRect.minX, y: surfaceRect.maxY - frame.centre.y)
        scene.stage.spreadFrom[to] = local
        let corners = [CGPoint.zero, CGPoint(x: surfaceRect.width, y: 0), CGPoint(x: 0, y: surfaceRect.height), CGPoint(x: surfaceRect.width, y: surfaceRect.height)]
        scene.stage.spreadSize[to] = (corners.map { hypot($0.x - local.x, $0.y - local.y) }.max() ?? 1400) + 60
        settle(0.12)
        var island: CGFloat = 0, window: CGFloat = 0
        if reduced {
            let b = CGFloat(ModeSwitch.fade(ms))
            island = from == .sukoon ? 1 - b : to == .sukoon ? b : 0
            window = !crossing ? 1 : from == .sukoon ? b : 1 - b
        } else if crossing {
            island = from == .sukoon ? frame.fromAlpha : frame.toAlpha
            window = from == .sukoon ? frame.toAlpha : frame.fromAlpha
        } else {
            window = 1
        }
        let object = reduced ? nil : frame
        let image = compose(scene, island: island, window: window, object: object, scale: 1)
        scene.stage.end()
        return image
    }

    // MARK: Drawing

    static func settle(_ seconds: TimeInterval = 0.4) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    static func windowRect() -> CGRect {
        CGRect(x: (desk.width - 1040) / 2, y: (desk.height - menuBar - 594) / 2 - 10, width: 1040, height: 594)
    }

    static func islandRect(_ scene: Scene) -> CGRect {
        let size = scene.islandHost.fittingSize
        return CGRect(
            x: desk.width - size.width + IslandRoot.trailing - 12, y: desk.height - menuBar - size.height + IslandRoot.top - 8,
            width: size.width, height: size.height)
    }

    /// A look's dock on the desk (y up), from where its view reported it.
    static func deskDock(_ scene: Scene, _ look: IraMode) -> CGRect {
        let surface = look == .sukoon ? islandRect(scene) : windowRect()
        let rect = scene.docks.rects[look] ?? .zero
        return CGRect(x: surface.minX + rect.minX, y: surface.maxY - rect.maxY, width: rect.width, height: rect.height)
    }

    /// The island as SwiftUI draws it. (The offscreen windows only lay the looks out, so their
    /// docks are known: AppKit's cacheDisplay draws capsules' ends wrongly, SwiftUI does not.)
    static func islandImage(_ scene: Scene, scale: CGFloat = 2) -> CGImage? {
        render(scene.islandHost.rootView.environment(\.modePicture, true), scale: scale)
    }

    /// The whole window as SwiftUI draws it, with the window's three buttons.
    static func windowImage(_ scene: Scene, scale: CGFloat = 2) -> CGImage? {
        let view = ModeWindowView(
            stage: scene.stage, deck: scene.deck, conversation: scene.conversation, approvals: scene.approvals,
            model: scene.words, docks: ModeDocks(), actions: ModeActions(), keys: Empty().eraseToAnyPublisher())
            .environment(\.modePicture, true)
            .frame(width: 1040, height: 594)
            .overlay(alignment: .topLeading) {
                HStack(spacing: 8) {
                    ForEach([0xFF5F57, 0xFEBC2E, 0x28C840], id: \.self) { hex in
                        Circle().fill(Color(hex: UInt32(hex))).frame(width: 12, height: 12)
                    }
                }
                .padding(.leading, 13)
                .padding(.top, 11)
            }
        return render(view, scale: scale)
    }

    /// The desk: a dark wallpaper, the menu bar, the window and the island as they show, and
    /// the object over them.
    static func compose(_ scene: Scene, island: CGFloat, window: CGFloat, object: ChangeFrame?, scale: CGFloat = 2) -> CGImage? {
        let width = Int(desk.width * scale), height = Int(desk.height * scale)
        guard let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        context.scaleBy(x: scale, y: scale)
        // Wallpaper: the design's dark desk.
        context.setFillColor(NSColor(hex: 0x0B0B10).cgColor)
        context.fill(CGRect(origin: .zero, size: desk))
        let space = CGColorSpace(name: CGColorSpace.sRGB)!
        for (centre, hex, radius) in [(CGPoint(x: desk.width * 0.3, y: desk.height * 0.8), UInt32(0x2B2440), desk.width * 0.55),
                                      (CGPoint(x: desk.width * 0.8, y: desk.height * 0.1), UInt32(0x10303A), desk.width * 0.55)] {
            let gradient = CGGradient(colorsSpace: space, colors: [NSColor(hex: hex).cgColor, NSColor(hex: hex, alpha: 0).cgColor] as CFArray, locations: [0, 1])!
            context.drawRadialGradient(gradient, startCenter: centre, startRadius: 0, endCenter: centre, endRadius: radius, options: [])
        }
        context.setFillColor(NSColor(white: 1, alpha: 0.08).cgColor)
        context.fill(CGRect(x: 0, y: desk.height - menuBar, width: desk.width, height: menuBar))
        if window > 0.01, let image = windowImage(scene, scale: scale) {
            let rect = windowRect()
            context.saveGState()
            context.setAlpha(window)
            context.setShadow(offset: CGSize(width: 0, height: -18), blur: 50, color: NSColor(white: 0, alpha: 0.6).cgColor)
            context.addPath(CGPath(roundedRect: rect, cornerWidth: 11, cornerHeight: 11, transform: nil))
            context.setFillColor(NSColor(white: 0, alpha: 0.01).cgColor)
            context.fillPath()
            context.setShadow(offset: .zero, blur: 0)
            context.addPath(CGPath(roundedRect: rect, cornerWidth: 11, cornerHeight: 11, transform: nil))
            context.clip()
            context.draw(image, in: rect)
            context.restoreGState()
        }
        if island > 0.01, let image = islandImage(scene, scale: scale) {
            context.saveGState()
            context.setAlpha(island)
            context.draw(image, in: islandRect(scene))
            context.restoreGState()
        }
        if let object, let drawn = render(ObjectCanvas(state: object.state, t: 4200).frame(width: object.size, height: object.size), scale: scale) {
            context.draw(drawn, in: CGRect(x: object.centre.x - object.size / 2, y: object.centre.y - object.size / 2, width: object.size, height: object.size))
        }
        return context.makeImage()
    }

    /// Frames in rows of four, each with its moment under it, at half size.
    static func strip(_ frames: [CGImage], labels: [String]) -> CGImage? {
        guard let first = frames.first else { return nil }
        let columns = min(4, frames.count), rows = (frames.count + columns - 1) / columns
        let w = first.width / 2, h = first.height / 2, gap = 18, label = 34
        let width = columns * w + (columns + 1) * gap, height = rows * (h + label + gap) + gap
        guard let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        context.setFillColor(NSColor(white: 0.955, alpha: 1).cgColor)
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        for (index, frame) in frames.enumerated() {
            let column = index % columns, row = index / columns
            let x = gap + column * (w + gap)
            let y = height - (row + 1) * (h + label + gap)
            context.draw(frame, in: CGRect(x: x, y: y + label, width: w, height: h))
            if index < labels.count, let text = render(Text(labels[index]).font(.system(size: 20, weight: .medium, design: .monospaced)).foregroundStyle(.black.opacity(0.55)), scale: 1) {
                context.draw(text, in: CGRect(x: x, y: y + 4, width: text.width, height: text.height))
            }
        }
        return context.makeImage()
    }

    static func render<V: View>(_ view: V, scale: CGFloat) -> CGImage? {
        let renderer = ImageRenderer(content: view)
        renderer.scale = scale
        return renderer.cgImage
    }

    static func save(_ image: CGImage?, to folder: URL, _ name: String) {
        guard let image else {
            print("not drawn: \(name)")
            return
        }
        try? NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])?.write(to: folder.appendingPathComponent(name))
        print("saved \(name)")
    }

    /// The design's "six changes, frame by frame": the object alone on the mixed paper.
    static func films(into folder: URL) {
        let pairs: [(IraMode, IraMode)] = [(.sukoon, .market), (.market, .kaam), (.kaam, .sukoon), (.sukoon, .kaam), (.kaam, .market), (.market, .sukoon)]
        let paper: [IraMode: IraObject.RGB] = [.sukoon: .init(255, 255, 255), .market: .init(7, 14, 24), .kaam: .init(10, 13, 11)]
        let steps = [0.0, 1.0 / 6, 2.0 / 6, 3.0 / 6, 4.0 / 6, 5.0 / 6, 1]
        let sheet = VStack(alignment: .leading, spacing: 14) {
            ForEach(Array(pairs.enumerated()), id: \.offset) { _, pair in
                VStack(alignment: .leading, spacing: 6) {
                    Text("\(pair.0.label) → \(pair.1.label)").font(.system(size: 13, weight: .semibold))
                    HStack(spacing: 8) {
                        ForEach(steps, id: \.self) { p in
                            let state = IraObject.blend(IraObject.shape(pair.0, t: 4200), IraObject.shape(pair.1, t: 4200), p)
                            let back = paper[pair.0]!.mixed(with: paper[pair.1]!, IraObject.ease(p))
                            ZStack(alignment: .bottomLeading) {
                                ObjectCanvas.color(back)
                                ObjectCanvas(state: state, t: 4200).padding(14)
                                Text("\(Int((p * 100).rounded()))%")
                                    .font(.system(size: 9, design: .monospaced))
                                    .foregroundStyle(0.299 * back.r + 0.587 * back.g + 0.114 * back.b < 140 ? Color.white.opacity(0.62) : Color.black.opacity(0.45))
                                    .padding(6)
                            }
                            .frame(width: 140, height: 140)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                        }
                    }
                }
            }
        }
        .padding(20)
        .background(Color(white: 0.955))
        .foregroundStyle(.black)
        .environment(\.colorScheme, .light)
        save(render(sheet, scale: 2), to: folder, "morph-films.png")
    }
}
