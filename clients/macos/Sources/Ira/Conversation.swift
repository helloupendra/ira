import AppKit
import Foundation
import IraKit

/// One line in the window: what the person said, what Ira answered, or a note.
struct Entry: Identifiable, Equatable {
    enum Role { case you, ira, note }
    let id = UUID()
    let role: Role
    var text: String
    var turn: Int?
    var action: PendingAction?
    /// The tools Ira used for this answer and how long each took ("files find · 0.4 s").
    var receipts: [String] = []
}

struct PendingAction: Equatable {
    let id: String
    let summary: String
    let tier: Int
    var status: String
    /// When it expires, epoch seconds: part of what Touch ID signs.
    var expiresAt: Int? = nil
    /// The tool it would run ("code_task_push"), as the server named it.
    var tool: String? = nil
}

/// The conversation in the window: typing, the live microphone, and Ira's voice.
///
/// It picks the transport: live voice when the server has it, else the HTTP API;
/// both sign in with this Mac's device token. One conversation id per window
/// (kept for 30 minutes), so the conversation goes on across reconnects and
/// shows in the person's web chat too.
@MainActor
final class Conversation: ObservableObject {
    enum Mode: Equatable { case idle, listening, hearing, thinking, speaking }

    @Published var entries: [Entry] = []
    @Published var caption = ""
    @Published var mode: Mode = .idle
    @Published var listening = false
    @Published var level: Float = 0
    /// How loud Ira's voice is as it plays: the lens's bars follow it while she speaks.
    @Published var speechLevel: Float = 0
    /// The tools of the answer on its way, done so far: receipts shown one by one.
    @Published var stepsDone: [String] = []
    /// The turn being answered now.
    private var turnInFlight: Int?
    /// Listening has run 3 s and the microphone gave nothing: macOS may have silenced it.
    @Published var micSilent = false
    /// The input Ira listens to, for that warning.
    @Published var micName = ""
    @Published var notice: String?
    @Published var transportKind: String?
    /// What this Mac's key may do for its person (from /v1/info): ask, voice, actions.
    @Published var permissions: [String] = []
    /// A question is on its way: from asking until the answer is complete.
    @Published var busy = false
    /// What Ira is doing for it now: "Thinking…", "Reading the screen…".
    @Published var step = "Thinking…"
    /// When the question was asked, for the elapsed time.
    @Published var askedAt: Date?
    /// Nothing heard back for 30 seconds.
    @Published var stalled = false
    /// macOS needs Ira restarted before the screen can be read.
    @Published var needsRestart = false
    /// Today's conversations, for the window's sidebar (the web app's too).
    @Published var today: [ConversationSummary] = []
    /// The answer, complete: for a notification while the window is hidden.
    var onAnswer: ((String) -> Void)?
    private var lastQuestion: String?
    private var receipts = Receipts()
    private var lastProgress = Date()
    private var watchdog: Timer?

    private let settings: AppSettings
    private let secrets: SecretStore
    private let audio = AudioIO()
    private var vad = EnergyVAD()
    private var transport: VoiceTransport?
    private var connecting: Task<VoiceTransport?, Never>?
    /// Why live voice last failed to start, while the HTTP API carries the
    /// conversation; live is tried again on the next mic press, and when the
    /// device connection comes back.
    private(set) var liveProblem: String?
    private var lastInputWasVoice = false
    /// A typed turn waiting for its turn number, so a "heard" for it is not shown twice.
    private var typed: (id: UUID, text: String)?
    private var interruptedTurn = 0
    private var bargeIn = BargeIn()
    /// The person is talking over Ira: their speech goes to the server, which decides by the
    /// words; she stays turned down until it answers.
    private var talkingOver = false
    private var duckedAt: Double?
    /// Ira's voice may still be in the room this long after she stopped.
    private var echoUntil: Double = 0
    /// The last turn whose voice came, and the last that is complete.
    private var voicedTurn = 0
    private var doneThrough = 0
    private var overIra = OverIra()
    private var lastActivity = Date()
    private var idleTimer: Timer?
    private var silence = MicSilence()
    /// Evens out a quiet voice when the Mac's voice processing (with its own gain control) is off.
    private var agc = SoftwareAGC()
    private var silenceWatch: Task<Void, Never>?
    /// Called when listening stops, so "Hey Ira" can listen again.
    var onListeningEnded: (() -> Void)?
    /// Called after an action was confirmed here: it may have opened an approval window.
    var onConfirmed: (() -> Void)?
    /// The message switched the mode ("Ira, kaam shuru"): the server says so in its `done`.
    var onMode: ((IraMode) -> Void)?
    /// A turn on live voice ended without saying whether it switched the mode (live voice's
    /// `done` does not carry it yet): the mode is read again.
    var onLiveTurnDone: (() -> Void)?
    private var modeInTurn = false
    /// This window's conversation.
    private(set) var conversationID: String

    init(settings: AppSettings, secrets: SecretStore) {
        self.settings = settings
        self.secrets = secrets
        conversationID = settings.recentConversation() ?? Conversation.newID()
        audio.onFrame = { [weak self] samples, at in self?.frame(samples, at: at) }
        audio.onTurnStarted = { [weak self] turn in
            guard let self else { return }
            self.mode = .speaking
            self.transport?.played(turn: turn, at: monotonicMs())
        }
        audio.onOutputLevel = { [weak self] level in
            guard let self, self.mode == .speaking || level == 0 else { return }
            if self.speechLevel != level { self.speechLevel = level }
        }
        audio.onIdle = { [weak self] in
            guard let self else { return }
            if self.speechLevel != 0 { self.speechLevel = 0 }
            self.lastActivity = Date()
            // Between two sentences she is still speaking: the next is on its way.
            guard self.voicedTurn <= self.doneThrough else { return }
            self.quiet()
        }
    }

    var server: String { settings.server }

    static func newID() -> String {
        "mac-" + UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "").prefix(12)
    }

    // MARK: Connecting

    func connect() async -> VoiceTransport? {
        if let transport { return transport }
        if let connecting { return await connecting.value }
        let task = Task<VoiceTransport?, Never> { await self.open() }
        connecting = task
        let result = await task.value
        connecting = nil
        return result
    }

    private func open() async -> VoiceTransport? {
        let events: @Sendable (TalkEvent) -> Void = { [weak self] event in
            Task { @MainActor in self?.handle(event) }
        }
        guard let token = secrets.load(SecretAccount.device), !settings.server.isEmpty else {
            notice = "This Mac is not paired with your Ira yet. Pair it first (Settings → Pair again)."
            return nil
        }
        let client = AskClient(server: settings.server, token: { token })
        if let info = try? await client.info() {
            permissions = (info["permissions"]?.arrayValue ?? []).compactMap(\.stringValue)
            if !permissions.contains("ask") {
                notice = "Your Ira account may not talk to Ira (a viewer account). Ask the person who runs your Ira to change your role."
                return nil
            }
        }
        do {
            let live = try LiveVoiceTransport(server: settings.server, token: token)
            try await live.start(conversationID: conversationID, events: events)
            if liveProblem != nil { IraLog.shared.info("live voice is back") }
            liveProblem = nil
            return use(live)
        } catch {
            liveProblem = error.localizedDescription
            IraLog.shared.info("live voice unavailable, using the HTTP API: \(error.localizedDescription)")
        }
        let http = HTTPVoiceTransport(client: client, speakReplies: { [settings] in settings.speakReplies })
        do {
            try await http.start(conversationID: conversationID, events: events)
            return use(http)
        } catch let failure as AskClient.Failure {
            notice = failure.signedOut
                ? "Your Ira no longer knows this Mac (it was removed on Your devices). Pair it again in Settings."
                : "Ira cannot be reached right now: \(failure.message). Check your internet connection, then try again."
            return nil
        } catch {
            notice = "Ira cannot be reached right now. Check your internet connection, then try again."
            return nil
        }
    }

    private func use(_ transport: VoiceTransport) -> VoiceTransport {
        self.transport = transport
        transportKind = transport.kind
        // A new connection counts its turns from 1 again: what was said on the last one must
        // not silence her new answers, nor be taken for them.
        interruptedTurn = 0
        voicedTurn = 0
        doneThrough = 0
        for index in entries.indices { entries[index].turn = nil }
        notice = nil
        return transport
    }

    /// Leave the HTTP fallback, so the next turn tries live voice first again.
    /// Only between turns: nothing under way is cut off.
    func retryLive(_ why: String) {
        guard liveProblem != nil, transport?.kind == "http", connecting == nil, !busy, !listening else { return }
        IraLog.shared.info("trying live voice again (\(why))")
        transport?.close()
        transport = nil
        transportKind = nil
    }

    /// Close the connection (the window closed, or the person signed out).
    func disconnect() {
        stopListening()
        audio.stopPlayback()
        transport?.close()
        transport = nil
        transportKind = nil
    }

    // MARK: Showing that Ira is working

    private func began(_ step: String) {
        busy = true
        stalled = false
        self.step = step
        askedAt = Date()
        lastProgress = Date()
        watchdog?.invalidate()
        watchdog = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.busy else { return }
                if Date().timeIntervalSince(self.lastProgress) > 30, !self.stalled {
                    self.stalled = true
                    self.notice = "No answer yet. The server is slow or unreachable."
                }
                self.objectWillChange.send()  // the elapsed time
            }
        }
    }

    private func progressed(_ step: String? = nil) {
        lastProgress = Date()
        if stalled {
            stalled = false
            notice = nil
        }
        if let step { self.step = step }
    }

    private func finished() {
        busy = false
        stepsDone = []
        turnInFlight = nil
        stalled = false
        askedAt = nil
        watchdog?.invalidate()
        watchdog = nil
    }

    /// Ask the last question again (after "No answer yet").
    func tryAgain() {
        guard let question = lastQuestion else { return }
        transport?.interrupt()
        disconnect()
        notice = nil
        finished()
        send(question)
    }

    // MARK: Typing

    func send(_ text: String) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        lastInputWasVoice = false
        lastQuestion = text
        let entry = Entry(role: .you, text: text)
        typed = (entry.id, text)
        entries.append(entry)
        mode = .thinking
        notice = nil
        began(transport == nil ? "Connecting to your Ira…" : "Thinking…")
        Task {
            guard let transport = await connect() else {
                mode = .idle
                finished()
                if notice == nil {
                    notice = "Ira could not be reached. Check that this Mac is online and paired, then try again."
                }
                return
            }
            progressed("Thinking…")
            stopSpeaking()
            transport.text(text)
        }
    }

    /// Answer a Tier 2 proposal: a yes or no in the same conversation.
    func answer(_ action: PendingAction, yes: Bool) {
        if let index = entries.firstIndex(where: { $0.action?.id == action.id }) {
            entries[index].action?.status = yes ? "yes" : "no"
        }
        send(yes ? "yes" : "no")
    }

    // MARK: Listening

    func toggleListening() {
        listening ? stopListening() : startListening()
    }

    func startListening() {
        Task {
            switch AudioIO.micPermission {
            case .authorized: break
            case .notDetermined:
                guard await AudioIO.askMicPermission() else {
                    notice = "Ira cannot hear you: the microphone is off for Ira in System Settings → Privacy & Security → Microphone."
                    return
                }
            default:
                notice = "Ira cannot hear you: allow Ira in System Settings → Privacy & Security → Microphone."
                return
            }
            retryLive("the mic was pressed")
            guard await connect() != nil else { return }
            do {
                try audio.startListening()
            } catch {
                notice = "The microphone did not start: \(error.localizedDescription)"
                return
            }
            vad = freshVAD()
            listening = true
            mode = .listening
            notice = nil
            lastActivity = Date()
            startIdleTimer()
            watchSilence()
        }
    }

    func stopListening() {
        guard listening else { return }
        if vad.speaking { transport?.speechEnd(at: monotonicMs()) }
        audio.stopListening()
        vad.reset()
        bargeIn.reset()
        talkingOver = false
        audio.duck(false)
        duckedAt = nil
        listening = false
        level = 0
        caption = ""
        idleTimer?.invalidate()
        silenceWatch?.cancel()
        silence.reset()
        micSilent = false
        if mode == .listening || mode == .hearing { mode = .idle }
        onListeningEnded?()
    }

    /// Ira has finished: nothing more of hers is playing or coming.
    private func quiet() {
        if voicedTurn > 0 { echoUntil = monotonicMs() + 400 }
        audio.duck(false)
        duckedAt = nil
        logOverIra()
        if mode == .speaking { mode = listening ? .listening : .idle }
    }

    /// What sounds over Ira came to during an answer, for the log: numbers only.
    private func logOverIra() {
        guard overIra.loudest > 0 else { return }
        let number = { (value: Float) in String(format: "%.4f", value) }
        IraLog.shared.info(
            "over Ira: \(overIra.faded) faded, \(overIra.sent) sent, \(overIra.ignored) no words, \(overIra.stopped) stopped by words, \(overIra.sure) by staying loud; loudest \(number(overIra.loudest)), her echo \(number(vad.echoLevel)), bar \(number(vad.baseThreshold))"
        )
        overIra = OverIra()
    }

    private func silenceHer() {
        audio.stopPlayback()
        duckedAt = nil
        echoUntil = monotonicMs() + 400
        interruptedTurn = max(interruptedTurn, entries.compactMap(\.turn).max() ?? 0)
        if speechLevel != 0 { speechLevel = 0 }
        logOverIra()
    }

    /// Stop Ira talking (the stop button).
    func stopSpeaking() {
        guard audio.playing else { return }
        silenceHer()
        talkingOver = false
        if mode == .speaking { mode = listening ? .listening : .idle }
    }

    private func startIdleTimer() {
        idleTimer?.invalidate()
        idleTimer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.listening else { return }
                // Nobody spoke for a while and Ira is quiet: stop listening.
                if Date().timeIntervalSince(self.lastActivity) > 45, self.mode == .listening {
                    self.stopListening()
                    self.notice = "Stopped listening. Press the mic to talk again."
                }
            }
        }
    }

    /// The voice detector for how the microphone is set up now: without echo cancellation,
    /// half-duplex and patient with a slow or quiet voice.
    private func freshVAD() -> EnergyVAD {
        EnergyVAD(config: audio.echoCancelling ? EnergyVAD.Config() : .withoutEchoCancellation)
    }

    /// A microphone that gives nothing is said within 3 s, frames or not.
    private func watchSilence() {
        silence.start(at: monotonicMs())
        micSilent = false
        silenceWatch?.cancel()
        silenceWatch = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 3_100_000_000)
            guard let self, !Task.isCancelled, self.listening else { return }
            self.checkSilence(at: monotonicMs())
        }
    }

    private func checkSilence(at time: Double) {
        if silence.check(at: time) {
            micName = AudioIO.inputName
            // Voice processing's input gives only zeros on some Macs: try once without it
            // before telling the person anything.
            if audio.echoCancelling {
                IraLog.shared.warning("mic silent for 3 s with echo cancellation on: \(micName); listening again without it")
                do {
                    try audio.restartWithoutEchoCancellation()
                    vad = freshVAD()
                    agc.reset()
                    watchSilence()
                    return
                } catch {
                    IraLog.shared.warning("listening without echo cancellation failed: \(error.localizedDescription)")
                }
            }
            micSilent = true
            IraLog.shared.warning("mic silent for 3 s: \(micName)")
        } else if micSilent, !silence.silent {
            micSilent = false
        }
    }

    private func frame(_ samples: [Float], at: Double) {
        silence.feed(samples)
        checkSilence(at: at + 20)
        // She stays easy to hear: turned down for a moment at most, whatever the server says.
        if let duckedAt, at - duckedAt > 3000 {
            audio.duck(false)
            self.duckedAt = nil
        }
        let replying = audio.playing || voicedTurn > doneThrough || at < echoUntil
        vad.replying = replying && !talkingOver
        // Without voice processing, the software gain: it holds while Ira speaks.
        let heard = audio.echoCancelling ? samples : agc.process(samples, adapt: !audio.playing)
        let outputs = vad.process(heard, at: at)
        level = vad.level
        if replying { overIra.loudest = max(overIra.loudest, vad.level) }
        if talkingOver, bargeIn.stillTalking(louderThanHer: vad.level > max(vad.baseThreshold, vad.echoLevel)) {
            // They kept talking, and she is turned down: it is them. She stops without waiting
            // for the first words, which can take seconds.
            overIra.sure += 1
            transport?.interrupt()
            silenceHer()
            mode = .hearing
        }
        guard !talkingOver, replying || bargeIn.checking else {
            send(outputs)
            return
        }
        // Ira is talking: a sound may be the person, or her own voice from the speakers. She is
        // turned down while it is checked; only their words, on the server, stop her.
        // With her down, her echo is far below the bar she needs with her at full volume.
        for step in bargeIn.feed(outputs, loud: vad.level > vad.baseThreshold, at: at) {
            switch step {
            case .duck:
                audio.duck(true)
                duckedAt = at
            case .release:
                overIra.faded += 1
                audio.duck(false)
                duckedAt = nil
                vad.reset()
            case .confirm(_, let held):
                overIra.sent += 1
                talkingOver = true
                send(held)
            }
        }
    }

    /// The voice detector's outputs, on to the server.
    private func send(_ outputs: [EnergyVAD.Output]) {
        for output in outputs {
            switch output {
            case .speechStart(let start):
                lastInputWasVoice = true
                mode = .hearing
                lastActivity = Date()
                transport?.speechStart(at: start, over: talkingOver)
            case .audio(let pcm):
                transport?.audio(pcm)
            case .speechEnd(let end):
                transport?.speechEnd(at: end)
                talkingOver = false
                // The sound is over: she comes back up now, if the server has not stopped her.
                if duckedAt != nil {
                    audio.duck(false)
                    duckedAt = nil
                }
                mode = audio.playing ? .speaking : .thinking
                lastActivity = Date()
                began("Listening done. Thinking…")
            }
        }
    }

    // MARK: Ira's answers

    private func entryIndex(turn: Int) -> Int? {
        entries.lastIndex(where: { $0.role == .ira && $0.turn == turn })
    }

    private func handle(_ event: TalkEvent) {
        switch event {
        case .ready(let conversationID, let assistant):
            if let conversationID {
                self.conversationID = conversationID
                settings.rememberConversation(conversationID)
            }
            if let assistant, !assistant.isEmpty { settings.assistantName = assistant }
        case .partial(let text):
            caption = text
        case .heard(let turn, let text):
            caption = ""
            turnInFlight = turn
            stepsDone = []
            if !busy { began("Thinking…") }
            progressed("Thinking…")
            if lastInputWasVoice { lastQuestion = text }
            if let typed, typed.text == text, let index = entries.firstIndex(where: { $0.id == typed.id }) {
                entries[index].turn = turn
            } else {
                entries.append(Entry(role: .you, text: text, turn: turn))
            }
            typed = nil
            mode = .thinking
        case .tool(let turn, let name):
            turnInFlight = turn
            receipts.began(name, turn: turn)
            stepsDone = receipts.finished(turn: turn)
            progressed(Conversation.phrase(name))
            // What came before a tool was a lead-in ("let me look"), not the answer: never glue
            // it to the answer, even when a turn ends without its final text.
            if let index = entryIndex(turn: turn), entries[index].action == nil, entries[index].receipts.isEmpty {
                entries.remove(at: index)
            }
        case .toolDone(let turn, _, _):
            receipts.ended(turn: turn)
            stepsDone = receipts.finished(turn: turn)
            progressed()
        case .delta(let turn, let text):
            caption = ""
            receipts.ended(turn: turn)
            progressed()
            if let index = entryIndex(turn: turn) {
                entries[index].text += text
            } else {
                entries.append(Entry(role: .ira, text: text, turn: turn))
            }
            // Still THINKING while the answer is written: SPEAKING when her voice starts.
        case .audio(let turn, _, _, let data):
            guard turn > interruptedTurn, lastInputWasVoice || settings.speakReplies else { return }
            voicedTurn = max(voicedTurn, turn)
            audio.play(mp3: data, turn: turn)
        case .say(let turn, _, let text):
            guard turn > interruptedTurn, lastInputWasVoice || settings.speakReplies else { return }
            voicedTurn = max(voicedTurn, turn)
            audio.say(text, turn: turn)
        case .action(let turn, let action):
            receipts.ended(turn: turn)
            let pending = PendingAction(
                id: action["id"]?.stringValue ?? "",
                summary: action["summary"]?.stringValue ?? "Ira proposed an action",
                tier: action["tier"]?.intValue ?? 3,
                status: action["status"]?.stringValue ?? "pending",
                expiresAt: action["expires_at"]?.doubleValue.map { Int($0) },
                tool: action["tool"]?.stringValue)
            entries.append(Entry(role: .note, text: pending.summary, turn: turn, action: pending))
        case .mode(let mode):
            modeInTurn = true
            onMode?(mode)
        case .done(let turn, let text):
            if !modeInTurn, transportKind == "live" { onLiveTurnDone?() }
            modeInTurn = false
            if let index = entryIndex(turn: turn) {
                if !text.isEmpty { entries[index].text = text }
            } else if !text.isEmpty {
                entries.append(Entry(role: .ira, text: text, turn: turn))
            }
            let used = receipts.take(turn: turn)
            if let index = entryIndex(turn: turn) { entries[index].receipts = used }
            finished()
            let answer = text.isEmpty ? (entryIndex(turn: turn).map { entries[$0].text } ?? "") : text
            onAnswer?(answer)
            caption = ""
            doneThrough = max(doneThrough, turn)
            // Her voice may still be on its way: SPEAKING starts with it, else the turn is over.
            if mode == .thinking && !audio.playing { mode = listening ? .listening : .idle }
            if !audio.playing, voicedTurn <= doneThrough { quiet() }
            lastActivity = Date()
        case .interrupted(let turn):
            interruptedTurn = max(interruptedTurn, turn)
            doneThrough = max(doneThrough, turn)
            // Their words were heard: she stops now, even an answer that was fully sent.
            if audio.playing, voicedTurn <= turn {
                audio.stopPlayback()
                echoUntil = monotonicMs() + 400
                if speechLevel != 0 { speechLevel = 0 }
                if mode == .speaking { mode = vad.speaking ? .hearing : (listening ? .listening : .idle) }
            }
            audio.duck(false)
            duckedAt = nil
            overIra.stopped += 1
            logOverIra()
            finished()
        case .replaced(let turn):
            entries.removeAll { $0.turn == turn && $0.action == nil }
        case .speechIgnored:
            // A noise, or her own voice: she comes back up, and the answer on its way stands.
            overIra.ignored += 1
            audio.duck(false)
            duckedAt = nil
            if (turnInFlight ?? 0) <= doneThrough {
                finished()
                if mode == .thinking { mode = listening ? .listening : .idle }
            }
            if audio.playing { mode = .speaking }
        case .error(let message, let fatal):
            notice = Conversation.plain(message)
            finished()
            if mode == .thinking { mode = listening ? .listening : .idle }
            if fatal { disconnect() }
        case .closed(let reason):
            transport = nil
            transportKind = nil
            // Nothing more comes on this connection.
            doneThrough = voicedTurn
            if !audio.playing { quiet() }
            if busy {
                finished()
                notice = "The connection to your Ira dropped before the answer came. Press Try again."
                stalled = true
            }
            if listening {
                stopListening()
                notice = "The connection to Ira dropped\(reason.map { " (\($0))" } ?? ""). Press the mic to talk again."
            }
        }
    }

    /// A server's error, as a sentence with what to do next.
    static func plain(_ message: String) -> String {
        let text = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return "Something went wrong on your Ira. Try again." }
        let sentence = text.prefix(1).uppercased() + text.dropFirst()
        if sentence.hasSuffix(".") || sentence.hasSuffix("?") || sentence.hasSuffix("!") { return sentence }
        return sentence + ". Try again, or ask it another way."
    }

    static func phrase(_ tool: String) -> String {
        switch tool {
        case "files_find": return "Finding files…"
        case "file_read": return "Reading the file…"
        case "file_open": return "Opening it…"
        case "screen_read": return "Reading the screen…"
        case "browser_tabs": return "Looking at your browser tabs…"
        case "browser_show_tab": return "Switching to the tab…"
        case "contacts_lookup": return "Looking in your contacts…"
        case "calendar_read", "calendar_add": return "Checking your calendar…"
        case "reminders_list", "reminders_set": return "Checking your reminders…"
        case "mail_search", "mail_draft": return "Checking your mail…"
        case "messages_send": return "Sending the message…"
        case "notes_search", "notes_add": return "Checking your notes…"
        case "app_open", "url_open": return "Opening it…"
        case "mac_type": return "Typing…"
        case "mac_keys": return "Pressing keys…"
        case "mac_click": return "Clicking…"
        case "mac_scroll": return "Scrolling…"
        case "mac_menu": return "Choosing from the menu…"
        case "clipboard_read": return "Reading the clipboard…"
        case "shortcuts_list", "shortcuts_run": return "Running the shortcut…"
        case "code_task_start", "code_task_status", "code_task_stop", "code_task_push", "code_task_pause", "code_task_resume":
            return "Working on the task…"
        case "code_task_say": return "Telling the task…"
        case "ai_sessions", "ai_session_detail": return "Looking at the AI sessions on your Mac…"
        case "web_search": return "Searching the web…"
        case "news_search": return "Looking at the news…"
        case "video_find": return "Finding a video…"
        case "drop_list", "drop_send": return "Checking your Drop…"
        case "remind_me", "my_reminders": return "Checking your reminders…"
        case "remember_person", "forget_person", "remember_business": return "Noting it…"
        default: return "Working…"
        }
    }

    func clear() {
        entries.removeAll()
        conversationID = Conversation.newID()
        settings.rememberConversation(conversationID)
        disconnect()
    }

    /// Today's conversations from the server, quietly: the list is a convenience.
    func loadToday() async {
        guard let token = secrets.load(SecretAccount.device), !settings.server.isEmpty else { return }
        let client = AskClient(server: settings.server, token: { token })
        if let rows = try? await client.conversations() { today = ConversationHistory.today(rows) }
    }

    /// Carry on with one of today's conversations: its lines in the window, and the next
    /// question (typed or spoken) goes to it.
    func open(_ id: String) async {
        guard id != conversationID || entries.isEmpty, !busy else { return }
        guard let token = secrets.load(SecretAccount.device), !settings.server.isEmpty else { return }
        let client = AskClient(server: settings.server, token: { token })
        do {
            let lines = try await client.conversation(id)
            stopListening()
            disconnect()
            conversationID = id
            settings.rememberConversation(id)
            entries = lines.map { line in
                switch line.kind {
                case .person: return Entry(role: .you, text: line.text)
                case .ira: return Entry(role: .ira, text: line.text)
                case .note: return Entry(role: .note, text: line.text)
                }
            }
        } catch {
            notice = "That conversation did not open: \(error.localizedDescription)"
        }
    }

    /// Confirm a Tier 3 action with the PIN typed here; the PIN goes only to the
    /// confirm endpoint, never to a model. Returns a sentence for the card.
    func confirm(_ action: PendingAction, pin: String) async -> String {
        guard let token = secrets.load(SecretAccount.device) else { return "This Mac is not paired." }
        let client = AskClient(server: settings.server, token: { token })
        do {
            return settle(action, try await client.confirm(actionID: action.id, pin: pin), signed: false)
        } catch {
            return "Ira could not be reached: \(error.localizedDescription). Try again."
        }
    }

    /// Whether this action can be confirmed with Touch ID here: a key is set up,
    /// and the server said when the action expires (part of what is signed).
    func touchIDReady(for action: PendingAction) -> Bool {
        action.tier >= 3 && action.expiresAt != nil && settings.deviceID != nil
            && secrets.load(SecretAccount.approvalKey) != nil
    }

    /// Confirm with Touch ID: the Secure Enclave signs the action's id, the
    /// summary shown and its expiry, and the signature goes in place of the PIN.
    func confirmWithTouchID(_ action: PendingAction) async -> String {
        guard let token = secrets.load(SecretAccount.device), let deviceID = settings.deviceID,
            let expiresAt = action.expiresAt,
            let handle = secrets.load(SecretAccount.approvalKey).flatMap({ Data(base64Encoded: $0) })
        else { return "Touch ID is not set up for this Mac. Use your PIN." }
        let message = ApprovalSignature.message(actionID: action.id, summary: action.summary, expiresAt: expiresAt)
        let signature: Data
        do {
            signature = try await EnclaveApprovalKey(handle: handle).sign(message, reason: "approve: \(action.summary.prefix(120))")
        } catch {
            return "Touch ID did not approve it. Try again, or use your PIN."
        }
        let client = AskClient(server: settings.server, token: { token })
        do {
            return settle(action, try await client.confirm(actionID: action.id, deviceID: deviceID, signature: signature), signed: true)
        } catch {
            return "Ira could not be reached: \(error.localizedDescription). Try again."
        }
    }

    private func settle(_ action: PendingAction, _ outcome: JSONValue, signed: Bool) -> String {
        let status = outcome["status"]?.stringValue ?? ""
        if let index = entries.firstIndex(where: { $0.action?.id == action.id }), status != "wrong_pin" {
            entries[index].action?.status = status
        }
        if ["executed", "failed"].contains(status) { onConfirmed?() }
        switch status {
        case "executed": return "Done."
        case "wrong_pin":
            let left = outcome["attempts_left"]?.intValue.map { " \($0) tries left." } ?? ""
            return signed
                ? "Your Ira did not accept this Mac's Touch ID key.\(left) Set it up again in Settings, or use your PIN."
                : "That PIN is not right.\(left)"
        case "locked": return "Too many wrong PINs: actions are locked for a while. Try again later."
        case "expired": return "This proposal expired. Ask Ira again."
        case "no_pin": return "You have no PIN yet. Set one in the Ira app's menu, then ask again."
        case "not_allowed": return outcome["message"]?.stringValue ?? "Your role may not confirm this action."
        case "failed": return "It ran but failed: \(outcome["message"]?.stringValue ?? "no reason given")."
        default: return outcome["message"]?.stringValue ?? "Ira answered: \(status)."
        }
    }
}

/// What sounds over Ira came to during one answer.
private struct OverIra {
    var faded = 0
    var sent = 0
    var ignored = 0
    var stopped = 0
    var sure = 0
    var loudest: Float = 0
}
