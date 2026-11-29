import AppKit
import ApplicationServices

// wow-key
//
// Pushes a key in World of Warcraft from outside the game, then goes back.
// Karabiner runs it on a double-tap of Right Shift outside the game, for the
// fishing bind on F19:
//
//   1. Keep the focused window and the pointer position.
//   2. Focus the game and push the key one time.
//   3. Focus the window from step 1, and put the pointer back.
//
//   wow-key [--key <name>]
//
// The default key is F19. If the game does not run, the binary does nothing. While a run is active, a new run exits at once, so
// repeated taps do not stack runs.
//
// Use F13 or F16 to F20 for a bind that only this binary pushes. No keyboard
// has these keys. Do not use F14 or F15, because macOS uses them for the
// brightness of the display. The key events pass the global hotkeys of
// macOS, so the key must not be a hotkey in another app.
//
// The key events go to the HID event tap, the same path as a real keyboard.
// Karabiner reads the devices below that tap, so the events do not come back
// to the Right Shift rule.
//
// AeroSpace moves the pointer to the center of a window that gets the focus
// (on-focus-changed). Thus the binary puts the pointer back after it focuses
// the first window again.
//
// First-run permission: needs Accessibility (System Settings → Privacy &
// Security → Accessibility), because the binary posts key events. The binary
// opens the system prompt on the first run. A new build is a new binary, so
// macOS can ask again after a change to this file.

let gamePrefix = "com.blizzard.worldofwarcraft"
let aerospace = "/opt/homebrew/bin/aerospace"
let lockFile = "/tmp/wow-key.lock"
let logFile = ("~/Library/Logs/wow-key.log" as NSString).expandingTildeInPath

// Virtual key codes from HIToolbox Events.h.
let keyCodes: [String: CGKeyCode] = [
    "f1": 0x7A, "f2": 0x78, "f3": 0x63, "f4": 0x76, "f5": 0x60, "f6": 0x61,
    "f7": 0x62, "f8": 0x64, "f9": 0x65, "f10": 0x6D, "f11": 0x67, "f12": 0x6F,
    "f13": 0x69, "f14": 0x6B, "f15": 0x71, "f16": 0x6A, "f17": 0x40, "f18": 0x4F,
    "f19": 0x50, "f20": 0x5A,
]

func log(_ message: String) {
    let line = "\(ISO8601DateFormatter().string(from: Date())) \(message)\n"
    if let handle = FileHandle(forWritingAtPath: logFile) {
        handle.seekToEndOfFile()
        handle.write(Data(line.utf8))
        handle.closeFile()
    } else {
        FileManager.default.createFile(atPath: logFile, contents: Data(line.utf8))
    }
}

func flag(_ name: String) -> String? {
    guard let i = CommandLine.arguments.firstIndex(of: name),
          i + 1 < CommandLine.arguments.count
    else { return nil }
    return CommandLine.arguments[i + 1]
}

func aero(_ arguments: [String]) -> String? {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: aerospace)
    process.arguments = arguments
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    do { try process.run() } catch { return nil }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { return nil }
    return String(decoding: data, as: UTF8.self)
        .trimmingCharacters(in: .whitespacesAndNewlines)
}

func frontmostPid() -> pid_t? {
    NSWorkspace.shared.frontmostApplication?.processIdentifier
}

// Wait until the app is in front, for tries × 20 ms at most. NSWorkspace updates
// frontmostApplication from notifications, so the run loop must run.
func waitForFront(_ pid: pid_t, tries: Int = 50) -> Bool {
    for _ in 0..<tries {
        if frontmostPid() == pid { return true }
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.02))
    }
    return frontmostPid() == pid
}

func press(_ code: CGKeyCode) {
    let source = CGEventSource(stateID: .hidSystemState)
    for down in [true, false] {
        let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
        // The event must not carry the flags of a key that is held down.
        event?.flags = []
        event?.post(tap: .cghidEventTap)
        if down { usleep(30_000) }
    }
}

// Focus a window by its AeroSpace ID, and make sure that its app is in
// front. AeroSpace does not see a window in macOS full screen, for example
// the game. Then AeroSpace still thinks that the first window has the focus,
// and a focus command for that window does nothing. In both cases, open the
// app. macOS ignores NSRunningApplication.activate() from a background
// process, but it obeys `open`.
@discardableResult
func focus(window: String?, app: NSRunningApplication?) -> Bool {
    guard let app else { return false }
    let pid = app.processIdentifier
    if let window, aero(["focus", "--window-id", window]) != nil,
       waitForFront(pid, tries: 15) { return true }
    guard let bundle = app.bundleIdentifier else { return false }
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    process.arguments = ["-b", bundle]
    try? process.run()
    process.waitUntilExit()
    return waitForFront(pid)
}

// --- Main ---

let keyName = (flag("--key") ?? "f19").lowercased()
guard let keyCode = keyCodes[keyName] else {
    FileHandle.standardError.write(Data("wow-key: unknown key \(keyName)\n".utf8))
    exit(2)
}

// One run at a time. The kernel releases the lock when the process exits.
let lock = open(lockFile, O_CREAT | O_RDWR, 0o644)
guard lock >= 0, flock(lock, LOCK_EX | LOCK_NB) == 0 else { exit(0) }

guard let game = NSWorkspace.shared.runningApplications.first(where: {
    $0.bundleIdentifier?.hasPrefix(gamePrefix) == true
}) else {
    log("the game does not run")
    exit(0)
}

// Check the permission after the game check, so that a tap without the game
// never opens the prompt.
let promptKey = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
guard AXIsProcessTrustedWithOptions([promptKey: true] as CFDictionary) else {
    log("Accessibility not granted; system prompt opened")
    exit(1)
}

let previousApp = NSWorkspace.shared.frontmostApplication
let previousWindow = aero(["list-windows", "--focused", "--format", "%{window-id}"])
let pointer = CGEvent(source: nil)?.location
let gameWindow = aero(["list-windows", "--monitor", "all", "--app-bundle-id", game.bundleIdentifier ?? "",
                       "--format", "%{window-id}"])?
    .split(separator: "\n").first.map(String.init)

// If the game is already in front, push the key and do not change the focus.
let wasInFront = previousApp?.processIdentifier == game.processIdentifier
if !wasInFront {
    guard focus(window: gameWindow, app: game) else {
        log("the game did not come to the front")
        focus(window: previousWindow, app: previousApp)
        exit(1)
    }
    // The game reads keys a short time after it gets the focus.
    usleep(100_000)
}

press(keyCode)
log("pushed \(keyName)")

if !wasInFront {
    usleep(50_000)
    if !focus(window: previousWindow, app: previousApp) {
        log("could not focus \(previousApp?.bundleIdentifier ?? "the first app") again")
    }
    // Wait for the pointer move of AeroSpace, then put the pointer back.
    usleep(150_000)
    if let pointer { CGWarpMouseCursorPosition(pointer) }
}
