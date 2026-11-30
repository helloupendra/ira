import AppKit
import Foundation
import UserNotifications

/// A note in Notification Center when Ira answers while its window is hidden.
enum Notifier {
    static func post(title: String, body: String) {
        guard !Snapshot.active else { return }
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert, .sound]) { granted, _ in
            guard granted else { return }
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = body.count > 240 ? String(body.prefix(239)) + "…" : body
            center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil))
        }
    }
}

/// Whether this Mac's screen is locked now, from macOS's own notices. A feed notice posted
/// while it is names the category and the section only: what it says waits for the unlock.
@MainActor
final class ScreenLock {
    static let shared = ScreenLock()
    private(set) var locked = false
    private var observers: [NSObjectProtocol] = []

    func start() {
        guard observers.isEmpty else { return }
        if let session = CGSessionCopyCurrentDictionary() as? [String: Any] {
            locked = (session["CGSSessionScreenIsLocked"] as? Bool) ?? false
        }
        let center = DistributedNotificationCenter.default()
        observers.append(center.addObserver(forName: Notification.Name("com.apple.screenIsLocked"), object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { ScreenLock.shared.locked = true }
        })
        observers.append(center.addObserver(forName: Notification.Name("com.apple.screenIsUnlocked"), object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { ScreenLock.shared.locked = false }
        })
    }
}
