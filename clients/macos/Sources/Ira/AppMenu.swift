import AppKit
import IraKit
import SwiftUI

/// Ira's menu bar while it is the app in front: Ira (About, Settings…, Quit), Edit (so
/// copy and paste reach its fields), View, Window and Help.
enum AppMenu {
    static let helpURL = URL(string: "https://helloupendra.github.io/ira/docs/clients/macos/")!

    @MainActor
    static func install() {
        let main = NSMenu()

        let app = NSMenu(title: "Ira")
        app.addItem(withTitle: "About Ira", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Settings…", action: #selector(AppDelegate.openSettings), keyEquivalent: ",")
        app.addItem(.separator())
        let services = NSMenu(title: "Services")
        app.addItem(withTitle: "Services", action: nil, keyEquivalent: "").submenu = services
        NSApp.servicesMenu = services
        app.addItem(.separator())
        app.addItem(withTitle: "Hide Ira", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Hide Others", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
            .keyEquivalentModifierMask = [.command, .option]
        app.addItem(withTitle: "Show All", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Quit Ira", action: #selector(AppDelegate.quitFromMenu), keyEquivalent: "q")
        add(app, to: main)

        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "z").keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        add(edit, to: main)

        let view = NSMenu(title: "View")
        for item in modeItems() { view.addItem(item) }
        view.addItem(.separator())
        view.addItem(withTitle: "Enter Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
            .keyEquivalentModifierMask = [.command, .control]
        add(view, to: main)

        let window = NSMenu(title: "Window")
        window.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        window.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        window.addItem(.separator())
        window.addItem(withTitle: "Ira", action: #selector(AppDelegate.openPanel), keyEquivalent: "0")
        window.addItem(.separator())
        window.addItem(withTitle: "Bring All to Front", action: #selector(NSApplication.arrangeInFront(_:)), keyEquivalent: "")
        add(window, to: main)
        NSApp.windowsMenu = window

        let help = NSMenu(title: "Help")
        help.addItem(withTitle: "Ira for Mac Help", action: #selector(AppDelegate.openHelp), keyEquivalent: "?")
        add(help, to: main)
        NSApp.helpMenu = help

        NSApp.mainMenu = main
    }

    /// Sukoon · normal (⌃⌥⌘1), Kaam · work (⌃⌥⌘2), Market · trading (⌃⌥⌘3), each with its
    /// small shape; the one on screen is ticked.
    @MainActor
    static func modeItems() -> [NSMenuItem] {
        IraMode.allCases.map { mode in
            let item = NSMenuItem(title: "\(mode.label) · \(mode.mood)", action: AppDelegate.modeAction(mode), keyEquivalent: ModeKeys.key(mode))
            item.keyEquivalentModifierMask = [.control, .option, .command]
            item.representedObject = mode.rawValue
            item.image = glyph(mode)
            return item
        }
    }

    /// A mode's small shape as a menu image.
    @MainActor
    static func glyph(_ mode: IraMode) -> NSImage? {
        let renderer = ImageRenderer(content: ModeGlyph(mode: mode, size: 14).foregroundStyle(.black))
        renderer.scale = 2
        guard let image = renderer.nsImage else { return nil }
        image.isTemplate = true
        return image
    }

    private static func add(_ menu: NSMenu, to main: NSMenu) {
        let item = NSMenuItem(title: menu.title, action: nil, keyEquivalent: "")
        item.submenu = menu
        main.addItem(item)
    }
}
