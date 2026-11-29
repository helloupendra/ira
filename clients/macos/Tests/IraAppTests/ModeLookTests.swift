import AppKit
import IraKit
import SwiftUI
import Testing
@testable import Ira

/// The modes' looks: what moves when in a change, where the object is on its way, and what the
/// panes say from what they are given.
@MainActor
@Suite("The modes' looks")
struct ModeLookTests {
    @Test func atRestOnlyTheLookOnScreenShows() {
        let stage = ModeStage()
        stage.show(.kaam)
        #expect(stage.present(.kaam) && !stage.present(.market) && !stage.present(.sukoon))
        #expect(stage.block(.kaam, 3) == (1, 0) && stage.block(.market, 0) == (0, 0))
        #expect(stage.objectOpacity(.kaam) == 1 && stage.objectOpacity(.market) == 0)
        #expect(stage.ground(.kaam) == .full && stage.ground(.market) == .hidden)
        #expect(stage.interactive(.kaam) && !stage.interactive(.market))
    }

    @Test func inAChangeTheOldLeavesAndTheNewArrivesBlockByBlock() {
        let stage = ModeStage()
        stage.show(.market)
        stage.begin(from: .market, to: .kaam, reduced: false)
        #expect(stage.shown == .kaam && stage.present(.market) && stage.present(.kaam))
        stage.advance(90)
        #expect(stage.block(.market, 0) == (0.5, -3))  // half gone, rising
        #expect(stage.block(.kaam, 0) == (0, 12))  // not yet
        stage.advance(600)
        #expect(stage.block(.kaam, 0) == (1, 0))
        #expect(stage.block(.kaam, 4).opacity < 1)  // the fifth block is still on its way
        // The overlay carries the object: neither look draws it.
        #expect(stage.objectOpacity(.market) == 0 && stage.objectOpacity(.kaam) == 0)
        // The old one takes no clicks.
        #expect(!stage.interactive(.market) && stage.interactive(.kaam))
        stage.end()
        #expect(!stage.present(.market) && stage.objectOpacity(.kaam) == 1)
    }

    @Test func theNewBackgroundSpreadsFromTheObject() {
        let stage = ModeStage()
        stage.begin(from: .sukoon, to: .market, reduced: false)
        stage.spreadFrom[.market] = CGPoint(x: 800, y: -40)
        stage.spreadSize[.market] = 1200
        stage.advance(350)
        #expect(stage.ground(.market) == .spreading(centre: CGPoint(x: 800, y: -40), reach: 600))
        #expect(stage.ground(.sukoon) == .full)  // the island fades as a whole
        stage.advance(700)
        #expect(stage.ground(.market) == .full)
    }

    @Test func lessMotionIsACrossFadeInPlace() {
        let stage = ModeStage()
        stage.begin(from: .kaam, to: .market, reduced: true)
        stage.advance(110)
        #expect(stage.block(.market, 3) == (0.5, 0) && stage.block(.kaam, 3) == (0.5, 0))
        #expect(stage.ground(.market) == .faded(0.5))
        #expect(stage.objectOpacity(.kaam) == 0 && stage.objectOpacity(.market) == 0)
        stage.advance(165)
        #expect(stage.objectOpacity(.market) == 0.5)
        // Between the island and the window, the surfaces fade, not their contents too.
        stage.begin(from: .sukoon, to: .kaam, reduced: true)
        stage.advance(110)
        #expect(stage.block(.kaam, 0) == (1, 0) && stage.ground(.kaam) == .full)
    }

    @Test func theObjectTravelsBetweenItsDocks() {
        let pearl = CGRect(x: 1400, y: 860, width: 56, height: 56)
        let ring = CGRect(x: 614, y: 300, width: 284, height: 284)
        let start = ChangeFrame.at(0, from: .sukoon, to: .market, fromDock: pearl, toDock: ring, fromWasShown: true, t: 0)
        #expect(start.centre == CGPoint(x: pearl.midX, y: pearl.midY) && start.size == 120)
        #expect(start.fromAlpha == 1 && start.toAlpha == 0)
        let end = ChangeFrame.at(760, from: .sukoon, to: .market, fromDock: pearl, toDock: ring, fromWasShown: true, t: 0)
        #expect(end.centre == CGPoint(x: ring.midX, y: ring.midY) && abs(end.size - 300) < 1e-9)
        #expect(end.state == IraObject.shape(.market, t: 0))
        let middle = ChangeFrame.at(380, from: .sukoon, to: .market, fromDock: pearl, toDock: ring, fromWasShown: false, t: 0)
        #expect(middle.centre.x < pearl.midX && middle.centre.x > ring.midX)
        #expect(middle.fromAlpha == 0)  // a hidden island stays hidden
        #expect(middle.toAlpha > 0.5)
    }

    @Test func theTerminalsClock() {
        let date = Date(timeIntervalSince1970: 1_764_254_640)  // Thu 27 Nov 2025, 20:14 IST
        let ist = TimeZone(identifier: "Asia/Kolkata")!
        #expect(KaamLook.clock(date, zone: ist) == "thu 27 nov · 20:14 ist")
    }

    @Test func theLogIsNewestFirst() {
        let rows = KaamLook.logRows(
            [ServerActivity(id: 1, at: 100, tool: "files_find", outcome: "ok", seconds: 0.4),
             ServerActivity(id: 2, at: 300, tool: "code_task_push", device: "Mac", outcome: "proposed")],
            events: [DeviceEvent(event: "stop_hit", title: "Stop hit", text: "", at: 200, urgent: true),
                     DeviceEvent(event: "x", title: "No time", text: "")])
        #expect(rows.map(\.text) == ["code task push · mac", "stop hit", "files find"])
        #expect(rows.map(\.note) == ["waiting", "urgent", "0.4 s"])
    }

    @Test func anOldLogLineShowsItsDayAndTheHeadingSaysRecent() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "Asia/Kolkata")!
        let now = Date(timeIntervalSince1970: 1_795_928_400)  // Sun 29 Nov 2026, 12:30 IST
        let today = KaamLook.LogRow(id: "a", at: now.addingTimeInterval(-600), text: "x", note: "")
        let old = KaamLook.LogRow(id: "b", at: Date(timeIntervalSince1970: 1_794_157_246), text: "y", note: "")  // 8 Nov
        KaamLook.shortDay.timeZone = calendar.timeZone
        defer { KaamLook.shortDay.timeZone = .current }
        #expect(KaamLook.stamp(old.at, now: now, calendar: calendar) == "8 nov")
        #expect(KaamLook.logTitle([today], now: now, calendar: calendar) == "today")
        #expect(KaamLook.logTitle([today, old], now: now, calendar: calendar) == "recent")
    }

    @Test func aTaskAsTheLooksSayIt() {
        let task = TaskRow(id: "t1", title: "Orders table", agent: "default", repo: "shop", status: "running", done: 3, total: 5, started: Date())
        #expect(task.count == "3/5" && task.agentName == "claude code" && task.live)
        let done = TaskRow(id: "t2", title: "x", agent: "codex", repo: "shop", status: "done", started: Date(), finished: Date())
        #expect(done.count == nil && !done.live && done.agentName == "codex")
        let deck = ModeDeck()
        deck.tasks = [task, done]
        #expect(deck.runningTasks.map(\.id) == ["t1"] && deck.doneToday.map(\.id) == ["t2"])
    }

    @Test func whatAnApprovalSaysOfItself() {
        let push = PendingAction(id: "a", summary: "Push?", tier: 2, status: "pending", tool: "code_task_push")
        #expect(ApprovalFlow.detail(push) == "code task push · needs your yes")
        let deploy = PendingAction(id: "b", summary: "Deploy?", tier: 3, status: "pending")
        #expect(ApprovalFlow.detail(deploy) == "needs your PIN")
    }

    @Test func theLatestExchangeAndWhatWaits() {
        let action = PendingAction(id: "a", summary: "Push 3 commits?", tier: 2, status: "pending")
        var entries = [
            Entry(role: .you, text: "first"), Entry(role: .ira, text: "one"),
            Entry(role: .you, text: "second"), Entry(role: .ira, text: "two"),
            Entry(role: .note, text: action.summary, action: action),
        ]
        let exchange = Conversation.lastExchange(in: entries)
        #expect(exchange.question == "second" && exchange.answer?.text == "two")
        #expect(Conversation.waiting(in: entries)?.id == "a")
        // A new question with no answer yet is the one on screen.
        entries.append(Entry(role: .you, text: "third"))
        let asked = Conversation.lastExchange(in: entries)
        #expect(asked.question == "third" && asked.answer == nil)
        entries[4].action?.status = "yes"
        #expect(Conversation.waiting(in: entries) == nil)
        #expect(Conversation.lastExchange(in: []).question == nil)
    }

    @Test func signedChangesAreColoured() {
        let text = AnswerText.attributed("NIFTY 25,607, −1.07%. Run +₹3,200.", down: .red, up: .green)
        let coloured = text.runs.filter { $0.foregroundColor != nil }.map { String(text[$0.range].characters) }
        #expect(coloured == ["−1.07%", "+₹3,200"])
    }
}
