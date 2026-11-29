import AppKit
import IraKit
import SwiftUI

/// Answering a proposed action from a mode's look: the same steps as the chat's ActionCard
/// (a yes for Tier 2; the PIN, or Touch ID, for Tier 3, sent only to the confirm endpoint).
/// A mode changes how the card looks, never what it asks.
@MainActor
final class ApprovalFlow: ObservableObject {
    @Published var pin = ""
    @Published var working = false
    @Published var answer: String?
    /// Tier 3, after Yes: the PIN field shows.
    @Published var askingPin = false
    /// What the action is, in full (Kaam's `d`).
    @Published var details = false
    /// Which action this state is for: a new one starts clean.
    private var actionID: String?

    func follow(_ action: PendingAction?) {
        guard action?.id != actionID else { return }
        actionID = action?.id
        pin = ""
        working = false
        answer = nil
        askingPin = false
        details = false
    }

    func yes(_ action: PendingAction, _ conversation: Conversation) {
        if action.tier >= 3 {
            askingPin = true
        } else {
            conversation.answer(action, yes: true)
        }
    }

    func no(_ action: PendingAction, _ conversation: Conversation) {
        askingPin = false
        conversation.answer(action, yes: false)
    }

    func confirm(_ action: PendingAction, _ conversation: Conversation) {
        guard pin.count >= 4, !working else { return }
        let typed = pin
        pin = ""
        working = true
        Task {
            answer = await conversation.confirm(action, pin: typed)
            working = false
        }
    }

    func touchID(_ action: PendingAction, _ conversation: Conversation) {
        working = true
        Task {
            answer = await conversation.confirmWithTouchID(action)
            working = false
        }
    }

    /// "code task push · needs your PIN · until 20:31": what the server said of it.
    static func detail(_ action: PendingAction) -> String {
        var parts: [String] = []
        if let tool = action.tool, !tool.isEmpty { parts.append(tool.replacingOccurrences(of: "_", with: " ")) }
        parts.append(action.tier >= 3 ? "needs your PIN" : "needs your yes")
        if let expires = action.expiresAt {
            parts.append("until " + Date(timeIntervalSince1970: TimeInterval(expires)).formatted(date: .omitted, time: .shortened))
        }
        return parts.joined(separator: " · ")
    }
}

/// The PIN row of a Tier 3 action, in a look's own colours.
struct PinRow: View {
    let action: PendingAction
    @ObservedObject var flow: ApprovalFlow
    @ObservedObject var conversation: Conversation
    var ink: Color
    var faint: Color
    var line: Color
    var accent: Color
    var accentInk: Color
    var font: Font = .system(size: 13)
    var focus: FocusState<Bool>.Binding
    @Environment(\.modePicture) private var picture

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Group {
                    if picture {
                        Text("PIN").foregroundStyle(faint).frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        SecureField("PIN", text: $flow.pin)
                            .textFieldStyle(.plain)
                            .foregroundStyle(ink)
                            .focused(focus)
                            .onSubmit { flow.confirm(action, conversation) }
                    }
                }
                .font(.system(size: 14, design: .monospaced))
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .frame(width: 110)
                .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(line, lineWidth: 1))
                if conversation.touchIDReady(for: action) {
                    Button {
                        flow.touchID(action, conversation)
                    } label: {
                        Label("Touch ID", systemImage: "touchid").font(font)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(ink)
                    .disabled(flow.working)
                }
                Button {
                    flow.confirm(action, conversation)
                } label: {
                    Text(flow.working ? "Checking…" : "Confirm")
                        .font(font.weight(.semibold))
                        .foregroundStyle(accentInk)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                        .background(Capsule().fill(accent))
                }
                .buttonStyle(.plain)
                .disabled(flow.working || flow.pin.count < 4)
            }
            Text("Your PIN goes only to your Ira's confirm step, never to the assistant.")
                .font(.system(size: 11))
                .foregroundStyle(faint)
        }
    }
}

/// Drawn for a picture (the mode snapshots): text fields show as their placeholder, since a
/// picture cannot hold a live field.
private struct ModePictureKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    var modePicture: Bool {
        get { self[ModePictureKey.self] }
        set { self[ModePictureKey.self] = newValue }
    }
}

/// A column that scrolls when it holds more than the window; drawn whole in a picture, where
/// a scroll view cannot be drawn.
struct Scrolling<Content: View>: View {
    var anchor: UnitPoint = .top
    @ViewBuilder let content: Content
    @Environment(\.modePicture) private var picture

    var body: some View {
        if picture {
            content.frame(maxHeight: .infinity, alignment: anchor == .bottom ? .bottom : .top).clipped()
        } else {
            ScrollView(showsIndicators: false) { content }.defaultScrollAnchor(anchor)
        }
    }
}
